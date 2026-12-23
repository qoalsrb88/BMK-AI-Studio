"""모듈형 QSS 컴파일러 — 디자인 토큰 단일 진실 공급원(SSOT) 기반."""
from __future__ import annotations

from .tokens import FONT_SIZE_DEFAULT, normalize_font_size, pick_ui_font_family


def build_stylesheet(t: dict, asset_fn, *, font_size: int = FONT_SIZE_DEFAULT) -> str:
    """테마 토큰 딕셔너리·글꼴 크기(13~16px)·SVG 에셋 생성기로 전체 앱 QSS를 컴파일합니다."""
    fs_body = normalize_font_size(font_size)
    fs_sub = max(12, fs_body - 1)
    fs_micro = max(12, fs_body - 2)
    fs_card = fs_body
    fs_mark = fs_body + 1
    fs_title = fs_body + 2
    bg = t['bg']
    surface = t['surface']
    surface2 = t['surface2']
    surface_hover = t.get('surface_hover', surface2)
    well = t.get('well', bg)
    fg = t['fg']
    muted = t['muted']
    border = t['border']
    border_strong = t.get('border_strong', border)
    accent = t['accent']
    accent_hover = t['accent_hover']
    accent_pressed = t['accent_pressed']
    accent_bg = t.get('accent_bg', t['selected'])
    accent_border = t.get('accent_border', accent)
    accent_fg = t.get('accent_fg', accent)
    on_accent = t['on_accent']
    selected = t['selected']
    disabled = t['disabled']

    vlm = t.get('vlm', '#a855f7')
    vlm_bg = t.get('vlm_bg', selected)
    vlm_bg_hover = t.get('vlm_bg_hover', selected)
    vlm_border = t.get('vlm_border', vlm)
    vlm_fg = t.get('vlm_fg', fg)

    ok_bg = t.get('ok_bg', surface2)
    ok_border = t.get('ok_border', border)
    ok_fg = t.get('ok_fg', fg)

    warn_bg = t.get('warn_bg', surface2)
    warn_border = t.get('warn_border', border)
    warn_fg = t.get('warn_fg', fg)

    danger = t.get('danger', '#f87171')
    danger_bg = t.get('danger_bg', surface2)
    danger_border = t.get('danger_border', danger)
    danger_fg = t.get('danger_fg', danger)

    is_dark = bool(t.get('is_dark', False))
    vlm_card_top = 'rgba(168, 85, 247, 0.10)' if is_dark else 'rgba(124, 58, 237, 0.05)'
    slider_handle_bg = '#eef2f8' if is_dark else '#ffffff'

    chevron_down = asset_fn('chevron-down', muted)
    chevron_up = asset_fn('chevron-up', muted)
    close_ic = asset_fn('close', muted)
    check_ic = asset_fn('check', on_accent, 12)
    font_family = pick_ui_font_family()

    return f'''
    QWidget {{
        font-family: {font_family};
        font-size: {fs_body}px;
        color: {fg};
    }}
    QMainWindow, QDialog, QMessageBox {{
        background: {bg};
    }}

    /* === 상단 슬림 헤더 & 브랜드 === */
    QFrame#header {{
        background: {surface};
        border: 0;
        border-bottom: 1px solid {border};
    }}
    QLabel#brandMark {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d4ed8, stop:1 #0f766e);
        color: #f8fafc;
        border-radius: 8px;
        font-size: {fs_mark}px;
        font-weight: 800;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
    }}
    QLabel#brand {{
        font-size: {fs_title}px;
        font-weight: 700;
        color: {fg};
        padding: 0 4px 0 0;
    }}
    QStatusBar {{
        background: {surface};
        color: {muted};
        border-top: 1px solid {border};
        font-size: {fs_sub}px;
    }}
    QStatusBar::item {{ border: 0; }}

    /* === 카드 컨테이너 === */
    QFrame[card="true"], QFrame[card="default"] {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 10px;
    }}
    QFrame[card="accent"] {{
        background: {surface};
        border: 1px solid {accent_border};
        border-radius: 10px;
    }}
    QFrame[card="vlm"] {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {vlm_card_top}, stop:0.45 {surface}, stop:1 {surface});
        border: 1px solid {vlm_border};
        border-radius: 10px;
    }}
    QFrame[card="warn"] {{
        background: {warn_bg};
        border: 1px solid {warn_border};
        border-radius: 10px;
    }}
    QFrame[card="danger"] {{
        background: {surface};
        border: 1px solid {danger_border};
        border-radius: 10px;
    }}
    QFrame[card="subtle"] {{
        background: {well};
        border: 1px solid {border};
        border-radius: 9px;
    }}
    QFrame#toastCard {{
        background: {surface2};
        border: 1px solid {accent_border};
        border-radius: 10px;
    }}
    QDialog#commandPalette {{
        background: {surface};
        border: 1px solid {accent_border};
    }}
    QLineEdit#paletteSearch {{
        background: {well};
        border: 1px solid {accent_border};
        border-radius: 8px;
        padding: 8px 11px;
        font-size: {fs_mark}px;
    }}
    QListWidget#paletteList {{
        background: {well};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 4px;
    }}
    QListWidget#paletteList::item {{
        padding: 7px 10px;
        border-radius: 6px;
        margin: 1px 0;
    }}
    QListWidget#paletteList::item:selected {{
        background: {accent_bg};
        color: {fg};
        border: 1px solid {accent_border};
    }}
    QFrame#floatingBatchBar {{
        background: {surface};
        border: 1px solid {accent_border};
        border-radius: 14px;
    }}
    QFrame#floatingBatchBar QPushButton {{
        padding: 4px 10px;
        min-height: 18px;
        font-size: {fs_sub}px;
        border-radius: 8px;
    }}
    QPushButton[breadcrumb="true"] {{
        background: transparent;
        color: {muted};
        border: 1px solid transparent;
        border-radius: 9px;
        padding: 2px 8px;
        min-height: 18px;
        font-size: {fs_sub}px;
        font-weight: 600;
    }}
    QPushButton[breadcrumb="true"]:hover {{
        background: {surface2};
        color: {fg};
        border-color: {border};
    }}
    QPushButton[breadcrumb="current"] {{
        background: {accent_bg};
        color: {accent_fg};
        border: 1px solid {accent_border};
        border-radius: 9px;
        padding: 2px 9px;
        min-height: 18px;
        font-size: {fs_sub}px;
        font-weight: 700;
    }}
    QPushButton[breadcrumb="current"]:hover {{
        border-color: {accent};
    }}
    QListWidget[dropTarget="true"] {{
        background: {well};
        border: 1px dashed {border_strong};
        border-radius: 8px;
        padding: 4px;
    }}
    QListWidget[dropTarget="true"][dropActive="true"] {{
        background: {accent_bg};
        border: 2px dashed {accent};
    }}

    /* === 타이포그래피 라벨 === */
    QLabel {{ background: transparent; }}
    QLabel[role="section"] {{
        font-size: {fs_sub}px;
        font-weight: 700;
        color: {muted};
        padding: 6px 0 2px 0;
    }}
    QLabel[role="cardTitle"] {{
        font-size: {fs_card}px;
        font-weight: 700;
        color: {fg};
    }}
    QLabel[role="title"] {{
        font-size: {fs_title}px;
        font-weight: 700;
        color: {fg};
    }}
    QLabel[role="field"] {{
        font-size: {fs_sub}px;
        font-weight: 600;
        color: {fg};
    }}
    QLabel[role="muted"] {{
        color: {muted};
        font-size: {fs_sub}px;
    }}
    QLabel[role="micro"] {{
        color: {muted};
        font-size: {fs_micro}px;
    }}
    QLabel[role="summary"] {{
        color: {accent_fg};
        font-size: {fs_micro}px;
        font-weight: 600;
    }}
    QLabel[role="countPill"] {{
        background: {surface2};
        border: 1px solid {border};
        border-radius: 9px;
        padding: 1px 7px;
        color: {accent_fg};
        font-size: {fs_micro}px;
        font-weight: 700;
    }}

    /* === 상태 필 배지 === */
    QLabel[statusPill="idle"], QPushButton[statusPill="idle"] {{
        background: {surface2};
        border: 1px solid {border};
        border-radius: 11px;
        padding: 2px 9px;
        color: {muted};
        font-size: {fs_micro}px;
        font-weight: 600;
        min-height: 18px;
    }}
    QLabel[statusPill="ok"], QPushButton[statusPill="ok"] {{
        background: {ok_bg};
        border: 1px solid {ok_border};
        border-radius: 11px;
        padding: 2px 9px;
        color: {ok_fg};
        font-size: {fs_micro}px;
        font-weight: 700;
        min-height: 18px;
    }}
    QLabel[statusPill="vlm"], QPushButton[statusPill="vlm"] {{
        background: {vlm_bg};
        border: 1px solid {vlm_border};
        border-radius: 11px;
        padding: 2px 9px;
        color: {vlm_fg};
        font-size: {fs_micro}px;
        font-weight: 700;
        min-height: 18px;
    }}
    QLabel[statusPill="info"], QPushButton[statusPill="info"] {{
        background: {accent_bg};
        border: 1px solid {accent_border};
        border-radius: 11px;
        padding: 2px 9px;
        color: {accent_fg};
        font-size: {fs_micro}px;
        font-weight: 700;
        min-height: 18px;
    }}
    QLabel[statusPill="warn"], QPushButton[statusPill="warn"] {{
        background: {warn_bg};
        border: 1px solid {warn_border};
        border-radius: 11px;
        padding: 2px 9px;
        color: {warn_fg};
        font-size: {fs_micro}px;
        font-weight: 700;
        min-height: 18px;
    }}
    QPushButton[statusPill]:hover {{
        border-color: {border_strong};
    }}

    /* === 입력 필드 & 웰 에디터 === */
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background: {well};
        color: {fg};
        border: 1px solid {border};
        border-radius: 7px;
        padding: 5px 9px;
        min-height: 20px;
        selection-background-color: {accent};
        selection-color: {on_accent};
    }}
    QPlainTextEdit[well="true"], QTextEdit[well="true"] {{
        background: {well};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 7px 9px;
    }}
    QListView, QTreeView, QListWidget, QTreeWidget {{
        background: {surface};
        color: {fg};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 3px;
        selection-background-color: {selected};
        outline: 0;
    }}
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
        border-color: {border_strong};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {accent};
    }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {disabled};
        background: {bg};
    }}
    QLineEdit[readOnly="true"], QPlainTextEdit[readOnly="true"] {{
        background: {well};
    }}
    QComboBox::drop-down {{ border: 0; width: 24px; subcontrol-origin: padding; subcontrol-position: center right; }}
    QComboBox::down-arrow {{ image: url({chevron_down}); width: 14px; height: 14px; }}
    QComboBox QAbstractItemView {{
        background: {surface};
        color: {fg};
        border: 1px solid {border_strong};
        border-radius: 8px;
        padding: 4px;
        selection-background-color: {selected};
        selection-color: {fg};
        outline: 0;
    }}
    QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        border: 0; width: 18px; background: transparent;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({chevron_up}); width: 10px; height: 10px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({chevron_down}); width: 10px; height: 10px; }}

    /* === 버튼 위계 (Secondary / Primary / VLM / Danger / Ghost / Segment / Pill) === */
    QPushButton {{
        background: {surface2};
        color: {fg};
        border: 1px solid {border};
        border-radius: 7px;
        padding: 5px 11px;
        min-height: 18px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background: {surface_hover};
        border-color: {border_strong};
    }}
    QPushButton:pressed {{
        background: {selected};
    }}
    QPushButton:focus {{
        border: 1px solid {accent};
    }}
    QPushButton:disabled {{
        color: {disabled};
        background: {bg};
        border-color: {border};
    }}
    QPushButton[primary="true"] {{
        background: {accent};
        color: {on_accent};
        border: 1px solid {accent};
        font-weight: 700;
    }}
    QPushButton[primary="true"]:hover {{
        background: {accent_hover};
        border-color: {accent_hover};
    }}
    QPushButton[primary="true"]:pressed {{
        background: {accent_pressed};
        border-color: {accent_pressed};
    }}
    QPushButton[primary="true"]:disabled {{
        background: {surface2};
        color: {disabled};
        border-color: {border};
    }}
    QPushButton[vlm="true"] {{
        background: {vlm_bg};
        color: {vlm_fg};
        border: 1px solid {vlm_border};
        font-weight: 700;
    }}
    QPushButton[vlm="true"]:hover {{
        background: {vlm_bg_hover};
        border-color: {vlm};
    }}
    QPushButton[vlm="true"]:disabled {{
        background: {bg};
        color: {disabled};
        border-color: {border};
    }}
    QPushButton[danger="true"] {{
        background: {danger_bg};
        color: {danger_fg};
        border: 1px solid {danger_border};
        font-weight: 700;
    }}
    QPushButton[danger="true"]:hover {{
        border-color: {danger};
    }}
    QPushButton[ghost="true"] {{
        background: transparent;
        border: 1px solid transparent;
        padding: 4px;
        font-weight: 500;
    }}
    QPushButton[ghost="true"][labelled="true"] {{
        padding: 5px 9px;
    }}
    QPushButton[ghost="true"]:hover {{
        background: {surface2};
        border-color: {border};
    }}
    QPushButton[ghost="true"]:pressed {{
        background: {selected};
    }}
    QPushButton[ghost="true"]:checked {{
        background: {accent_bg};
        border-color: {accent_border};
        color: {accent_fg};
    }}
    QPushButton[ghost="true"]:disabled {{
        background: transparent;
        border-color: transparent;
    }}
    QPushButton[link="true"] {{
        background: transparent;
        border: 0;
        color: {accent_fg};
        padding: 2px 4px;
        min-height: 18px;
        font-size: {fs_sub}px;
        font-weight: 600;
    }}
    QPushButton[link="true"]:hover {{
        text-decoration: underline;
    }}
    QPushButton[role="section"] {{
        text-align: left;
        font-size: {fs_sub}px;
        font-weight: 700;
        color: {fg};
        background: transparent;
        border: 0;
        padding: 2px 0;
        min-height: 18px;
    }}
    QPushButton[role="section"]:hover {{
        color: {accent_fg};
        background: transparent;
    }}
    QPushButton[role="section"]:checked, QPushButton[role="section"]:pressed, QPushButton[role="section"]:focus {{
        background: transparent;
        border: 0;
    }}
    QPushButton[chip="true"] {{
        background: {accent_bg};
        color: {fg};
        border: 1px solid {accent_border};
        border-radius: 11px;
        padding: 2px 9px;
        font-size: {fs_sub}px;
        font-weight: 600;
        min-height: 18px;
    }}
    QPushButton[chip="true"]:hover {{
        border-color: {accent};
        background: {selected};
    }}
    QPushButton[chip="true"]:disabled {{
        background: {surface2};
        color: {muted};
        border-color: {border};
    }}
    QPushButton[pillToggle="true"], QPushButton[pillToggle="amber"] {{
        background: {surface2};
        color: {muted};
        border: 1px solid {border};
        border-radius: 12px;
        padding: 3px 10px;
        font-size: {fs_micro}px;
        font-weight: 600;
        min-height: 20px;
    }}
    QPushButton[pillToggle="true"]:hover, QPushButton[pillToggle="amber"]:hover {{
        color: {fg};
        border-color: {border_strong};
    }}
    QPushButton[pillToggle="true"]:checked {{
        background: {accent_bg};
        color: {accent_fg};
        border-color: {accent_border};
    }}
    QPushButton[pillToggle="amber"]:checked {{
        background: {warn_bg};
        color: {warn_fg};
        border-color: {warn_border};
    }}
    QPushButton::menu-indicator {{
        image: url({chevron_down});
        width: 12px;
        height: 12px;
        subcontrol-origin: padding;
        subcontrol-position: center right;
        right: 6px;
    }}

    /* === 세그먼트 필 컨트롤 === */
    QFrame[segGroup="true"] {{
        background: {well};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 0px;
    }}
    QPushButton[seg="true"] {{
        background: transparent;
        color: {muted};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 3px 6px;
        min-height: 20px;
        min-width: 0px;
        font-size: {fs_micro}px;
        font-weight: 600;
    }}
    QPushButton[seg="true"]:hover {{
        color: {fg};
        background: {surface};
    }}
    QPushButton[seg="true"]:checked {{
        background: {accent_bg};
        color: {fg};
        border: 1px solid {accent_border};
    }}
    QPushButton[seg="compact"] {{
        background: transparent;
        color: {muted};
        border: 1px solid transparent;
        border-radius: 5px;
        padding: 2px 8px;
        min-height: 18px;
        font-size: {fs_micro}px;
        font-weight: 600;
    }}
    QPushButton[seg="compact"]:hover {{
        color: {fg};
    }}
    QPushButton[seg="compact"]:checked {{
        background: {surface2};
        color: {accent_fg};
        border: 1px solid {accent_border};
    }}

    /* === 체크박스 · 라디오 === */
    QCheckBox, QRadioButton {{ spacing: 7px; padding: 2px 0; }}
    QCheckBox::indicator, QRadioButton::indicator {{
        width: 15px;
        height: 15px;
        border: 1px solid {border_strong};
        border-radius: 4px;
        background: {well};
    }}
    QRadioButton::indicator {{ border-radius: 8px; }}
    QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {accent}; }}
    QCheckBox::indicator:checked, QCheckBox::indicator:indeterminate {{
        background: {accent};
        border-color: {accent};
        image: url({check_ic});
    }}
    QRadioButton::indicator:checked {{ border: 5px solid {accent}; }}
    QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
        border-color: {border};
        background: {bg};
    }}
    QCheckBox::indicator:checked:disabled {{
        background: {border};
        border-color: {border};
    }}

    /* === 탭 바 === */
    QTabWidget::pane {{ border: 0; }}
    QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
    QTabBar::tab {{
        background: transparent;
        color: {muted};
        padding: 7px 9px;
        margin-right: 1px;
        border-bottom: 2px solid transparent;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{ color: {fg}; }}
    QTabBar::tab:selected {{
        color: {accent_fg};
        border-bottom: 2px solid {accent};
        font-weight: 600;
    }}
    QTabBar#mainNav::tab {{
        font-size: {fs_card}px;
        padding: 8px 14px;
    }}
    QTabBar#segment::tab {{
        background: {surface};
        color: {muted};
        border: 1px solid {border};
        padding: 5px 11px;
        min-height: 18px;
        margin: 0 0 0 -1px;
        font-weight: 600;
        font-size: {fs_sub}px;
    }}
    QTabBar#segment[tight="true"]::tab {{ padding: 5px 6px; }}
    QTabBar#segment::tab:first, QTabBar#segment::tab:only-one {{
        margin-left: 0;
        border-top-left-radius: 7px;
        border-bottom-left-radius: 7px;
    }}
    QTabBar#segment::tab:last, QTabBar#segment::tab:only-one {{
        border-top-right-radius: 7px;
        border-bottom-right-radius: 7px;
    }}
    QTabBar#segment::tab:hover {{ background: {surface2}; color: {fg}; }}
    QTabBar#segment::tab:selected {{
        background: {accent_bg};
        color: {fg};
        border: 1px solid {accent_border};
    }}
    QTabBar::close-button {{
        image: url({close_ic});
        width: 12px;
        height: 12px;
        margin: 2px;
        border-radius: 3px;
    }}
    QTabBar::close-button:hover {{ background: {surface2}; }}

    /* === 통합 설정 좌측 네비게이션 === */
    QListWidget#settingsNav {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 10px;
        padding: 6px;
        outline: 0;
    }}
    QListWidget#settingsNav::item {{
        padding: 9px 10px;
        margin: 2px 0;
        border-radius: 7px;
        color: {muted};
        font-weight: 600;
    }}
    QListWidget#settingsNav::item:hover {{
        background: {surface2};
        color: {fg};
    }}
    QListWidget#settingsNav::item:selected {{
        background: {accent_bg};
        color: {fg};
        border: 1px solid {accent_border};
    }}

    /* === 리스트 · 트리 · 헤더 === */
    QListView::item, QTreeView::item, QListWidget::item, QTreeWidget::item {{
        padding: 5px 6px;
        min-height: 20px;
        border-radius: 5px;
    }}
    QListView::item:hover, QTreeView::item:hover {{ background: {surface2}; }}
    QListView::item:selected, QTreeView::item:selected, QListWidget::item:selected, QTreeWidget::item:selected {{
        background: {selected};
        color: {fg};
    }}
    QHeaderView::section {{
        background: {surface2};
        color: {muted};
        border: 0;
        border-bottom: 1px solid {border};
        padding: 6px 8px;
        font-weight: 700;
        font-size: {fs_sub}px;
    }}

    /* === 스크롤바 === */
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {border_strong}; border-radius: 4px; min-height: 28px; margin: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {muted}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {border_strong}; border-radius: 4px; min-width: 28px; margin: 2px; }}
    QScrollBar::handle:horizontal:hover {{ background: {muted}; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: transparent; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* === 슬라이더 === */
    QSlider::groove:horizontal {{
        height: 5px;
        background: {surface2};
        border: 1px solid {border};
        border-radius: 3px;
    }}
    QSlider::sub-page:horizontal {{
        background: {accent};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        width: 14px;
        height: 14px;
        margin: -5px 0;
        background: {slider_handle_bg};
        border: 2px solid {accent};
        border-radius: 7px;
    }}
    QSlider[vlm="true"]::sub-page:horizontal {{ background: {vlm}; }}
    QSlider[vlm="true"]::handle:horizontal {{ border-color: {vlm}; }}

    /* === 프로그레스바 · 메뉴 · 툴팁 · 스플리터 === */
    QProgressBar {{
        background: {well};
        border: 1px solid {border};
        border-radius: 7px;
        min-height:22px;
        padding: 1px;
        font-size: {fs_sub}px;
        font-weight: 600;
        text-align: center;
        color: {fg};
    }}
    QProgressBar::chunk {{
        background: {accent};
        border-radius: 5px;
    }}
    QMenu {{
        background: {surface};
        color: {fg};
        border: 1px solid {border_strong};
        border-radius: 9px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 6px 24px 6px 12px;
        border-radius: 5px;
    }}
    QMenu::item:selected {{ background: {selected}; }}
    QMenu::item:disabled {{ color: {disabled}; }}
    QMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}
    QToolTip {{
        background: {surface2};
        color: {fg};
        border: 1px solid {border_strong};
        border-radius: 6px;
        padding: 6px 9px;
        font-size: {fs_sub}px;
    }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:horizontal {{ width: 6px; }}
    QSplitter::handle:vertical {{ height: 6px; }}
    QSplitter::handle:hover {{ background: {accent_bg}; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
    QGraphicsView {{ border: 1px solid {border}; border-radius: 8px; }}
    QDialogButtonBox QPushButton {{ min-width: 76px; }}
    '''
