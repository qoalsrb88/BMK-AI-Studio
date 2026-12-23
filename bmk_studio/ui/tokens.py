"""3종 테마 디자인 토큰 (Midnight Slate 다크 · Neutral Graphite 중립 다크 · Crisp Light) 및 타이포·색상 유틸."""
from __future__ import annotations

from PySide6.QtGui import QFontDatabase

# 색감 판단용 중립 캔버스(기존 호환) 및 어두운 중립 매트
CANVAS = '#66696e'
CANVAS_DARK = '#18191c'
CANVAS_TEXT = '#d9dce1'

# 4px 기반 간격 스케일 및 표준 컨트롤 높이
SPACE = (4, 8, 12, 16)
CONTROL = 32

THEME_LABELS = (
    ('light', '라이트 (Crisp Light)'),
    ('dark', '다크 (Midnight Slate · 추천)'),
    ('graphite', '중립 다크 (Neutral Graphite · 색보정용)'),
)

THEMES = {
    'light': dict(
        bg='#f3f5f8',
        surface='#ffffff',
        surface2='#eaf0f7',
        surface_hover='#e2eaf4',
        well='#f8fafc',
        fg='#161b26',
        muted='#64748b',
        border='#d8e0eb',
        border_strong='#b4c2d4',
        accent='#2563eb',
        accent_hover='#1d4ed8',
        accent_pressed='#1e40af',
        accent_bg='rgba(37, 99, 235, 0.11)',
        accent_border='rgba(37, 99, 235, 0.42)',
        accent_fg='#1d4ed8',
        on_accent='#ffffff',
        selected='#dbeafe',
        disabled='#94a3b8',
        vlm='#7c3aed',
        vlm_hover='#6d28d9',
        vlm_bg='rgba(124, 58, 237, 0.10)',
        vlm_bg_hover='rgba(124, 58, 237, 0.18)',
        vlm_border='rgba(124, 58, 237, 0.36)',
        vlm_fg='#6d28d9',
        ok='#059669',
        ok_bg='rgba(5, 150, 105, 0.12)',
        ok_border='rgba(5, 150, 105, 0.35)',
        ok_fg='#047857',
        warn='#d97706',
        warn_bg='rgba(217, 119, 6, 0.12)',
        warn_border='rgba(217, 119, 6, 0.36)',
        warn_fg='#b45309',
        danger='#dc2626',
        danger_bg='rgba(220, 38, 38, 0.10)',
        danger_border='rgba(220, 38, 38, 0.36)',
        danger_fg='#b91c1c',
        thumb_mat='#e8edf4',
        shadow='rgba(15, 23, 42, 0.14)',
        is_dark=False,
    ),
    # booru-tag-extractor의 Deep Midnight Slate 디자인 언어 직계 진화
    'dark': dict(
        bg='#0e1117',
        surface='#151b24',
        surface2='#1c2432',
        surface_hover='#243044',
        well='#0b0f16',
        fg='#eef2f8',
        muted='#94a3b8',
        border='#283244',
        border_strong='#44546d',
        accent='#3b82f6',
        accent_hover='#2563eb',
        accent_pressed='#1d4ed8',
        accent_bg='rgba(59, 130, 246, 0.18)',
        accent_border='rgba(96, 165, 250, 0.56)',
        accent_fg='#93c5fd',
        on_accent='#ffffff',
        selected='#1d3354',
        disabled='#5c697d',
        vlm='#a855f7',
        vlm_hover='#9333ea',
        vlm_bg='rgba(168, 85, 247, 0.18)',
        vlm_bg_hover='rgba(168, 85, 247, 0.30)',
        vlm_border='rgba(192, 132, 252, 0.50)',
        vlm_fg='#e9d5ff',
        ok='#34d399',
        ok_bg='rgba(52, 211, 153, 0.14)',
        ok_border='rgba(52, 211, 153, 0.36)',
        ok_fg='#6ee7b7',
        warn='#fbbf24',
        warn_bg='rgba(251, 191, 36, 0.14)',
        warn_border='rgba(251, 191, 36, 0.38)',
        warn_fg='#fde68a',
        danger='#f87171',
        danger_bg='rgba(248, 113, 113, 0.16)',
        danger_border='rgba(248, 113, 113, 0.44)',
        danger_fg='#fecaca',
        thumb_mat='#0b0f16',
        shadow='rgba(0, 0, 0, 0.45)',
        is_dark=True,
    ),
    # 이미지 색보정·톤 복원 시 색 편향을 줄이는 중립 딥 그라파이트 다크
    'graphite': dict(
        bg='#141518',
        surface='#1c1e22',
        surface2='#25282e',
        surface_hover='#2e323a',
        well='#101114',
        fg='#e8eaed',
        muted='#98a0aa',
        border='#31353e',
        border_strong='#4e5461',
        accent='#4c9aff',
        accent_hover='#3584f0',
        accent_pressed='#246fd6',
        accent_bg='rgba(76, 154, 255, 0.18)',
        accent_border='rgba(76, 154, 255, 0.55)',
        accent_fg='#9ec5ff',
        on_accent='#08121e',
        selected='#23364f',
        disabled='#666d78',
        vlm='#a855f7',
        vlm_hover='#9333ea',
        vlm_bg='rgba(168, 85, 247, 0.18)',
        vlm_bg_hover='rgba(168, 85, 247, 0.28)',
        vlm_border='rgba(192, 132, 252, 0.48)',
        vlm_fg='#e9d5ff',
        ok='#34d399',
        ok_bg='rgba(52, 211, 153, 0.14)',
        ok_border='rgba(52, 211, 153, 0.36)',
        ok_fg='#6ee7b7',
        warn='#fbbf24',
        warn_bg='rgba(251, 191, 36, 0.14)',
        warn_border='rgba(251, 191, 36, 0.38)',
        warn_fg='#fde68a',
        danger='#f87171',
        danger_bg='rgba(248, 113, 113, 0.16)',
        danger_border='rgba(248, 113, 113, 0.44)',
        danger_fg='#fecaca',
        thumb_mat='#0f1013',
        shadow='rgba(0, 0, 0, 0.48)',
        is_dark=True,
    ),
}


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """#RRGGBB 문자열을 (r, g, b) 튜플로 변환합니다."""
    text = (color or '#64748b').strip().lstrip('#')
    if len(text) == 3:
        text = ''.join(ch * 2 for ch in text)
    if len(text) != 6:
        return (100, 116, 139)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return (100, 116, 139)


