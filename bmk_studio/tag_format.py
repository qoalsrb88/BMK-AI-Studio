"""TagOrganizer 기반 시맨틱 추출 프리셋, 의미 정렬, NAI/로컬/Anima 문법 포맷팅."""
from __future__ import annotations

import os
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

TAG_CATEGORIES = ('artist', 'copyright', 'character', 'general', 'meta', 'rating')
CATEGORY_ORDER = TAG_CATEGORIES
CATEGORY_LABELS = {
    'artist': 'Artist',
    'copyright': 'Copyright',
    'character': 'Character',
    'general': 'General',
    'meta': 'Meta',
    'rating': 'Rating',
}
CATEGORY_COLORS = {
    'artist': '#ef4444',
    'copyright': '#a855f7',
    'character': '#16a34a',
    'general': '#2563eb',
    'meta': '#d97706',
    'rating': '#64748b',
}

SEMANTIC_MAIN_CATEGORIES = frozenset({
    'subject', 'body', 'clothes', 'object', 'composition', 'action',
    'effect', 'background', 'style', 'series', 'meta', 'text', 'etc', 'unknown',
})

SEMANTIC_LAYOUT_SECTION_ORDER = (
    'count', 'character', 'style', 'composition', 'gaze', 'action',
    'clothes', 'body', 'expression', 'eyes', 'hair', 'object',
    'effect', 'background', 'meta', 'rest',
)
SEMANTIC_LAYOUT_SECTION_RANK = {sec: idx for idx, sec in enumerate(SEMANTIC_LAYOUT_SECTION_ORDER)}

SEMANTIC_LAYOUT_SECTION_LABELS = {
    'count': '인원',
    'character': '캐릭터 · 종족 · 작품',
    'style': '스타일 · 작가',
    'composition': '구도',
    'gaze': '시선',
    'action': '행동',
    'clothes': '의상',
    'body': '신체',
    'expression': '표정',
    'eyes': '눈',
    'hair': '머리카락 · 머리장식',
    'object': '사물 · 소품',
    'effect': '이펙트',
    'background': '배경',
    'meta': '메타 · 텍스트',
    'rest': '미분류',
}

SEMANTIC_LAYOUT_SECTION_COLORS = {
    'count': '#ef4444',
    'character': '#d97706',
    'style': '#9333ea',
    'composition': '#0284c7',
    'gaze': '#0891b2',
    'action': '#2563eb',
    'clothes': '#0d9488',
    'body': '#16a34a',
    'expression': '#db2777',
    'eyes': '#0284c7',
    'hair': '#65a30d',
    'object': '#ea580c',
    'effect': '#c026d3',
    'background': '#059669',
    'meta': '#64748b',
    'rest': '#6b7280',
}

SEMANTIC_PRIMARY_ORDER = (
    'subject/count',
    'subject/species', 'subject/character', 'subject', 'series',
    'style/artist', 'style/medium', 'style/art_style', 'style/color', 'style',
    'composition/framing', 'composition/angle', 'composition/focus', 'composition/format', 'composition',
    'action/gaze',
    'action/posture', 'action/gesture', 'action/activity', 'action/holding',
    'action/interaction', 'action/sexual', 'action',
    'clothes/headwear', 'clothes/onepiece', 'clothes/outer', 'clothes/top', 'clothes/bottom',
    'clothes/underwear', 'clothes/legwear', 'clothes/footwear', 'clothes/handwear',
    'clothes/accessory', 'clothes/detail', 'clothes/state', 'clothes',
    'body/face', 'body/skin', 'body/torso', 'body/lower', 'body/limbs', 'body/features', 'body',
    'action/expression',
    'body/eyes',
    'body/hair', 'clothes/hair_acc',
    'object/weapon', 'object/prop', 'object/food', 'object/animal', 'object/vehicle',
    'object/nature', 'object/fluid', 'object/symbol', 'object', 'background/scenery',
    'effect/lighting', 'effect/atmosphere', 'effect/lens', 'effect/motion', 'effect',
    'background/bg_type', 'background/location', 'background/time', 'background',
    'meta/quality', 'meta/aesthetic', 'meta/date', 'meta/rating_tag', 'meta/genre', 'meta/technical', 'meta',
    'text/mark', 'text/in_image', 'text',
    'etc', 'unknown',
)
SEMANTIC_PRIMARY_RANK = {key: idx for idx, key in enumerate(SEMANTIC_PRIMARY_ORDER)}
SEMANTIC_MAIN_FALLBACK_RANK = {
    main: SEMANTIC_PRIMARY_RANK.get(main, 999)
    for main in SEMANTIC_MAIN_CATEGORIES
}

EXTRACTION_PRESETS = (
    {
        'id': 'character-design',
        'label': '캐릭터 디자인',
        'description': '외형·의상·종족만 추출 (인원·캐릭터·그림체·포즈·구도·배경·메타 제외)',
    },
    {
        'id': 'full-scene',
        'label': '씬 전체',
        'description': '장면 전체 태그 유지 (메타·텍스트·그림체·작가·캐릭터·작품 제외)',
    },
    {
        'id': 'pose-composition',
        'label': '포즈 · 구도',
        'description': '인원·구도·행동·배경·이펙트 유지 (외형·의상·캐릭터·작가·메타 제외)',
    },
    {
        'id': 'raw-all',
        'label': '전체 원본',
        'description': '시맨틱 필터 없이 카테고리 토글 그대로 적용',
    },
)
EXTRACTION_PRESET_IDS = tuple(p['id'] for p in EXTRACTION_PRESETS)
EXTRACTION_PRESET_MAP = {p['id']: p for p in EXTRACTION_PRESETS}

