"""클라우드·로컬 6종 VLM 심층 보강 엔진 (Gemini · OpenAI · OpenRouter · Ollama · LM Studio · Custom).

원본 이미지를 절대 수정하지 않으며, 기존 태그를 앵커로 삼아
태그만으로 잡기 어려운 재질·조명·손동작·표정·배경 디테일을 구조화된 자연어로 보강합니다.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import quote, urlparse

from .core import load_image
from .tag_format import (
    EXTRACTION_PRESET_MAP,
    VLM_LINE_BREAK_MODES,
    VLM_WEIGHT_DEFAULT,
    normalize_vlm_weight,
)
from .vlm_secrets import sanitize_error_snippet

VLM_PROVIDER_ORDER = ('gemini', 'openai', 'openrouter', 'ollama', 'lmstudio', 'custom')
VLM_PROVIDER_SET = frozenset(VLM_PROVIDER_ORDER)

VLM_STYLES = ('phrases', 'sentences')
VLM_DEPTHS = ('concise', 'standard', 'detailed')
VLM_MAX_DIMENSIONS = (768, 1024, 1536)
VLM_REASONING_EFFORTS = ('auto', 'low', 'medium', 'high')

VLM_DETAIL_CATEGORIES = (
    'appearance', 'outfit', 'pose', 'expression', 'lighting',
    'background', 'object', 'style', 'general',
)
VLM_VALID_CATEGORIES = frozenset(VLM_DETAIL_CATEGORIES)

VLM_DETAIL_CATEGORY_LABELS = {
    'appearance': '외형',
    'outfit': '의상·재질',
    'pose': '포즈·구도',
    'expression': '표정·시선',
    'lighting': '조명·색감',
    'background': '배경',
    'object': '소품',
    'style': '질감·연출',
    'general': '디테일',
}

VLM_DETAIL_CATEGORY_COLORS = {
    'appearance': '#65a30d',
    'outfit': '#0d9488',
    'pose': '#2563eb',
    'expression': '#db2777',
    'lighting': '#d97706',
    'background': '#059669',
    'object': '#ea580c',
    'style': '#9333ea',
    'general': '#0284c7',
}

VLM_PROVIDER_METAS: dict[str, dict[str, Any]] = {
    'gemini': {
        'id': 'gemini',
        'label': 'Google Gemini (클라우드)',
        'short_label': 'Gemini',
        'kind': 'cloud',
        'api_format': 'gemini',
        'default_base_url': 'https://generativelanguage.googleapis.com/v1beta',
        'default_model': 'gemini-2.5-flash',
        'model_placeholder': '예: gemini-2.5-flash',
        'requires_api_key': True,
        'description': '빠르고 저렴한 공식 Gemini 비전 API (Structured Output 지원)',
    },
    'openai': {
        'id': 'openai',
        'label': 'OpenAI (클라우드)',
        'short_label': 'OpenAI',
        'kind': 'cloud',
        'api_format': 'openai-compatible',
        'default_base_url': 'https://api.openai.com/v1',
        'default_model': 'gpt-4o-mini',
        'model_placeholder': '예: gpt-4o-mini, gpt-4.1-mini',
        'requires_api_key': True,
        'description': 'OpenAI 공식 비전 Chat Completions API',
    },
    'openrouter': {
        'id': 'openrouter',
        'label': 'OpenRouter (클라우드)',
        'short_label': 'OpenRouter',
        'kind': 'cloud',
        'api_format': 'openai-compatible',
        'default_base_url': 'https://openrouter.ai/api/v1',
        'default_model': 'google/gemini-2.5-flash',
        'model_placeholder': '예: google/gemini-2.5-flash, qwen/qwen2.5-vl-72b-instruct',
        'requires_api_key': True,
        'description': '단일 키로 다양한 비전 모델(Gemini·Qwen-VL·Claude 등)을 전환 호출',
    },
    'ollama': {
        'id': 'ollama',
        'label': '로컬 Ollama (무료 · 비검열)',
        'short_label': 'Ollama',
        'kind': 'local',
        'api_format': 'openai-compatible',
        'default_base_url': 'http://localhost:11434/v1',
        'default_model': '',
        'model_placeholder': '예: huihui_ai/gemma-4-abliterated:26b, qwen2.5vl:7b',
        'requires_api_key': False,
        'description': '내 PC Ollama 서버에 직접 연결 (API 키 불필요 · 안전 필터 없음)',
    },
    'lmstudio': {
        'id': 'lmstudio',
        'label': '로컬 LM Studio (무료 · 비검열)',
        'short_label': 'LM Studio',
        'kind': 'local',
        'api_format': 'openai-compatible',
        'default_base_url': 'http://127.0.0.1:1234/v1',
        'default_model': '',
        'model_placeholder': '예: qwen3-vl-8b-instruct (목록 조회로 선택 가능)',
        'requires_api_key': False,
        'description': 'LM Studio 로컬 서버(OpenAI 호환)에 직접 연결',
    },
    'custom': {
        'id': 'custom',
        'label': '커스텀 OpenAI 호환 엔드포인트',
        'short_label': 'Custom',
        'kind': 'custom',
        'api_format': 'openai-compatible',
        'default_base_url': '',
        'default_model': '',
        'model_placeholder': '모델 ID 입력',
        'requires_api_key': False,
        'description': 'vLLM · llama.cpp(llama-server) · 사설 게이트웨이 등 OpenAI 호환 API',
    },
}

_GEMINI_THINKING_BUDGETS = {'low': 1024, 'medium': 4096, 'high': 12288}
_GEMINI_BLOCK_REASONS = frozenset({
    'SAFETY', 'PROHIBITED_CONTENT', 'IMAGE_SAFETY', 'BLOCKLIST',
    'SPII', 'RECITATION', 'MODEL_ARMOR', 'OTHER',
})
def _build_gemini_response_schema(include_korean: bool = False) -> dict[str, Any]:
    props: dict[str, Any] = {
        'category': {'type': 'STRING', 'enum': list(VLM_DETAIL_CATEGORIES)},
        'text': {'type': 'STRING'},
    }
    required = ['category', 'text']
    if include_korean:
        props['ko'] = {'type': 'STRING'}
        required.append('ko')
    return {
        'type': 'OBJECT',
        'properties': {
            'details': {
                'type': 'ARRAY',
                'items': {
                    'type': 'OBJECT',
                    'properties': props,
                    'required': required,
                },
            },
        },
        'required': ['details'],
    }


_GEMINI_RESPONSE_SCHEMA = _build_gemini_response_schema(False)

_CATEGORY_ALIASES = {
    'hair': 'appearance', 'eyes': 'appearance', 'body': 'appearance', 'face': 'appearance', 'character': 'appearance',
    'clothes': 'outfit', 'clothing': 'outfit', 'fabric': 'outfit', 'accessories': 'outfit', 'accessory': 'outfit',
    'action': 'pose', 'posture': 'pose', 'composition': 'pose', 'camera': 'pose', 'hands': 'pose',
    'gaze': 'expression', 'emotion': 'expression',
    'light': 'lighting', 'color': 'lighting', 'atmosphere': 'lighting', 'mood': 'lighting',
    'scene': 'background', 'setting': 'background', 'environment': 'background',
    'prop': 'object', 'props': 'object', 'weapon': 'object',
    'effect': 'style', 'effects': 'style', 'rendering': 'style', 'texture': 'style',
}

_REFUSAL_PATTERNS = (
    re.compile(r"\b(i['’]?m sorry|i apologize|sorry),?\s+(but\s+)?i\s+(can['’]?t|cannot|am unable to)\b", re.I),
    re.compile(r"\bi\s+(can['’]?t|cannot|am unable to)\s+(assist|help|comply|fulfill|process|describe|analyze|generate)\b", re.I),
    re.compile(r"\b(violates?|against)\s+(my\s+|our\s+)?(safety|content|usage)\s+(polic(y|ies)|guidelines?)\b", re.I),
    re.compile(r"\b(request|image|content)\s+(was\s+)?(blocked|rejected|refused|cannot\s+be\s+processed)\b", re.I),
    re.compile(r'(안전\s*정책|콘텐츠\s*정책|도와드릴\s*수\s*없|처리할\s*수\s*없|설명할\s*수\s*없)'),
)
_BROAD_PLAIN_REFUSAL_PATTERNS = _REFUSAL_PATTERNS + (
    re.compile(r'\b(content\s+policy|safety\s+guidelines|sexually\s+explicit)\b', re.I),
)

_CAP_LOCK = threading.Lock()
_UNSUPPORTED_PARAMS: dict[str, set[str]] = {}


class VlmError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: Optional[int] = None,
        provider: Optional[str] = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.provider = provider


@dataclass(frozen=True)
class PreparedVlmImage:
    base64_data: str
    mime_type: str
    width: int
    height: int
    original_width: int
    original_height: int
    prepared_bytes: int
    content_sha256: str


@dataclass(frozen=True)
class HttpResponseData:
    status: int
    body: str


def clear_provider_capability_cache() -> None:
    with _CAP_LOCK:
        _UNSUPPORTED_PARAMS.clear()


def _endpoint_cap_key(provider: str, base_url: str, model: str) -> str:
    return f'{provider}::{base_url}::{model}'


def _is_param_unsupported(key: str, param: str) -> bool:
    with _CAP_LOCK:
        return param in _UNSUPPORTED_PARAMS.get(key, ())


def _mark_param_unsupported(key: str, param: str) -> None:
    with _CAP_LOCK:
        _UNSUPPORTED_PARAMS.setdefault(key, set()).add(param)


def default_vlm_settings() -> dict[str, Any]:
    return {
        'active_provider': 'gemini',
        'profiles': {
            pid: {
                'base_url': VLM_PROVIDER_METAS[pid]['default_base_url'],
                'model': VLM_PROVIDER_METAS[pid]['default_model'],
            }
            for pid in VLM_PROVIDER_ORDER
        },
        'style': 'phrases',
        'depth': 'standard',
        'max_dimension': 1024,
        'reasoning_effort': 'auto',
        'weight': VLM_WEIGHT_DEFAULT,
        'line_break_mode': 'weight',
        'include_korean': True,
        'custom_instruction': '',
    }


def merge_vlm_settings(raw: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    base = default_vlm_settings()
    if not isinstance(raw, Mapping):
        return base
    active = raw.get('active_provider')
    if active in VLM_PROVIDER_SET:
        base['active_provider'] = active
    raw_profiles = raw.get('profiles')
    if isinstance(raw_profiles, Mapping):
        for pid in VLM_PROVIDER_ORDER:
            incoming = raw_profiles.get(pid)
            if isinstance(incoming, Mapping):
                if isinstance(incoming.get('base_url'), str):
                    raw_url = incoming['base_url'].strip()
                    if not raw_url:
                        base['profiles'][pid]['base_url'] = ''
                    else:
                        norm_url = normalize_vlm_base_url(raw_url)
                        # 잘못된 URL은 기본 서버로 되돌리지 않고 빈 값으로 두어 잘못된 호스트로의 키 전송을 차단합니다.
                        base['profiles'][pid]['base_url'] = norm_url if norm_url is not None else ''
                if isinstance(incoming.get('model'), str):
                    base['profiles'][pid]['model'] = incoming['model'].strip()
    if raw.get('style') in VLM_STYLES:
        base['style'] = raw['style']
    if raw.get('depth') in VLM_DEPTHS:
        base['depth'] = raw['depth']
    if raw.get('max_dimension') in VLM_MAX_DIMENSIONS:
        base['max_dimension'] = int(raw['max_dimension'])
    if raw.get('reasoning_effort') in VLM_REASONING_EFFORTS:
        base['reasoning_effort'] = raw['reasoning_effort']
    base['weight'] = normalize_vlm_weight(raw.get('weight', VLM_WEIGHT_DEFAULT))
    if raw.get('line_break_mode') in VLM_LINE_BREAK_MODES:
        base['line_break_mode'] = raw['line_break_mode']
    if 'include_korean' in raw:
        base['include_korean'] = bool(raw['include_korean'])
    custom = raw.get('custom_instruction')
    if isinstance(custom, str):
        base['custom_instruction'] = custom[:600]
    return base


def normalize_vlm_base_url(raw: str) -> Optional[str]:
    trimmed = str(raw or '').strip()
    if not trimmed or '?' in trimmed or '#' in trimmed:
        return None
    trimmed = trimmed.rstrip('/')
    if not trimmed:
        return None
    try:
        parsed = urlparse(trimmed)
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https'):
        return None
    if not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    return trimmed


def is_loopback_url(raw: str) -> bool:
    try:
        host = (urlparse(str(raw or '').strip()).hostname or '').lower()
    except ValueError:
        return False
    return host in ('localhost', '127.0.0.1', '::1')


def is_insecure_remote_http_url(raw: str) -> bool:
    try:
        parsed = urlparse(str(raw or '').strip())
    except ValueError:
        return False
    return parsed.scheme == 'http' and not is_loopback_url(raw)


def vlm_url_origin(raw: str) -> tuple[str, str, int]:
    """타 계정 미복호화 API 키 보호용 정규화 오리진 (scheme, hostname, effective_port)을 반환합니다."""
    trimmed = str(raw or '').strip()
    if not trimmed:
        return ('', '', 0)
    try:
        parsed = urlparse(trimmed)
    except ValueError:
        return ('', '', 0)
    scheme = (parsed.scheme or '').lower()
    host = (parsed.hostname or '').lower()
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port is None:
        port = 443 if scheme == 'https' else (80 if scheme == 'http' else 0)
    return (scheme, host, int(port))


def is_provider_configured(provider_id: str, settings: Mapping[str, Any], secrets: Mapping[str, str]) -> bool:
    meta = VLM_PROVIDER_METAS.get(provider_id)
    if not meta:
        return False
    profile = (settings.get('profiles') or {}).get(provider_id) or {}
    if not normalize_vlm_base_url(profile.get('base_url', '')):
        return False
    if not str(profile.get('model', '')).strip():
        return False
    if meta['requires_api_key'] and not str(secrets.get(provider_id, '')).strip():
        return False
    return True


def find_configured_local_fallback_provider(
    current_provider: str,
    settings: Mapping[str, Any],
    secrets: Mapping[str, str],
) -> Optional[str]:
    current_url = ((settings.get('profiles') or {}).get(current_provider) or {}).get('base_url', '')
    if is_loopback_url(current_url):
        return None
    for pid in ('ollama', 'lmstudio', 'custom'):
        if pid == current_provider:
            continue
        url = ((settings.get('profiles') or {}).get(pid) or {}).get('base_url', '')
        if not is_loopback_url(url):
            continue
        if is_provider_configured(pid, settings, secrets):
            return pid
    return None


def compute_scaled_dimensions(src_w: int, src_h: int, max_dimension: int) -> tuple[int, int]:
    if src_w <= 0 or src_h <= 0:
        return max_dimension, max_dimension
    longest = max(src_w, src_h)
    if longest <= max_dimension:
        return int(src_w), int(src_h)
    scale = max_dimension / float(longest)
    return max(1, round(src_w * scale)), max(1, round(src_h * scale))


def prepare_image_for_vlm(
    source: Path | str | Any,
    max_dimension: int = 1024,
    quality: int = 85,
) -> PreparedVlmImage:
    """파일 경로 또는 PIL.Image를 흰 배경 합성 JPEG(장변 max_dimension 이하)로 준비합니다."""
    from PIL import Image

    if isinstance(source, (str, Path)):
        rgba = load_image(source)
    elif hasattr(source, 'convert') and hasattr(source, 'size'):
        rgba = source.convert('RGBA')
    else:
        raise VlmError('invalid_config', '지원하지 않는 이미지 입력입니다.')

    orig_w, orig_h = rgba.size
    if orig_w <= 0 or orig_h <= 0:
        raise VlmError('invalid_config', '이미지 크기가 유효하지 않습니다.')

    max_dim = max_dimension if max_dimension in VLM_MAX_DIMENSIONS else 1024
    new_w, new_h = compute_scaled_dimensions(orig_w, orig_h, max_dim)

    white = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
    white.alpha_composite(rgba)
    rgb = white.convert('RGB')
    if (new_w, new_h) != (orig_w, orig_h):
        resampling = getattr(Image, 'Resampling', Image).LANCZOS
        rgb = rgb.resize((new_w, new_h), resampling)

    buf = io.BytesIO()
    rgb.save(buf, format='JPEG', quality=max(50, min(95, int(quality))), optimize=True)
    raw_bytes = buf.getvalue()
    if not raw_bytes:
        raise VlmError('invalid_config', '이미지 JPEG 인코딩에 실패했습니다.')

    return PreparedVlmImage(
        base64_data=base64.b64encode(raw_bytes).decode('ascii'),
        mime_type='image/jpeg',
        width=new_w,
        height=new_h,
        original_width=orig_w,
        original_height=orig_h,
        prepared_bytes=len(raw_bytes),
        content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )


def _depth_label(depth: str) -> str:
    if depth == 'concise':
        return '2 to 4'
    if depth == 'detailed':
        return '7 to 12'
    return '4 to 7'


def _preset_scope_instruction(preset: str, include_design_props: bool) -> str:
    if preset == 'character-design':
        if include_design_props:
            return '\n'.join((
                'Preset scope: CHARACTER DESIGN (+ props/weapons).',
                '- ONLY extract fine visual details of character appearance (hair layering/strands/color gradient, eye highlights, distinct physical traits), outfit construction (fabrics, lace/trim, folds, fasteners, patterns, accessories), and held/worn weapons or props.',
                '- STRICTLY EXCLUDE background, environment, lighting/weather, camera angle, framing, pose/action, and scene mood.',
            ))
        return '\n'.join((
            'Preset scope: CHARACTER DESIGN (appearance & outfit only).',
            '- ONLY extract fine visual details of character appearance (hair layering/strands/color gradient, eye highlights, distinct physical traits) and outfit construction (fabrics, lace/trim, folds, fasteners, patterns, footwear, accessories).',
            '- STRICTLY EXCLUDE background, environment, lighting/weather, camera angle, framing, pose/action, scene mood, and unrelated background objects.',
        ))
    if preset == 'pose-composition':
        return '\n'.join((
            'Preset scope: POSE & COMPOSITION.',
            '- ONLY extract body posture, torso/limb angles, hand and finger placement, head tilt, gaze direction, camera angle/lens perspective/framing, dynamic motion or wind effects, and spatial interaction between subjects/environment.',
            '- STRICTLY EXCLUDE hair color/style, eye color, clothing design details, and character identity.',
        ))
    if preset == 'full-scene':
        return '\n'.join((
            'Preset scope: FULL SCENE.',
            '- Extract missing high-impact visual details across outfit textures/details, subtle expression/gaze, hand/pose nuances, lighting direction/rim light/shadows, color atmosphere, key props, and background depth/elements.',
            '- EXCLUDE meta/quality tags, artist names, watermarks, and series/character names.',
        ))
    return '\n'.join((
        'Preset scope: FULL DETAIL ENRICHMENT.',
        '- Extract missing high-impact visual details across appearance, outfit fabrics/details, pose/hand interaction, subtle expression/gaze, lighting/color atmosphere, props, background elements, and rendering texture.',
        '- EXCLUDE generic quality buzzwords (masterpiece, best quality, highres) and watermarks.',
    ))


def _style_instruction(style: str) -> str:
    if style == 'sentences':
        return '\n'.join((
            'Output phrasing style: NATURAL SENTENCES (for NovelAI Diffusion V5 natural language prompting).',
            '- Write each detail as one concise, concrete English visual sentence (8 to 24 words).',
            '- End each sentence with a period. No Danbooru underscores, no poetic/abstract fluff.',
            '- Example: "Warm afternoon rim light filters through her semi-translucent lace sleeves."',
        ))
    return '\n'.join((
        'Output phrasing style: CONCISE DESCRIPTIVE PHRASES (for NovelAI Diffusion V5 hybrid tag + natural language prompting).',
        '- Write each detail as a compact, comma-ready English visual phrase (4 to 16 words).',
        '- Do NOT start with full subject-verb narration like "She is..." or "The image shows...", do NOT use trailing periods, and do NOT use Danbooru underscores.',
        '- Example: "semi-translucent lace sleeves catching warm afternoon rim light"',
    ))


def build_vlm_prompts(
    *,
    anchor_tags: Sequence[str],
    extraction_preset: str = 'raw-all',
    include_design_props: bool = False,
    style: str = 'phrases',
    depth: str = 'standard',
    include_korean: bool = False,
    custom_instruction: str = '',
) -> dict[str, Any]:
    preset = extraction_preset if extraction_preset in EXTRACTION_PRESET_MAP else 'raw-all'
    want_ko = bool(include_korean)
    unique_anchors: list[str] = []
    seen: set[str] = set()
    for raw in anchor_tags:
        cleaned = str(raw or '').strip().replace('_', ' ')
        norm = cleaned.lower()
        if not norm or norm in seen:
            continue
        seen.add(norm)
        unique_anchors.append(cleaned)

    json_schema_line = (
        '{"details":[{"category":"appearance|outfit|pose|expression|lighting|background|object|style|general","text":"...","ko":"자연스러운 한국어 번역"}]}'
        if want_ko
        else '{"details":[{"category":"appearance|outfit|pose|expression|lighting|background|object|style|general","text":"..."}]}'
    )
    rules = [
        'Strict rules:',
        f'- Return {_depth_label(depth)} distinct, non-overlapping visual details.',
        '- Describe ONLY directly observable visual facts in clear English.',
        '- NEVER repeat existing anchor tags verbatim or pad with generic quality/aesthetic buzzwords (e.g., masterpiece, breathtaking, stunning, intricate, highly detailed, anime style).',
        '- NEVER invent character names, franchise names, artist names, or narrative backstory not visible in the image.',
    ]
    if want_ko:
        rules.append('- For every item, also provide a concise, natural Korean translation of "text" in the "ko" field.')
    rules.extend((
        '- Return ONLY valid JSON matching this exact schema (no markdown fences, no commentary):',
        json_schema_line,
    ))

    system_prompt = '\n'.join((
        'You are an expert visual detail extractor optimizing hybrid prompts for NovelAI Diffusion V5.',
        'Your job is to inspect the image and capture concrete visual details that standard Danbooru/Booru tags miss or under-specify (such as exact fabric textures, subtle lighting/shadows, finger/hand contact, spatial relationships, micro-expressions, layering, and environmental depth).',
        '',
        _preset_scope_instruction(preset, include_design_props),
        '',
        _style_instruction(style),
        '',
        *rules,
    ))

    user_parts: list[str] = []
    if unique_anchors:
        user_parts.append(
            'Existing tags already extracted (DO NOT repeat these verbatim; extract only missing or more specific visual nuances):\n'
            + ', '.join(unique_anchors)
        )
    else:
        user_parts.append(
            'No existing tags are provided. Extract the most visually informative concrete details directly from the image within the preset scope.'
        )
    custom = str(custom_instruction or '').strip()[:600]
    if custom:
        user_parts.append(
            f'Additional user focus (apply within the visual-fact and JSON format rules above):\n{custom}'
        )
    user_parts.append('Inspect the attached image and output the JSON object now.')
    return {'system_prompt': system_prompt, 'user_prompt': '\n\n'.join(user_parts), 'include_korean': want_ko}


def _normalize_category(raw: Any) -> str:
    if not isinstance(raw, str):
        return 'general'
    key = raw.strip().lower()
    if key in VLM_VALID_CATEGORIES:
        return key
    return _CATEGORY_ALIASES.get(key, 'general')


def _normalize_detail_text(raw: str, style: str) -> str:
    text = re.sub(r'[\r\n]+', ' ', str(raw or ''))
    text = re.sub(r'^\s*(?:[-*•]+|\d+[.)])\s+', '', text)
    text = re.sub(r'^["\'`]+|["\'`]+$', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        return ''
    if style == 'phrases':
        text = re.sub(r'[.,;:\s]+$', '', text).strip()
    else:
        text = re.sub(r'[,;:\s]+$', '', text).strip()
        if text and not re.search(r'[.!?]$', text):
            text = text + '.'
    return text


def _normalize_cmp(text: str) -> str:
    out = str(text or '').strip().lower().replace('_', ' ')
    out = re.sub(r'[.,;:!?]+$', '', out)
    return re.sub(r'\s+', ' ', out)


def is_likely_refusal_text(raw: str, *, broad: bool = False) -> bool:
    trimmed = str(raw or '').strip()
    if not trimmed or len(trimmed) > 600:
        return False
    patterns = _BROAD_PLAIN_REFUSAL_PATTERNS if broad else _REFUSAL_PATTERNS
    return any(p.search(trimmed) for p in patterns)


def _strip_think_blocks(raw: str) -> str:
    return re.sub(r'<think>[\s\S]*?</think>', '', str(raw or ''), flags=re.I).strip()


def _strip_code_fences(raw: str) -> str:
    trimmed = _strip_think_blocks(raw)
    m = re.match(r'^```(?:json)?\s*([\s\S]*?)\s*```$', trimmed, flags=re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', trimmed, flags=re.I)
    if m:
        return m.group(1).strip()
    return trimmed


def _try_parse_json_payload(raw: str) -> Any:
    cleaned = _strip_code_fences(raw)
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    obj_start, obj_end = cleaned.find('{'), cleaned.rfind('}')
    if obj_start >= 0 and obj_end > obj_start:
        try:
            return json.loads(cleaned[obj_start:obj_end + 1])
        except ValueError:
            pass
    arr_start, arr_end = cleaned.find('['), cleaned.rfind(']')
    if arr_start >= 0 and arr_end > arr_start:
        try:
            return json.loads(cleaned[arr_start:arr_end + 1])
        except ValueError:
            pass
    return None


def _make_item_id(index: int, text: str) -> str:
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]
    return f'vlm-{index}-{digest}'


def _normalize_ko_text(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    cleaned = re.sub(r'[\r\n]+', ' ', raw)
    cleaned = re.sub(r'^["\'`]+|["\'`]+$', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned or None


def parse_vlm_details_response(
    raw_text: str,
    *,
    style: str = 'phrases',
    anchor_tags: Sequence[str] = (),
) -> dict[str, Any]:
    raw_str = str(raw_text or '')
    if re.search(r'<think>', raw_str, flags=re.I) and not re.search(r'</think>', raw_str, flags=re.I):
        raise VlmError('invalid_response', 'VLM 추론 블록(<think>)이 중간에 잘렸습니다. 다시 시도해 주세요.')
    trimmed = _strip_think_blocks(raw_str)
    if not trimmed:
        raise VlmError('invalid_response', 'VLM이 빈 응답을 반환했습니다.')

    anchor_set = {_normalize_cmp(t) for t in anchor_tags if _normalize_cmp(t)}
    parsed = _try_parse_json_payload(trimmed)
    raw_entries: list[tuple[str, str, Optional[str]]] = []
    fallback_parsed = False

    if parsed is not None:
        if isinstance(parsed, dict):
            refusal_str = parsed.get('refusal', '').strip() if isinstance(parsed.get('refusal'), str) else ''
            error_str = parsed.get('error', '').strip() if isinstance(parsed.get('error'), str) else ''
            if refusal_str and not re.fullmatch(r'none|null|false|n/a', refusal_str, re.I) and is_likely_refusal_text(refusal_str, broad=True):
                raise VlmError('refusal', '모델이 안전 정책으로 이 이미지 분석을 거절했습니다.')
            if error_str and is_likely_refusal_text(error_str, broad=True):
                raise VlmError('refusal', '모델이 안전 정책으로 이 이미지 분석을 거절했습니다.')

        items_list = None
        if isinstance(parsed, list):
            items_list = parsed
        elif isinstance(parsed, dict):
            if isinstance(parsed.get('details'), list):
                items_list = parsed['details']
            elif isinstance(parsed.get('items'), list):
                items_list = parsed['items']

        if items_list is not None:
            for entry in items_list:
                if isinstance(entry, str):
                    raw_entries.append(('general', entry, None))
                elif isinstance(entry, dict):
                    text_val = (
                        entry.get('text')
                        if isinstance(entry.get('text'), str)
                        else entry.get('detail')
                        if isinstance(entry.get('detail'), str)
                        else entry.get('description')
                        if isinstance(entry.get('description'), str)
                        else ''
                    )
                    if text_val:
                        ko_val = _normalize_ko_text(
                            entry.get('ko') or entry.get('korean') or entry.get('ko_text') or entry.get('translation')
                        )
                        raw_entries.append((_normalize_category(entry.get('category') or entry.get('type')), text_val, ko_val))
        elif isinstance(parsed, dict):
            for key, value in parsed.items():
                low = str(key).strip().lower()
                if low not in VLM_VALID_CATEGORIES and low not in _CATEGORY_ALIASES:
                    continue
                cat = _normalize_category(low)
                if isinstance(value, str) and value.strip():
                    raw_entries.append((cat, value, None))
                elif isinstance(value, list):
                    for sub in value:
                        if isinstance(sub, str) and sub.strip():
                            raw_entries.append((cat, sub, None))

        if not raw_entries:
            raise VlmError('invalid_response', 'VLM이 추가할 보강 디테일을 반환하지 않았습니다.')
    else:
        if is_likely_refusal_text(trimmed, broad=True):
            raise VlmError('refusal', '모델이 안전 정책으로 이 이미지 분석을 거절했습니다.')
        stripped = _strip_code_fences(trimmed)
        is_bracket_label = bool(re.match(r'^\[[a-zA-Z_/ -]{2,20}\]\s*:', stripped))
        if stripped.startswith('{') or (stripped.startswith('[') and not is_bracket_label) or '"details"' in stripped:
            raise VlmError('invalid_response', 'VLM JSON 응답이 중간에 잘렸거나 손상되었습니다. 다시 시도해 주세요.')
        fallback_parsed = True
        lines = [ln.strip() for ln in re.split(r'\r?\n+', stripped) if ln.strip() and not re.fullmatch(r'[\{\[\]\}]+', ln.strip())]
        if len(lines) > 1:
            for line in lines:
                without_bullet = re.sub(r'^\d+[.)]\s+', '', re.sub(r'^[\s\-*•]+', '', line)).strip()
                labeled = re.match(r'^\[?([a-zA-Z_/ -]{2,20})\]?\s*:\s*(.+)$', without_bullet)
                if labeled:
                    raw_entries.append((_normalize_category(labeled.group(1)), labeled.group(2), None))
                else:
                    raw_entries.append(('general', without_bullet or line, None))
        elif len(lines) == 1:
            raw_entries.append(('general', lines[0], None))

    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for cat, text, ko_val in raw_entries:
        cleaned = _normalize_detail_text(text, style)
        if not cleaned:
            continue
        norm = _normalize_cmp(cleaned)
        if not norm or norm in seen or norm in anchor_set:
            continue
        seen.add(norm)
        item: dict[str, str] = {
            'id': _make_item_id(len(deduped), cleaned),
            'category': cat,
            'text': cleaned,
        }
        if ko_val:
            item['ko'] = ko_val
        deduped.append(item)

    if not deduped:
        raise VlmError('invalid_response', 'VLM 응답에서 유효한 보강 디테일을 추출하지 못했습니다.')
    if all(is_likely_refusal_text(item['text']) for item in deduped):
        raise VlmError('refusal', '모델이 안전 정책으로 이 이미지 분석을 거절했습니다.')
    return {'items': deduped, 'fallback_parsed': fallback_parsed}


def _extract_api_error_message(body_text: str, api_key: Optional[str] = None) -> str:
    if not body_text.strip():
        return ''
    try:
        parsed = json.loads(body_text)
        if isinstance(parsed, dict):
            err = parsed.get('error')
            if isinstance(err, str) and err.strip():
                return sanitize_error_snippet(err, api_key)
            if isinstance(err, dict) and isinstance(err.get('message'), str) and err['message'].strip():
                return sanitize_error_snippet(err['message'], api_key)
            if isinstance(parsed.get('message'), str) and parsed['message'].strip():
                return sanitize_error_snippet(parsed['message'], api_key)
    except ValueError:
        pass
    return sanitize_error_snippet(body_text, api_key)


def _classify_http_error(
    status: int,
    body_text: str,
    provider: str,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> VlmError:
    detail = _extract_api_error_message(body_text, api_key)
    lower = f'{body_text} {detail}'.lower()
    if (
        'content_policy' in lower
        or 'content_filter' in lower
        or 'prohibited_content' in lower
        or 'safety_block' in lower
        or 'image_safety' in lower
        or (status in (400, 403) and any(tok in lower for tok in ('moderation', 'flagged', 'safety')))
    ):
        return VlmError('refusal', detail or '안전 정책으로 인해 이 이미지 요청이 차단되었습니다.', status=status, provider=provider)
    if status in (401, 403):
        return VlmError('auth', f'인증 실패 (HTTP {status}): API 키 또는 권한을 확인해 주세요.' + (f' ({detail})' if detail else ''), status=status, provider=provider)
    if status == 429:
        return VlmError('rate_limit', '요청 한도 초과 (HTTP 429): 잠시 후 다시 시도해 주세요.' + (f' ({detail})' if detail else ''), status=status, provider=provider)
    if status >= 500:
        return VlmError('server', f'VLM 서버 오류 (HTTP {status})' + (f': {detail}' if detail else ''), status=status, provider=provider)
    return VlmError('invalid_response', f'요청 실패 (HTTP {status})' + (f': {detail}' if detail else ''), status=status, provider=provider)


def validate_vlm_api_key_format(api_key: str, provider: str) -> str:
    """HTTP 헤더에 안전하게 넣을 수 없는 줄바꿈·공백·제어문자·비ASCII 키를 전송 전 차단합니다."""
    clean_key = str(api_key or '').strip()
    if not clean_key:
        return ''
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) >= 127 for ch in clean_key):
        raise VlmError(
            'auth',
            'API 키에 줄바꿈·공백 또는 사용할 수 없는 문자가 포함되어 있습니다. 키를 다시 확인해 주세요.',
            provider=provider,
        )
    return clean_key


def _validate_call_config(provider: str, base_url: str, model: str, api_key: str) -> tuple[str, str, str]:
    meta = VLM_PROVIDER_METAS.get(provider)
    if not meta:
        raise VlmError('invalid_config', f'지원하지 않는 VLM 백엔드입니다: {provider}', provider=provider)
    norm_url = normalize_vlm_base_url(base_url)
    if not norm_url:
        raise VlmError('invalid_config', '올바른 API Base URL(http:// 또는 https://)을 입력해 주세요.', provider=provider)
    clean_model = str(model or '').strip()
    if not clean_model:
        raise VlmError('invalid_config', '사용할 VLM 모델 ID를 입력해 주세요.', provider=provider)
    clean_key = validate_vlm_api_key_format(api_key, provider)
    if meta['requires_api_key'] and not clean_key:
        raise VlmError('auth', f"{meta['short_label']} API 키가 설정되지 않았습니다.", provider=provider)
    return norm_url, clean_model, clean_key


def _default_transport(
    url: str,
    method: str,
    headers: Mapping[str, str],
    body: Optional[bytes],
    timeout: float,
) -> HttpResponseData:
    import ssl
    from urllib.error import HTTPError
    from urllib.request import ProxyHandler, Request, build_opener, urlopen

    req = Request(url, data=body, headers=dict(headers), method=method)
    # 루프백 로컬 서버는 VPN/시스템 프록시를 거치지 않도록 직접 연결합니다.
    opener = build_opener(ProxyHandler({})) if is_loopback_url(url) else None
    try:
        if opener is not None:
            resp = opener.open(req, timeout=timeout)
        else:
            ctx = ssl.create_default_context() if url.startswith('https://') else None
            resp = urlopen(req, timeout=timeout, context=ctx)
        with resp:
            raw = resp.read().decode('utf-8', errors='replace')
            return HttpResponseData(status=int(getattr(resp, 'status', 200)), body=raw)
    except HTTPError as exc:
        raw = ''
        try:
            raw = exc.read().decode('utf-8', errors='replace')
        except Exception:
            pass
        return HttpResponseData(status=int(exc.code), body=raw)


def _send_http(
    *,
    provider: str,
    url: str,
    method: str,
    headers: Mapping[str, str],
    json_body: Optional[Mapping[str, Any]] = None,
    timeout: float = 90.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[[str, str, Mapping[str, str], Optional[bytes], float], HttpResponseData]] = None,
) -> HttpResponseData:
    from urllib.error import URLError

    if cancelled and cancelled():
        raise VlmError('aborted', 'VLM 요청을 취소했습니다.', provider=provider)
    body_bytes = json.dumps(json_body, ensure_ascii=False).encode('utf-8') if json_body is not None else None
    fn = transport or _default_transport
    try:
        resp = fn(url, method, headers, body_bytes, timeout)
    except VlmError:
        raise
    except ValueError as exc:
        raise VlmError('invalid_config', 'HTTP 요청 헤더 또는 URL 구성이 올바르지 않습니다. API 키와 주소를 확인해 주세요.', provider=provider) from exc
    except (URLError, TimeoutError, OSError) as exc:
        meta = VLM_PROVIDER_METAS.get(provider, {'kind': 'cloud', 'short_label': provider, 'default_base_url': ''})
        hint = (
            f"{meta['short_label']} 로컬 서버가 실행 중인지, 주소({meta['default_base_url']})가 맞는지 확인해 주세요."
            if meta['kind'] == 'local'
            else '네트워크 연결과 엔드포인트 주소를 확인해 주세요.'
        )
        raise VlmError('network', f'연결 실패: {hint} ({exc})', provider=provider) from exc
    if cancelled and cancelled():
        raise VlmError('aborted', 'VLM 요청을 취소했습니다.', provider=provider)
    return resp


def _build_openai_headers(provider: str, api_key: str) -> dict[str, str]:
    headers = {'Content-Type': 'application/json', 'User-Agent': 'BMK-AI-Studio'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    if provider == 'openrouter':
        headers['X-Title'] = 'BMK AI Studio'
    return headers


def _extract_openai_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get('text'), str):
                parts.append(item['text'])
        return '\n'.join(parts).strip()
    return ''


def _call_gemini_multimodal(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    reasoning_effort: str,
    system_prompt: str,
    user_prompt: str,
    images: Sequence[PreparedVlmImage] = (),
    temperature: Optional[float] = 0.3,
    expect_json: bool = True,
    gemini_response_schema: Optional[Mapping[str, Any]] = None,
    timeout: float = 120.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
) -> str:
    endpoint = f'{base_url}/models/{quote(model, safe="")}:generateContent'
    cap_key = _endpoint_cap_key(provider, base_url, model)
    effort = reasoning_effort if reasoning_effort in VLM_REASONING_EFFORTS else 'auto'
    with_thinking = effort != 'auto' and not _is_param_unsupported(cap_key, 'thinking_config')
    with_temp = temperature is not None and not _is_param_unsupported(cap_key, 'temperature')

    user_parts: list[dict[str, Any]] = [
        {'inlineData': {'mimeType': img.mime_type, 'data': img.base64_data}}
        for img in images
    ]
    user_parts.append({'text': user_prompt})

    def send():
        gen_cfg: dict[str, Any] = {}
        if with_temp and temperature is not None:
            gen_cfg['temperature'] = max(0.0, min(2.0, float(temperature)))
        if expect_json:
            gen_cfg['responseMimeType'] = 'application/json'
            if gemini_response_schema is not None:
                gen_cfg['responseSchema'] = copy.deepcopy(dict(gemini_response_schema))
        if with_thinking and effort in _GEMINI_THINKING_BUDGETS:
            gen_cfg['thinkingConfig'] = {'thinkingBudget': _GEMINI_THINKING_BUDGETS[effort]}
        payload: dict[str, Any] = {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': [{'role': 'user', 'parts': user_parts}],
        }
        if gen_cfg:
            payload['generationConfig'] = gen_cfg
        return _send_http(
            provider=provider,
            url=endpoint,
            method='POST',
            headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key, 'User-Agent': 'BMK-AI-Studio'},
            json_body=payload,
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )

    resp = send()
    for _ in range(2):
        if 200 <= resp.status < 300 or resp.status not in (400, 422):
            break
        adjusted = False
        if with_thinking and re.search(r'thinking|thinkingConfig|thinkingBudget', resp.body, re.I):
            with_thinking = False
            _mark_param_unsupported(cap_key, 'thinking_config')
            adjusted = True
        if with_temp and re.search(r'temperature', resp.body, re.I):
            with_temp = False
            _mark_param_unsupported(cap_key, 'temperature')
            adjusted = True
        if not adjusted:
            break
        resp = send()

    if not (200 <= resp.status < 300):
        raise _classify_http_error(resp.status, resp.body, provider, api_key, base_url)
    try:
        data = json.loads(resp.body)
    except ValueError as exc:
        raise VlmError('invalid_response', 'Gemini 응답 JSON을 해석하지 못했습니다.', provider=provider) from exc

    block_reason = ((data.get('promptFeedback') or {}) if isinstance(data, dict) else {}).get('blockReason')
    if block_reason and block_reason != 'BLOCK_REASON_UNSPECIFIED':
        raise VlmError('refusal', f'Gemini 안전 필터가 요청을 차단했습니다 ({block_reason}).', provider=provider)

    candidates = data.get('candidates') if isinstance(data, dict) else None
    candidate = candidates[0] if isinstance(candidates, list) and candidates else {}
    finish_reason = candidate.get('finishReason') if isinstance(candidate, dict) else None
    if finish_reason == 'MAX_TOKENS':
        raise VlmError('invalid_response', 'Gemini 응답이 최대 토큰 제한(MAX_TOKENS)으로 잘렸습니다. 다시 시도하거나 깊이를 줄여 주세요.', provider=provider)
    if finish_reason and finish_reason in _GEMINI_BLOCK_REASONS:
        raise VlmError('refusal', f'Gemini 안전 필터로 응답이 중단되었습니다 ({finish_reason}).', provider=provider)

    parts = ((candidate.get('content') or {}) if isinstance(candidate, dict) else {}).get('parts') or []
    text = '\n'.join(p.get('text', '') for p in parts if isinstance(p, dict) and isinstance(p.get('text'), str)).strip()
    if not text:
        raise VlmError('invalid_response', 'Gemini 응답 본문이 비어 있습니다.', provider=provider)
    return text


def _call_openai_multimodal(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    reasoning_effort: str,
    system_prompt: str,
    user_prompt: str,
    images: Sequence[PreparedVlmImage] = (),
    temperature: Optional[float] = 0.3,
    expect_json: bool = True,
    timeout: float = 120.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
) -> str:
    endpoint = f'{base_url}/chat/completions'
    headers = _build_openai_headers(provider, api_key)
    cap_key = _endpoint_cap_key(provider, base_url, model)
    effort = reasoning_effort if reasoning_effort in VLM_REASONING_EFFORTS else 'auto'

    with_json = expect_json and provider in ('openai', 'openrouter', 'ollama') and not _is_param_unsupported(cap_key, 'response_format')
    with_temp = temperature is not None and not _is_param_unsupported(cap_key, 'temperature')
    with_effort = effort != 'auto' and not _is_param_unsupported(cap_key, 'reasoning_effort')

    if images:
        user_content: Any = [{'type': 'text', 'text': user_prompt}]
        for img in images:
            user_content.append({'type': 'image_url', 'image_url': {'url': f'data:{img.mime_type};base64,{img.base64_data}'}})
    else:
        # 이미지가 없으면 순수 텍스트 문자열로 보내 비전 미지원 텍스트 전용 모델에서도 동작하도록 보장합니다.
        user_content = user_prompt

    def send():
        payload: dict[str, Any] = {
            'model': model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_content},
            ],
        }
        if with_temp and temperature is not None:
            payload['temperature'] = max(0.0, min(2.0, float(temperature)))
        if with_effort and effort != 'auto':
            payload['reasoning_effort'] = effort
        if with_json:
            payload['response_format'] = {'type': 'json_object'}
        return _send_http(
            provider=provider,
            url=endpoint,
            method='POST',
            headers=headers,
            json_body=payload,
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )

    resp = send()
    for _ in range(3):
        if 200 <= resp.status < 300 or resp.status not in (400, 422):
            break
        adjusted = False
        if with_json and re.search(r'response_format|json_object', resp.body, re.I):
            with_json = False
            # 프롬프트에 'json' 단어가 없어 거부된 경우에는 엔드포인트 자체의 영구 미지원으로 캐시하지 않습니다.
            if not re.search(r"must contain the word\s+['\"]?json['\"]?", resp.body, re.I):
                _mark_param_unsupported(cap_key, 'response_format')
            adjusted = True
        if with_temp and re.search(r'temperature', resp.body, re.I):
            with_temp = False
            _mark_param_unsupported(cap_key, 'temperature')
            adjusted = True
        if with_effort and re.search(r'reasoning_effort|reasoning', resp.body, re.I):
            with_effort = False
            _mark_param_unsupported(cap_key, 'reasoning_effort')
            adjusted = True
        if not adjusted and with_json and re.search(r'unsupported', resp.body, re.I):
            with_json = False
            _mark_param_unsupported(cap_key, 'response_format')
            adjusted = True
        if not adjusted:
            break
        resp = send()

    if not (200 <= resp.status < 300):
        raise _classify_http_error(resp.status, resp.body, provider, api_key, base_url)
    try:
        data = json.loads(resp.body)
    except ValueError as exc:
        raise VlmError('invalid_response', 'VLM 응답 JSON을 해석하지 못했습니다.', provider=provider) from exc

    choices = data.get('choices') if isinstance(data, dict) else None
    choice = choices[0] if isinstance(choices, list) and choices else {}
    msg = choice.get('message') if isinstance(choice, dict) else {}
    if isinstance(msg, dict) and msg.get('refusal'):
        raise VlmError(
            'refusal',
            sanitize_error_snippet(str(msg['refusal']), api_key) or '모델이 안전 정책으로 요청을 거절했습니다.',
            provider=provider,
        )
    if isinstance(choice, dict) and choice.get('finish_reason') == 'content_filter':
        raise VlmError('refusal', '콘텐츠 필터로 인해 응답이 차단되었습니다.', provider=provider)
    if isinstance(choice, dict) and choice.get('finish_reason') == 'length':
        raise VlmError('invalid_response', 'VLM 응답이 최대 토큰 제한(length)으로 잘렸습니다. 컨텍스트 크기나 깊이를 확인해 주세요.', provider=provider)

    text = _extract_openai_text(msg.get('content') if isinstance(msg, dict) else '')
    if not text:
        raise VlmError('invalid_response', 'VLM 응답 본문이 비어 있습니다.', provider=provider)
    return text


def call_vlm_multimodal(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str = '',
    system_prompt: str,
    user_prompt: str,
    images: Sequence[PreparedVlmImage] = (),
    reasoning_effort: str = 'auto',
    temperature: Optional[float] = 0.3,
    expect_json: bool = True,
    gemini_response_schema: Optional[Mapping[str, Any]] = None,
    timeout: float = 120.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
) -> str:
    """텍스트 전용(0장) 또는 멀티 이미지(1~N장) LLM/VLM 공통 호출 계층 (V5 보강·프롬프트 리믹스 공용)."""
    norm_url, clean_model, clean_key = _validate_call_config(provider, base_url, model, api_key)
    meta = VLM_PROVIDER_METAS[provider]
    if meta['api_format'] == 'gemini':
        return _call_gemini_multimodal(
            provider=provider,
            base_url=norm_url,
            model=clean_model,
            api_key=clean_key,
            reasoning_effort=reasoning_effort,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            images=images,
            temperature=temperature,
            expect_json=expect_json,
            gemini_response_schema=gemini_response_schema,
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )
    return _call_openai_multimodal(
        provider=provider,
        base_url=norm_url,
        model=clean_model,
        api_key=clean_key,
        reasoning_effort=reasoning_effort,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        images=images,
        temperature=temperature,
        expect_json=expect_json,
        timeout=timeout,
        cancelled=cancelled,
        transport=transport,
    )


def _call_gemini_vision(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    reasoning_effort: str,
    prompts: Mapping[str, Any],
    image: PreparedVlmImage,
    timeout: float,
    cancelled: Optional[Callable[[], bool]],
    transport: Optional[Callable[..., HttpResponseData]],
) -> str:
    return _call_gemini_multimodal(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        reasoning_effort=reasoning_effort,
        system_prompt=str(prompts['system_prompt']),
        user_prompt=str(prompts['user_prompt']),
        images=(image,),
        temperature=0.3,
        expect_json=True,
        gemini_response_schema=_build_gemini_response_schema(bool(prompts.get('include_korean'))),
        timeout=timeout,
        cancelled=cancelled,
        transport=transport,
    )


def _call_openai_vision(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str,
    reasoning_effort: str,
    prompts: Mapping[str, Any],
    image: PreparedVlmImage,
    timeout: float,
    cancelled: Optional[Callable[[], bool]],
    transport: Optional[Callable[..., HttpResponseData]],
) -> str:
    return _call_openai_multimodal(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        reasoning_effort=reasoning_effort,
        system_prompt=str(prompts['system_prompt']),
        user_prompt=str(prompts['user_prompt']),
        images=(image,),
        temperature=0.3,
        expect_json=True,
        timeout=timeout,
        cancelled=cancelled,
        transport=transport,
    )


def build_vlm_cache_key(
    *,
    image_digest: str,
    provider: str,
    base_url: str,
    model: str,
    extraction_preset: str,
    include_design_props: bool,
    style: str,
    depth: str,
    max_dimension: int,
    reasoning_effort: str,
    custom_instruction: str,
    anchor_tags: Sequence[str],
    source_scope: str = 'source',
    include_korean: bool = False,
) -> str:
    norm_anchors = sorted({str(t).strip().lower().replace('_', ' ') for t in anchor_tags if str(t).strip()})
    anchor_hash = hashlib.sha256('|'.join(norm_anchors).encode('utf-8')).hexdigest()[:16]
    custom_hash = hashlib.sha256(str(custom_instruction or '').strip().encode('utf-8')).hexdigest()[:16]
    parts = [
        'vlm-v1',
        source_scope,
        image_digest,
        provider,
        base_url.strip(),
        model.strip(),
        extraction_preset,
        '1' if include_design_props else '0',
        style,
        depth,
        str(max_dimension),
        reasoning_effort,
        custom_hash,
        anchor_hash,
    ]
    if include_korean:
        parts.append('ko1')
    return '|'.join(parts)


def enrich_image_with_vlm(
    *,
    image_source: Path | str | Any,
    anchor_tags: Sequence[str],
    settings: Mapping[str, Any],
    secrets: Mapping[str, str],
    extraction_preset: str = 'raw-all',
    include_design_props: bool = False,
    provider_override: Optional[str] = None,
    source_scope: str = 'source',
    include_korean: Optional[bool] = None,
    timeout: float = 120.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
    prepared_image: Optional[PreparedVlmImage] = None,
) -> dict[str, Any]:
    snap = merge_vlm_settings(settings)
    want_ko = snap['include_korean'] if include_korean is None else bool(include_korean)
    provider = provider_override if provider_override in VLM_PROVIDER_SET else snap['active_provider']
    profile = snap['profiles'][provider]
    api_key = str(secrets.get(provider, '')).strip()
    base_url, model, clean_key = _validate_call_config(provider, profile['base_url'], profile['model'], api_key)

    started = time.monotonic()
    prepared = prepared_image or prepare_image_for_vlm(image_source, snap['max_dimension'], 85)
    if cancelled and cancelled():
        raise VlmError('aborted', 'VLM 보강 요청을 취소했습니다.', provider=provider)

    prompts = build_vlm_prompts(
        anchor_tags=anchor_tags,
        extraction_preset=extraction_preset,
        include_design_props=include_design_props,
        style=snap['style'],
        depth=snap['depth'],
        include_korean=want_ko,
        custom_instruction=snap['custom_instruction'],
    )
    raw_text = call_vlm_multimodal(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=clean_key,
        system_prompt=str(prompts['system_prompt']),
        user_prompt=str(prompts['user_prompt']),
        images=(prepared,),
        reasoning_effort=snap['reasoning_effort'],
        temperature=0.3,
        expect_json=True,
        gemini_response_schema=_build_gemini_response_schema(want_ko),
        timeout=timeout,
        cancelled=cancelled,
        transport=transport,
    )

    parsed = parse_vlm_details_response(raw_text, style=snap['style'], anchor_tags=anchor_tags)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    return {
        'items': parsed['items'],
        'provider': provider,
        'model': model,
        'style': snap['style'],
        'depth': snap['depth'],
        'extraction_preset': extraction_preset,
        'include_design_props': bool(include_design_props),
        'include_korean': want_ko,
        'source_scope': source_scope,
        'elapsed_ms': elapsed_ms,
        'from_cache': False,
        'fallback_parsed': parsed['fallback_parsed'],
        'prepared_width': prepared.width,
        'prepared_height': prepared.height,
    }


def list_vlm_models(
    *,
    provider: str,
    base_url: str,
    api_key: str = '',
    timeout: float = 20.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
) -> list[str]:
    meta = VLM_PROVIDER_METAS.get(provider)
    if not meta:
        raise VlmError('invalid_config', f'지원하지 않는 백엔드입니다: {provider}', provider=provider)
    norm_url = normalize_vlm_base_url(base_url)
    if not norm_url:
        raise VlmError('invalid_config', '올바른 API Base URL을 입력해 주세요.', provider=provider)
    clean_key = validate_vlm_api_key_format(api_key, provider)
    if meta['requires_api_key'] and not clean_key:
        raise VlmError('auth', f"{meta['short_label']} API 키를 먼저 입력해 주세요.", provider=provider)

    if meta['api_format'] == 'gemini':
        resp = _send_http(
            provider=provider,
            url=f'{norm_url}/models',
            method='GET',
            headers={'x-goog-api-key': clean_key, 'User-Agent': 'BMK-AI-Studio'},
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )
        if not (200 <= resp.status < 300):
            raise _classify_http_error(resp.status, resp.body, provider, clean_key, norm_url)
        data = json.loads(resp.body)
        models = data.get('models') if isinstance(data, dict) else []
        out: list[str] = []
        for entry in models or ():
            if not isinstance(entry, dict):
                continue
            methods = entry.get('supportedGenerationMethods')
            if isinstance(methods, list) and 'generateContent' not in methods:
                continue
            name = re.sub(r'^models/', '', str(entry.get('name', ''))).strip()
            if name:
                out.append(name)
        return out

    if provider == 'ollama':
        parsed_url = urlparse(norm_url)
        origin = f'{parsed_url.scheme}://{parsed_url.netloc}'
        try:
            resp = _send_http(
                provider=provider,
                url=f'{origin}/api/tags',
                method='GET',
                headers={'User-Agent': 'BMK-AI-Studio'},
                timeout=timeout,
                cancelled=cancelled,
                transport=transport,
            )
            if 200 <= resp.status < 300:
                data = json.loads(resp.body)
                names = [str(m.get('name', '')).strip() for m in (data.get('models') or ()) if isinstance(m, dict) and str(m.get('name', '')).strip()]
                if names:
                    return names
        except VlmError as exc:
            if exc.code == 'aborted':
                raise

    resp = _send_http(
        provider=provider,
        url=f'{norm_url}/models',
        method='GET',
        headers=_build_openai_headers(provider, clean_key),
        timeout=timeout,
        cancelled=cancelled,
        transport=transport,
    )
    if not (200 <= resp.status < 300):
        raise _classify_http_error(resp.status, resp.body, provider, clean_key, norm_url)
    data = json.loads(resp.body)
    return [str(m.get('id', '')).strip() for m in (data.get('data') or ()) if isinstance(m, dict) and str(m.get('id', '')).strip()]


def test_vlm_connection(
    *,
    provider: str,
    base_url: str,
    model: str,
    api_key: str = '',
    timeout: float = 25.0,
    cancelled: Optional[Callable[[], bool]] = None,
    transport: Optional[Callable[..., HttpResponseData]] = None,
) -> dict[str, Any]:
    norm_url, clean_model, clean_key = _validate_call_config(provider, base_url, model, api_key)
    meta = VLM_PROVIDER_METAS[provider]
    started = time.monotonic()

    if meta['api_format'] == 'gemini':
        resp = _send_http(
            provider=provider,
            url=f'{norm_url}/models/{quote(clean_model, safe="")}:generateContent',
            method='POST',
            headers={'Content-Type': 'application/json', 'x-goog-api-key': clean_key, 'User-Agent': 'BMK-AI-Studio'},
            json_body={
                'contents': [{'role': 'user', 'parts': [{'text': 'Reply OK.'}]}],
                'generationConfig': {'maxOutputTokens': 8, 'temperature': 0},
            },
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )
        if not (200 <= resp.status < 300):
            raise _classify_http_error(resp.status, resp.body, provider, clean_key, norm_url)
        return {'ok': True, 'elapsed_ms': int((time.monotonic() - started) * 1000), 'model': clean_model}

    use_completion_tokens = False
    include_temp = True

    def ping():
        body: dict[str, Any] = {
            'model': clean_model,
            'messages': [{'role': 'user', 'content': 'Reply OK.'}],
        }
        if use_completion_tokens:
            body['max_completion_tokens'] = 16
        else:
            body['max_tokens'] = 8
        if include_temp:
            body['temperature'] = 0
        return _send_http(
            provider=provider,
            url=f'{norm_url}/chat/completions',
            method='POST',
            headers=_build_openai_headers(provider, clean_key),
            json_body=body,
            timeout=timeout,
            cancelled=cancelled,
            transport=transport,
        )

    resp = ping()
    for _ in range(2):
        if 200 <= resp.status < 300 or resp.status not in (400, 422):
            break
        adjusted = False
        if not use_completion_tokens and re.search(r'max_tokens|max_completion_tokens', resp.body, re.I):
            use_completion_tokens = True
            adjusted = True
        if include_temp and re.search(r'temperature', resp.body, re.I):
            include_temp = False
            adjusted = True
        if not adjusted:
            break
        resp = ping()

    if not (200 <= resp.status < 300):
        raise _classify_http_error(resp.status, resp.body, provider, clean_key, norm_url)
    return {'ok': True, 'elapsed_ms': int((time.monotonic() - started) * 1000), 'model': clean_model}


def searchable_vlm_text(result: Optional[Mapping[str, Any]]) -> str:
    if not isinstance(result, Mapping):
        return ''
    items = result.get('items')
    if not isinstance(items, list):
        return ''
    lines: list[str] = []
    for it in items:
        if not isinstance(it, Mapping):
            continue
        text = str(it.get('text', '')).strip()
        if text:
            lines.append(text)
        ko = str(it.get('ko', '')).strip()
        if ko:
            lines.append(ko)
    return '\n'.join(lines).casefold()