def rgba(color: str, alpha: float) -> str:
    """#RRGGBB 색상에 투명도를 적용한 QSS rgba(...) 문자열을 생성합니다."""
    r, g, b = hex_to_rgb(color)
    clamped = max(0.0, min(1.0, float(alpha)))
    return f'rgba({r}, {g}, {b}, {clamped:.3f})'


_CACHED_FONT_STACK: str | None = None


def pick_ui_font_family() -> str:
    """시스템에 설치된 폰트를 점검해 Pretendard 우선 모던 한글/영문 폰트 스택을 반환합니다."""
    global _CACHED_FONT_STACK
    if _CACHED_FONT_STACK is not None:
        return _CACHED_FONT_STACK
    try:
        families = set(QFontDatabase.families())
    except Exception:
        families = set()
    preferred = []
    for candidate in ('Pretendard Variable', 'Pretendard', 'Segoe UI Variable Display', 'Segoe UI Variable', 'Segoe UI', 'Malgun Gothic'):
        if candidate in families and candidate not in preferred:
            preferred.append(candidate)
    if 'Segoe UI' not in preferred:
        preferred.append('Segoe UI')
    if 'Malgun Gothic' not in preferred:
        preferred.append('Malgun Gothic')
    _CACHED_FONT_STACK = ', '.join(f'"{name}"' for name in preferred)
    return _CACHED_FONT_STACK