SYNTAX_MODES = (
    ('nai', 'NAI', 'NAI 문법: 괄호 이스케이프 없음 · 가중치 w::… ::'),
    ('local', '로컬 \\( \\)', '로컬(SDXL·ILXL): 괄호 \\( \\) 이스케이프 · 가중치 (…:w)'),
    ('anima', 'Anima', 'Anima 문법: artist:→@ · 괄호 \\( \\) 이스케이프 · 가중치 (…:w)'),
)
SYNTAX_MODE_IDS = tuple(item[0] for item in SYNTAX_MODES)

VLM_WEIGHT_MIN = 0.1
VLM_WEIGHT_MAX = 2.0
VLM_WEIGHT_STEP = 0.1
VLM_WEIGHT_DEFAULT = 1.0
VLM_WEIGHT_PRESETS = (0.7, 0.8, 1.0, 1.2, 1.4)

VLM_LINE_BREAK_MODES = ('weight', 'sentence', 'block')
VLM_LINE_BREAK_LABELS = {
    'weight': '줄: 가중치별',
    'sentence': '줄: 문장마다',
    'block': '줄: 한줄붙임',
}
VLM_LINE_BREAK_DESCRIPTIONS = {
    'weight': '가중치가 바뀔 때만 줄바꿈 (같은 가중치 문장끼리 한 블록으로 병합)',
    'sentence': 'V5 문장마다 한 줄씩 줄바꿈',
    'block': '줄바꿈 없이 한 줄로 이어 붙임',
}

KAOMOJI_TAGS = frozenset({
    '0_0', '(o)_(o)', '+_+', '+_-', '._.', '<o>_<o>', '<|>_<|>',
    '=_=', '>_<', '3_3', '6_9', '>_o', '@_@', '^_^',
    'o_o', 'u_u', 'x_x', '|_|', '||_||',
    '>_>', '<_<', 'T_T', 't_t', 'o_O', 'O_o',
    ';)', ':)', ':(', ':d', ':D', ':3', ';d', ';D', '=d', '=D', 'xd', 'xD', 'XD', '>:)',
})


def _is_emoticon_tag(text: str) -> bool:
    return text in KAOMOJI_TAGS or text.lower() in KAOMOJI_TAGS

_UNESCAPED_PAREN_RE = re.compile(r'(?<!\\)([()])')
_WS_RE = re.compile(r'\s+')
_SPLIT_BLACKLIST_RE = re.compile(r'[,\r\n]+')

_PACK_LOCK = threading.Lock()
_PACK_CACHE: dict[str, object] = {}


@dataclass(frozen=True)
class TagItem:
    name: str
    category: str = 'general'
    confidence: Optional[float] = None


@dataclass(frozen=True)
class TagSemanticInfo:
    primary: str
    main: str
    guessed: bool = False


@dataclass
class CopyOutputGroup:
    id: str
    label: str
    color: str
    formatted_tags: list[str] = field(default_factory=list)
    tags: list[TagItem] = field(default_factory=list)


def default_tag_format_settings() -> dict:
    return {
        'extraction_preset': 'raw-all',
        'include_design_props': False,
        'syntax_mode': 'nai',
        'separator': 'comma',
        'trailing_comma': True,
        'line_break_by_category': True,
        'replace_underscores': True,
        'general_threshold': 0.35,
        'character_threshold': 0.75,
        'enabled_categories': {
            'artist': True,
            'copyright': True,
            'character': True,
            'general': True,
            'meta': False,
            'rating': False,
        },
        'blacklist': [],
    }


def merge_tag_format_settings(raw: Optional[Mapping]) -> dict:
    base = default_tag_format_settings()
    if not isinstance(raw, Mapping):
        return base
    preset = raw.get('extraction_preset')
    if preset in EXTRACTION_PRESET_MAP:
        base['extraction_preset'] = preset
    base['include_design_props'] = bool(raw.get('include_design_props', base['include_design_props']))
    syntax = raw.get('syntax_mode')
    if syntax in SYNTAX_MODE_IDS:
        base['syntax_mode'] = syntax
    sep = raw.get('separator')
    if sep in ('comma', 'space'):
        base['separator'] = sep
    for key in ('trailing_comma', 'line_break_by_category', 'replace_underscores'):
        if key in raw:
            base[key] = bool(raw[key])
    for key in ('general_threshold', 'character_threshold'):
        val = raw.get(key)
        if isinstance(val, (int, float)):
            base[key] = max(0.0, min(1.0, float(val)))
    raw_cats = raw.get('enabled_categories')
    if isinstance(raw_cats, Mapping):
        for cat in TAG_CATEGORIES:
            if cat in raw_cats:
                base['enabled_categories'][cat] = bool(raw_cats[cat])
    raw_bl = raw.get('blacklist')
    if isinstance(raw_bl, list):
        base['blacklist'] = parse_blacklist_input(','.join(str(x) for x in raw_bl))
    elif isinstance(raw_bl, str):
        base['blacklist'] = parse_blacklist_input(raw_bl)
    return base


def normalize_tag_name(raw: str) -> str:
    trimmed = _WS_RE.sub('_', str(raw or '').strip())
    if _is_emoticon_tag(trimmed):
        return trimmed
    return trimmed.lower()


def parse_blacklist_input(text: str) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for part in _SPLIT_BLACKLIST_RE.split(str(text or '')):
        norm = normalize_tag_name(part)
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def build_blacklist_set(blacklist: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for raw in blacklist or ():
        norm = normalize_tag_name(raw)
        if norm:
            out.add(norm)
    return out


def format_single_tag(
    name: str,
    category: str = 'general',
    syntax_mode: str = 'nai',
    replace_underscores: bool = True,
) -> str:
    out = str(name or '').strip()
    if replace_underscores and not _is_emoticon_tag(out):
        out = out.replace('_', ' ')
    if syntax_mode == 'anima':
        if out.startswith('artist:'):
            out = '@' + out[len('artist:'):]
        elif category == 'artist' and not out.startswith('@'):
            out = '@' + out
    elif category == 'artist' and not out.startswith('artist:') and not out.startswith('@'):
        out = 'artist:' + out
    if syntax_mode in ('local', 'anima'):
        out = _UNESCAPED_PAREN_RE.sub(r'\\\1', out)
    return out


def wd_category_to_name(cat_code: object) -> str:
    if cat_code == 4 or cat_code == 'character':
        return 'character'
    if cat_code == 9 or cat_code == 'rating':
        return 'rating'
    if cat_code == 1 or cat_code == 'artist':
        return 'artist'
    if cat_code == 3 or cat_code == 'copyright':
        return 'copyright'
    if cat_code == 5 or cat_code == 'meta':
        return 'meta'
    return 'general'


def wd_scores_to_tag_items(scores_payload: Optional[Mapping]) -> list[TagItem]:
    if not isinstance(scores_payload, Mapping):
        return []
    raw_scores = scores_payload.get('scores')
    if not isinstance(raw_scores, list):
        return []
    items: list[TagItem] = []
    for entry in raw_scores:
        if not isinstance(entry, Mapping):
            continue
        tag = entry.get('tag')
        score = entry.get('score')
        if not isinstance(tag, str) or not tag.strip() or not isinstance(score, (int, float)):
            continue
        items.append(
            TagItem(
                name=normalize_tag_name(tag),
                category=wd_category_to_name(entry.get('category', 0)),
                confidence=float(score),
            )
        )
    return items


def passes_threshold(tag: TagItem, general_threshold: float, character_threshold: float) -> bool:
    if tag.confidence is None:
        return True
    if tag.category == 'rating':
        return True
    if tag.category == 'character':
        return tag.confidence >= character_threshold
    return tag.confidence >= general_threshold


def select_display_tags(
    tags: Sequence[TagItem],
    general_threshold: float,
    character_threshold: float,
) -> list[TagItem]:
    result: list[TagItem] = []
    top_rating: Optional[TagItem] = None
    for tag in tags:
        if tag.category == 'rating' and tag.confidence is not None:
            if top_rating is None or tag.confidence > (top_rating.confidence or -1.0):
                top_rating = tag
            continue
        if passes_threshold(tag, general_threshold, character_threshold):
            result.append(tag)
    if top_rating is not None:
        result.append(top_rating)
    return sort_tags_by_category_and_score(result)


def sort_tags_by_category_and_score(tags: Sequence[TagItem]) -> list[TagItem]:
    order_map = {cat: idx for idx, cat in enumerate(CATEGORY_ORDER)}
    return sorted(
        tags,
        key=lambda t: (
            order_map.get(t.category, 99),
            -(t.confidence if t.confidence is not None else 1.0),
            t.name,
        ),
    )


def to_semantic_main(primary: str) -> str:
    main = primary.partition('/')[0]
    return main if main in SEMANTIC_MAIN_CATEGORIES else 'unknown'


def fallback_classify_tag(category: str) -> TagSemanticInfo:
    if category == 'artist':
        return TagSemanticInfo('style/artist', 'style')
    if category == 'copyright':
        return TagSemanticInfo('series', 'series')
    if category == 'character':
        return TagSemanticInfo('subject/character', 'subject')
    if category == 'meta':
        return TagSemanticInfo('meta/technical', 'meta')
    if category == 'rating':
        return TagSemanticInfo('meta/rating_tag', 'meta')
    return TagSemanticInfo('unknown', 'unknown')


def _is_primary_or_sub(primary: str, main: str) -> bool:
    return primary == main or primary.startswith(main + '/')


def resolve_semantic_layout_section(primary: str) -> str:
    if primary == 'subject/count':
        return 'count'
    if _is_primary_or_sub(primary, 'subject') or _is_primary_or_sub(primary, 'series'):
        return 'character'
    if _is_primary_or_sub(primary, 'style'):
        return 'style'
    if _is_primary_or_sub(primary, 'composition'):
        return 'composition'
    if primary == 'action/gaze':
        return 'gaze'
    if _is_primary_or_sub(primary, 'action') and primary != 'action/expression':
        return 'action'
    if _is_primary_or_sub(primary, 'clothes') and primary != 'clothes/hair_acc':
        return 'clothes'
    if _is_primary_or_sub(primary, 'body') and primary not in ('body/hair', 'body/eyes'):
        return 'body'
    if primary == 'action/expression':
        return 'expression'
    if primary == 'body/eyes':
        return 'eyes'
    if primary in ('body/hair', 'clothes/hair_acc'):
        return 'hair'
    if _is_primary_or_sub(primary, 'object') or primary == 'background/scenery':
        return 'object'
    if _is_primary_or_sub(primary, 'effect'):
        return 'effect'
    if _is_primary_or_sub(primary, 'background'):
        return 'background'
    if _is_primary_or_sub(primary, 'meta') or _is_primary_or_sub(primary, 'text'):
        return 'meta'
    return 'rest'


def get_semantic_rank(primary: str) -> int:
    exact = SEMANTIC_PRIMARY_RANK.get(primary)
    if exact is not None:
        return exact
    return SEMANTIC_MAIN_FALLBACK_RANK.get(to_semantic_main(primary), 999)


def make_classification_key(category: str, normalized_name: str) -> str:
    return f'{category}:{normalized_name}'


def lookup_classification(
    classifications: Optional[Mapping[str, TagSemanticInfo]],
    category: str,
    normalized_name: str,
) -> Optional[TagSemanticInfo]:
    if not classifications:
        return None
    typed = make_classification_key(category, normalized_name)
    if typed in classifications:
        return classifications[typed]
    return classifications.get(normalized_name)


def resolve_semantic_for_preset(
    category: str,
    classifications: Optional[Mapping[str, TagSemanticInfo]],
    normalized_name: str,
    pack_available: bool,
) -> Optional[TagSemanticInfo]:
    if not pack_available:
        return None
    return lookup_classification(classifications, category, normalized_name) or fallback_classify_tag(category)


def matches_extraction_preset(
    category: str,
    semantic: Optional[TagSemanticInfo],
    settings: Mapping,
) -> bool:
    preset = settings.get('extraction_preset', 'raw-all')
    if preset == 'raw-all':
        enabled = settings.get('enabled_categories') or {}
        return bool(enabled.get(category, category not in ('meta', 'rating')))

    if semantic is None:
        return category == 'general'

    primary = semantic.primary
    if preset == 'character-design':
        if (
            _is_primary_or_sub(primary, 'body')
            or _is_primary_or_sub(primary, 'clothes')
            or primary == 'subject/species'
        ):
            return True
        if settings.get('include_design_props') and primary in ('object/weapon', 'object/prop'):
            return True
        return False

    if preset == 'full-scene':
        if category in ('artist', 'copyright', 'character', 'meta', 'rating'):
            return False
        if (
            _is_primary_or_sub(primary, 'meta')
            or _is_primary_or_sub(primary, 'text')
            or _is_primary_or_sub(primary, 'style')
            or primary == 'subject/character'
            or _is_primary_or_sub(primary, 'series')
        ):
            return False
        return True

    if preset == 'pose-composition':
        return (
            primary == 'subject/count'
            or _is_primary_or_sub(primary, 'composition')
            or _is_primary_or_sub(primary, 'action')
            or _is_primary_or_sub(primary, 'background')
            or _is_primary_or_sub(primary, 'effect')
        )

    return True


def sort_tags_by_semantic_order(
    tags: Sequence[TagItem],
    classifications: Mapping[str, TagSemanticInfo],
) -> list[TagItem]:
    def key_fn(tag: TagItem):
        norm = normalize_tag_name(tag.name)
        info = lookup_classification(classifications, tag.category, norm) or fallback_classify_tag(tag.category)
        sec = resolve_semantic_layout_section(info.primary)
        return (
            SEMANTIC_LAYOUT_SECTION_RANK.get(sec, 999),
            get_semantic_rank(info.primary),
            -(tag.confidence if tag.confidence is not None else 1.0),
            tag.name,
        )
    return sorted(tags, key=key_fn)


def find_tag_pack_path(data_root: Optional[Path] = None) -> Optional[Path]:
    """환경변수 → 사용자 데이터 폴더 → 패키지 번들 → 인접 TagOrganizer-Public 순으로 태그 팩을 탐색합니다."""
    candidates: list[Path] = []
    env_pack = os.environ.get('TAGORG_PACK', '').strip()
    if env_pack:
        candidates.append(Path(env_pack))
    if data_root is not None:
        root = Path(data_root)
        candidates.append(root / 'data' / 'tagpack.json.gz')
        candidates.append(root / 'tagpack.json.gz')
    pkg_dir = Path(__file__).resolve().parent
    candidates.append(pkg_dir / 'tagpack' / 'tagpack.json.gz')
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        candidates.append(Path(meipass) / 'bmk_studio' / 'tagpack' / 'tagpack.json.gz')
    repo_root = pkg_dir.parent
    candidates.append(repo_root.parent / 'TagOrganizer-Public' / 'build' / 'tagpack.json.gz')
    candidates.append(repo_root.parent / 'TagOrganizer-Public' / 'extension' / 'data' / 'tagpack.json.gz')
    for path in candidates:
        try:
            if path.is_file():
                return path.resolve()
        except OSError:
            continue
    return None


def load_bundled_tag_pack(data_root: Optional[Path] = None):
    """TagPack을 스레드 안전하게 지연 로드합니다. 팩 파일이 없으면 None을 반환합니다."""
    pack_path = find_tag_pack_path(data_root)
    if pack_path is None:
        return None
    cache_key = str(pack_path)
    with _PACK_LOCK:
        cached = _PACK_CACHE.get(cache_key)
        if cached is not None:
            return cached
    try:
        from .vendor.bmk_tag_organizer_core import load_pack
        pack = load_pack(str(pack_path))
    except Exception:
        return None
    with _PACK_LOCK:
        _PACK_CACHE[cache_key] = pack
    return pack


def classify_single_tag(tag: TagItem, pack) -> TagSemanticInfo:
    if tag.category == 'artist':
        return TagSemanticInfo('style/artist', 'style')
    if tag.category == 'copyright':
        return TagSemanticInfo('series', 'series')
    if tag.category == 'character':
        return TagSemanticInfo('subject/character', 'subject')
    if tag.category == 'rating':
        return TagSemanticInfo('meta/rating_tag', 'meta')
    if pack is None:
        return fallback_classify_tag(tag.category)

    from .vendor.bmk_tag_organizer_core import normalize_key, organize

    key = normalize_key(tag.name, pack.kaomoji)
    if not key:
        return fallback_classify_tag(tag.category)
    info, _aliased = pack.resolve(key)
    if info is not None:
        if info.primary and info.primary != 'etc':
            return TagSemanticInfo(info.primary, to_semantic_main(info.primary))
        if tag.category == 'meta':
            return TagSemanticInfo('meta/technical', 'meta')
        return TagSemanticInfo('etc', 'etc')
    if tag.category == 'meta':
        return TagSemanticInfo('meta/technical', 'meta')

    if ',' not in key and '\n' not in key:
        try:
            res = organize(
                key,
                pack,
                {
                    'guess': True,
                    'dedupe': False,
                    'rules': 'off',
                    'input_dialect': 'nai',
                    'output_dialect': 'nai',
                    'sentences': False,
                },
            )
            tokens = getattr(res, 'tokens', ()) or ()
            if len(tokens) == 1:
                tok = tokens[0]
                primary = getattr(tok, 'primary', None)
                if primary and primary not in ('unknown', 'etc'):
                    return TagSemanticInfo(primary, to_semantic_main(primary), guessed=bool(getattr(tok, 'guess', False)))
        except Exception:
            pass
    return TagSemanticInfo('unknown', 'unknown')


def compute_vlm_anchor_tags(
    scores_payload: Optional[Mapping],
    settings: Mapping,
    *,
    pack=None,
    classifications: Optional[Mapping[str, TagSemanticInfo]] = None,
    disabled_names: Iterable[str] = (),
    included_names: Iterable[str] = (),
) -> list[str]:
    """단일·일괄 VLM 보강이 동일한 앵커 태그 집합을 쓰도록 프리셋·임계값·블랙리스트를 통일 계산합니다."""
    if not scores_payload:
        return []
    items = wd_scores_to_tag_items(scores_payload)
    if not items:
        return []
    pack_available = pack is not None or bool(classifications)
    cls = classifications if classifications is not None else (classify_tags(items, pack) if pack is not None else {})
    part = partition_tags_for_ui(
        items,
        settings,
        disabled_names=disabled_names,
        included_names=included_names,
        classifications=cls,
        pack_available=pack_available,
    )
    return [t.name for t in part['selected']]


def classify_tags(tags: Sequence[TagItem], pack) -> dict[str, TagSemanticInfo]:
    result: dict[str, TagSemanticInfo] = {}
    if pack is None:
        return result
    for tag in tags:
        norm = normalize_tag_name(tag.name)
        if not norm:
            continue
        key = make_classification_key(tag.category, norm)
        if key not in result:
            result[key] = classify_single_tag(tag, pack)
    return result


def partition_tags_for_ui(
    tags: Sequence[TagItem],
    settings: Mapping,
    *,
    disabled_names: Iterable[str] = (),
    included_names: Iterable[str] = (),
    classifications: Optional[Mapping[str, TagSemanticInfo]] = None,
    pack_available: Optional[bool] = None,
) -> dict:
    """임계값·블랙리스트·프리셋·사용자 토글을 단일 규칙으로 평가해 표시/제외/복사 그룹을 반환합니다."""
    gen_th = float(settings.get('general_threshold', 0.35))
    char_th = float(settings.get('character_threshold', 0.75))
    display = select_display_tags(tags, gen_th, char_th)
    blacklist_set = build_blacklist_set(settings.get('blacklist') or ())
    disabled_set = {normalize_tag_name(n) for n in disabled_names if n}
    included_set = {normalize_tag_name(n) for n in included_names if n}
    has_cls = bool(classifications)
    pack_ready = has_cls if pack_available is None else bool(pack_available)

    active_all: list[TagItem] = []
    selected: list[TagItem] = []
    excluded_by_preset: list[TagItem] = []
    blacklisted: list[TagItem] = []
    seen: set[str] = set()

    for tag in display:
        norm = normalize_tag_name(tag.name)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        if norm in blacklist_set:
            blacklisted.append(tag)
            continue
        forced = norm in included_set
        semantic = resolve_semantic_for_preset(tag.category, classifications, norm, pack_ready)
        passed_preset = True if forced else matches_extraction_preset(tag.category, semantic, settings)
        if not passed_preset:
            excluded_by_preset.append(tag)
            continue
        active_all.append(tag)
        if norm not in disabled_set:
            selected.append(tag)

    use_semantic = (
        settings.get('extraction_preset', 'raw-all') != 'raw-all'
        and pack_ready
        and classifications is not None
    )
    if use_semantic:
        active_all = sort_tags_by_semantic_order(active_all, classifications)
        selected = sort_tags_by_semantic_order(selected, classifications)

    syntax_mode = settings.get('syntax_mode', 'nai')
    replace_underscores = bool(settings.get('replace_underscores', True))

    def build_groups(tag_list: Sequence[TagItem]) -> list[CopyOutputGroup]:
        groups: list[CopyOutputGroup] = []
        by_id: dict[str, CopyOutputGroup] = {}
        for tag in tag_list:
            if use_semantic:
                norm = normalize_tag_name(tag.name)
                info = lookup_classification(classifications, tag.category, norm) or fallback_classify_tag(tag.category)
                sec = resolve_semantic_layout_section(info.primary)
                gid = sec
                label = SEMANTIC_LAYOUT_SECTION_LABELS[sec]
                color = SEMANTIC_LAYOUT_SECTION_COLORS[sec]
            else:
                gid = tag.category
                label = CATEGORY_LABELS.get(gid, gid)
                color = CATEGORY_COLORS.get(gid, '#64748b')
            grp = by_id.get(gid)
            if grp is None:
                grp = CopyOutputGroup(id=gid, label=label, color=color)
                by_id[gid] = grp
                groups.append(grp)
            grp.tags.append(tag)
            grp.formatted_tags.append(format_single_tag(tag.name, tag.category, syntax_mode, replace_underscores))
        return groups

    return {
        'active_all': active_all,
        'selected': selected,
        'excluded_by_preset': excluded_by_preset,
        'blacklisted': blacklisted,
        'ui_groups': build_groups(active_all),
        'copy_groups': build_groups(selected),
        'use_semantic': use_semantic,
        'pack_available': pack_ready,
    }


def format_copy_groups_to_text(groups: Sequence[CopyOutputGroup], settings: Mapping) -> str:
    if not groups:
        return ''
    is_comma = settings.get('separator', 'comma') == 'comma'
    tag_joiner = ', ' if is_comma else ' '
    trailing = ',' if (is_comma and settings.get('trailing_comma', True)) else ''
    if settings.get('line_break_by_category', True):
        lines = [tag_joiner.join(g.formatted_tags) for g in groups if g.formatted_tags]
        if not lines:
            return ''
        line_joiner = ',\n' if is_comma else '\n'
        return line_joiner.join(lines) + trailing
    all_tags = [t for g in groups for t in g.formatted_tags]
    if not all_tags:
        return ''
    return tag_joiner.join(all_tags) + trailing


def normalize_vlm_weight(value: object) -> float:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return VLM_WEIGHT_DEFAULT
    if num != num or num in (float('inf'), float('-inf')):
        return VLM_WEIGHT_DEFAULT
    clamped = min(VLM_WEIGHT_MAX, max(VLM_WEIGHT_MIN, num))
    return round(clamped * 10.0) / 10.0


def format_vlm_detail_text(raw_text: str, syntax_mode: str = 'nai', style: str = 'phrases') -> str:
    out = _WS_RE.sub(' ', str(raw_text or '').strip())
    if not out:
        return ''
    if style == 'phrases':
        out = re.sub(r'[.,;:\s]+$', '', out).strip()
    else:
        out = re.sub(r'[,;:\s]+$', '', out).strip()
        if out and not re.search(r'[.!?]$', out):
            out = out + '.'
    if syntax_mode in ('local', 'anima'):
        out = _UNESCAPED_PAREN_RE.sub(r'\\\1', out)
    return out


@dataclass(frozen=True)
class VlmOutputSegment:
    """연속 동일 가중치 병합 및 문법 래핑까지 완료된 VLM 출력 세그먼트."""
    weight: float
    is_override: bool
    count: int
    text: str


def resolve_effective_vlm_weight(
    item_weight: Optional[float],
    global_weight: float = VLM_WEIGHT_DEFAULT,
) -> tuple[float, bool]:
    """개별 항목 가중치와 전체 가중치를 합성해 (유효 가중치, 오버라이드 여부)를 반환합니다."""
    base = normalize_vlm_weight(global_weight)
    if item_weight is None:
        return base, False
    normalized = normalize_vlm_weight(item_weight)
    return normalized, abs(normalized - base) > 1e-6


def _wrap_vlm_segment_text(body: str, weight: float, syntax_mode: str) -> str:
    normalized = normalize_vlm_weight(weight)
    if abs(normalized - VLM_WEIGHT_DEFAULT) <= 1e-6:
        return body
    label = f'{normalized:.1f}'
    if syntax_mode in ('local', 'anima'):
        return f'({body}:{label})'
    return f'{label}::{body} ::'


def _unpack_vlm_entry(entry: object) -> tuple[str, Optional[float]]:
    if isinstance(entry, str):
        return entry, None
    if isinstance(entry, Mapping):
        text = str(entry.get('text', ''))
        w = entry.get('weight')
        return text, (None if w is None else normalize_vlm_weight(w))
    if isinstance(entry, (tuple, list)) and len(entry) >= 1:
        text = str(entry[0])
        w = entry[1] if len(entry) >= 2 else None
        return text, (None if w is None else normalize_vlm_weight(w))
    return str(entry or ''), None


def build_vlm_output_segments(
    vlm_details: Sequence[object],
    settings: Mapping,
    vlm_style: str = 'phrases',
    global_weight: float = VLM_WEIGHT_DEFAULT,
    line_break_mode: str = 'weight',
) -> list[VlmOutputSegment]:
    """VLM 자연어 항목을 개별/전체 가중치와 줄바꿈 정책('weight'|'sentence'|'block')에 따라 세그먼트로 묶습니다."""
    syntax_mode = settings.get('syntax_mode', 'nai')
    mode = line_break_mode if line_break_mode in VLM_LINE_BREAK_MODES else 'weight'
    normalized_items: list[tuple[str, float, bool]] = []
    for raw in vlm_details:
        raw_text, raw_weight = _unpack_vlm_entry(raw)
        formatted = format_vlm_detail_text(raw_text, syntax_mode, vlm_style)
        if not formatted:
            continue
        eff_weight, is_override = resolve_effective_vlm_weight(raw_weight, global_weight)
        normalized_items.append((formatted, eff_weight, is_override))

    if not normalized_items:
        return []

    is_comma = settings.get('separator', 'comma') == 'comma'
    item_joiner = ' ' if vlm_style == 'sentences' else (', ' if is_comma else ' ')

    if mode == 'sentence':
        return [
            VlmOutputSegment(
                weight=w,
                is_override=ov,
                count=1,
                text=_wrap_vlm_segment_text(txt, w, syntax_mode),
            )
            for txt, w, ov in normalized_items
        ]

    # 'weight' 및 'block' 모드에서는 인접한 동일 유효 가중치 항목을 하나의 블록으로 자동 병합합니다.
    grouped: list[dict] = []
    for txt, w, ov in normalized_items:
        if grouped and abs(grouped[-1]['weight'] - w) <= 1e-6:
            grouped[-1]['texts'].append(txt)
            grouped[-1]['is_override'] = grouped[-1]['is_override'] or ov
        else:
            grouped.append({'weight': w, 'is_override': ov, 'texts': [txt]})

    return [
        VlmOutputSegment(
            weight=grp['weight'],
            is_override=grp['is_override'],
            count=len(grp['texts']),
            text=_wrap_vlm_segment_text(item_joiner.join(grp['texts']), grp['weight'], syntax_mode),
        )
        for grp in grouped
    ]


def build_vlm_only_copy_text(
    vlm_details: Sequence[object],
    settings: Mapping,
    vlm_style: str = 'phrases',
    vlm_weight: float = VLM_WEIGHT_DEFAULT,
    line_break_mode: str = 'weight',
) -> str:
    mode = line_break_mode if line_break_mode in VLM_LINE_BREAK_MODES else 'weight'
    segments = build_vlm_output_segments(vlm_details, settings, vlm_style, vlm_weight, mode)
    if not segments:
        return ''
    is_comma = settings.get('separator', 'comma') == 'comma'
    is_phrases = vlm_style == 'phrases'
    trailing = ',' if (is_phrases and is_comma and settings.get('trailing_comma', True)) else ''

    if mode == 'block':
        seg_joiner = ', ' if (is_phrases and is_comma) else ' '
        return seg_joiner.join(s.text for s in segments) + trailing

    line_joiner = ',\n' if (is_phrases and is_comma) else '\n'
    return line_joiner.join(s.text for s in segments) + trailing


def build_combined_copy_text(
    groups: Sequence[CopyOutputGroup],
    vlm_details: Sequence[object],
    settings: Mapping,
    vlm_style: str = 'phrases',
    vlm_weight: float = VLM_WEIGHT_DEFAULT,
    line_break_mode: str = 'weight',
) -> str:
    # 카테고리 줄바꿈이 OFF이면 V5 문장도 줄바꿈 없이 한 줄로 이어서 출력합니다.
    effective_lb = line_break_mode if settings.get('line_break_by_category', True) else 'block'
    vlm_block = build_vlm_only_copy_text(vlm_details, settings, vlm_style, vlm_weight, effective_lb)
    if not vlm_block:
        return format_copy_groups_to_text(groups, settings)
    if not groups:
        return vlm_block
    is_comma = settings.get('separator', 'comma') == 'comma'
    tag_joiner = ', ' if is_comma else ' '
    if settings.get('line_break_by_category', True):
        tag_lines = [tag_joiner.join(g.formatted_tags) for g in groups if g.formatted_tags]
        if not tag_lines:
            return vlm_block
        line_joiner = ',\n' if is_comma else '\n'
        return f'{line_joiner.join(tag_lines)}{line_joiner}{vlm_block}'
    all_tags = [t for g in groups for t in g.formatted_tags]
    if not all_tags:
        return vlm_block
    return f'{tag_joiner.join(all_tags)}{tag_joiner}{vlm_block}'


_NAI_WEIGHT_WRAP_RE = re.compile(r'^-?\d+(?:\.\d+)?::(.+?)\s*::\s*$')
_NAI_PAIRED_BLOCK_RE = re.compile(r'(?:^|(?<=[\s,;:{\[\(]))-?\d+(?:\.\d+)?::(.*?)::')
_NAI_LEADING_WEIGHT_RE = re.compile(r'(?:^|(?<=,))\s*-?\d+(?:\.\d+)?::')
_SD_WEIGHT_WRAP_RE = re.compile(r'^\((.+):\s*-?\d+(?:\.\d+)?\s*\)$')
_UNESCAPE_PAREN_RE = re.compile(r'\\([()\[\]{}])')
_LORA_INLINE_RE = re.compile(r'<(?:lora|lyco|hypernet|embedding):[^<>]+>', re.I)


def _strip_prompt_tag_weight(raw: str) -> str:
    """NAI/A1111/ComfyUI 가중치 래퍼(혼합 중첩·멀티태그 불균형 조각 포함)를 정리합니다."""
    s = raw.strip()
    if not s:
        return ''
    if _is_emoticon_tag(s):
        return s

    # 균형 래퍼({{{a}}}, (a:1.2))와 멀티태그 불균형 조각({[blue eyes], long hair})을 변화가 없을 때까지 반복 정리
    while True:
        prev = s
        if _is_emoticon_tag(s):
            break
        m = _NAI_WEIGHT_WRAP_RE.match(s)
        if m:
            s = m.group(1).strip()
            continue
        m = _SD_WEIGHT_WRAP_RE.match(s)
        if m:
            s = m.group(1).strip()
            continue
        if len(s) >= 2 and ((s[0] == '{' and s[-1] == '}') or (s[0] == '[' and s[-1] == ']')):
            inner = s[1:-1].strip()
            if inner:
                s = inner
                continue
        if len(s) >= 2 and s[0] == '(' and s[-1] == ')':
            depth = 0
            wraps_whole = True
            for idx, ch in enumerate(s):
                if ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth == 0 and idx < len(s) - 1:
                        wraps_whole = False
                        break
            if wraps_whole and depth == 0:
                s = s[1:-1].strip()
                continue

        changed_unbalanced = False
        for open_ch, close_ch in (('{', '}'), ('[', ']')):
            open_c = s.count(open_ch) - s.count('\\' + open_ch)
            close_c = s.count(close_ch) - s.count('\\' + close_ch)
            if open_c > close_c and s.startswith(open_ch):
                strip_n = min(open_c - close_c, len(s) - len(s.lstrip(open_ch)))
                if strip_n > 0:
                    s = s[strip_n:].lstrip()
                    changed_unbalanced = True
            elif close_c > open_c and s.endswith(close_ch):
                strip_n = min(close_c - open_c, len(s) - len(s.rstrip(close_ch)))
                if strip_n > 0:
                    s = s[:-strip_n].rstrip()
                    changed_unbalanced = True
        if not changed_unbalanced and not _is_emoticon_tag(s):
            open_c = s.count('(') - s.count(r'\(')
            close_c = s.count(')') - s.count(r'\)')
            if open_c > close_c and s.startswith('('):
                strip_n = min(open_c - close_c, len(s) - len(s.lstrip('(')))
                if strip_n > 0:
                    s = s[strip_n:].lstrip()
                    changed_unbalanced = True
            elif close_c > open_c:
                m_tail = re.match(r'^(.+?):\s*-?\d+(?:\.\d+)?\s*\)+$', s)
                if m_tail:
                    s = m_tail.group(1).strip()
                    changed_unbalanced = True
                elif s.endswith(')'):
                    strip_n = min(close_c - open_c, len(s) - len(s.rstrip(')')))
                    if strip_n > 0:
                        s = s[:-strip_n].rstrip()
                        changed_unbalanced = True
        if s == prev:
            break

    s = _UNESCAPE_PAREN_RE.sub(r'\1', s)
    return s.strip()


def parse_prompt_tags(prompt_text: str) -> list[TagItem]:
    """로컬 이미지 원본 프롬프트 문자열에서 비교용 정규화 태그 목록을 추출합니다."""
    if not prompt_text or not str(prompt_text).strip():
        return []
    result: list[TagItem] = []
    seen: set[str] = set()
    for line in str(prompt_text).splitlines():
        clean_line = line.split('//', 1)[0].strip()
        if not clean_line:
            continue
        # 1) LoRA/LyCORIS/Hypernet 인라인 구문을 쉼표로 치환해 연속 구문(<lora:a> <lora:b>) 및 태그 뒤 부착 구문 제거
        clean_line = _LORA_INLINE_RE.sub(',', clean_line)
        # 2) 짝을 이루는 NAI 가중치 블록(1.2::score 9::, 1.2::a::0.8::b::)을 경계 쉼표로 안전하게 풀기
        clean_line = _NAI_PAIRED_BLOCK_RE.sub(lambda m: f',{m.group(1)},', clean_line)
        # 3) 닫히지 않은 잔여 줄 시작/쉼표 뒤 NAI 여는 가중치 및 잔여 '::' 경계 정리
        clean_line = _NAI_LEADING_WEIGHT_RE.sub('', clean_line)
        clean_line = clean_line.replace('::', ',')
        for part in clean_line.split(','):
            cleaned = _strip_prompt_tag_weight(part)
            if not cleaned:
                continue
            category = 'general'
            if not _is_emoticon_tag(cleaned):
                if cleaned.startswith('@') and len(cleaned) > 1:
                    category = 'artist'
                    cleaned = cleaned[1:].strip()
                elif cleaned.lower().startswith('artist:'):
                    category = 'artist'
                    cleaned = cleaned.split(':', 1)[1].strip()
            norm = normalize_tag_name(cleaned)
            if not norm or norm in seen:
                continue
            seen.add(norm)
            result.append(TagItem(name=norm, category=category, confidence=None))
    return result


def compare_source_and_ai_tags(
    source_tags: Sequence[TagItem],
    ai_tags: Sequence[TagItem],
) -> dict[str, list[TagItem]]:
    """원본 메타데이터 프롬프트 태그와 WD14 AI 추정 태그를 비교해 일치/원본만/AI만/합집합을 반환합니다."""
    src_map: dict[str, TagItem] = {}
    for t in source_tags:
        key = normalize_tag_name(t.name)
        if key and key not in src_map:
            src_map[key] = TagItem(name=key, category=t.category, confidence=None)

    ai_map: dict[str, TagItem] = {}
    for t in ai_tags:
        key = normalize_tag_name(t.name)
        if key and key not in ai_map:
            ai_map[key] = TagItem(name=key, category=t.category, confidence=t.confidence)

    both: list[TagItem] = []
    source_only: list[TagItem] = []
    ai_only: list[TagItem] = []

    for key, s_tag in src_map.items():
        a_tag = ai_map.get(key)
        if a_tag is not None:
            both.append(TagItem(name=key, category=a_tag.category, confidence=a_tag.confidence))
        else:
            source_only.append(s_tag)

    for key, a_tag in ai_map.items():
        if key not in src_map:
            ai_only.append(a_tag)

    both_sorted = sort_tags_by_category_and_score(both)
    source_only_sorted = sort_tags_by_category_and_score(source_only)
    ai_only_sorted = sort_tags_by_category_and_score(ai_only)
    union_sorted = sort_tags_by_category_and_score([*both_sorted, *source_only_sorted, *ai_only_sorted])
    return {
        'both': both_sorted,
        'source_only': source_only_sorted,
        'ai_only': ai_only_sorted,
        'union': union_sorted,
    }
