"""Design tokens and Qt styling for light, dark (Midnight Slate) and graphite themes; no external assets required."""
import tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QByteArray, QSize
from PySide6.QtGui import QColor, QPalette, QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QPushButton, QLabel, QSizePolicy, QLayout, QGridLayout, QFormLayout

from .ui.icons import PATHS
from .ui.qss import build_stylesheet
from .ui.tokens import (
    THEMES,
    THEME_LABELS,
    SPACE,
    CONTROL,
    CANVAS,
    CANVAS_DARK,
    CANVAS_TEXT,
    FONT_SIZE_DEFAULT,
    FONT_SIZE_CHOICES,
    normalize_font_size,
    make_app_font,
)

_mode = 'light'
_font_size = FONT_SIZE_DEFAULT


def font_size() -> int:
    return _font_size


def tokens(mode=None):
    return THEMES.get(mode or _mode, THEMES['light'])


def _svg(body, color, stroke=1.7, size=24, fill='none'):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">'
            f'<g fill="{fill}" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{body}</g></svg>')


def icon(name, color=None):
    color = color or QApplication.palette().color(QPalette.ColorRole.WindowText).name()
    pix = QPixmap(48, 48); pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix); QSvgRenderer(QByteArray(_svg(PATHS[name], color).encode())).render(painter); painter.end(); pix.setDevicePixelRatio(2)
    return QIcon(pix)


_pixmaps = {}


def pixmap(name, size, color=None, fill=None, stroke=1.4, dpr=None):
    """Glyph rendered crisply at `size` logical px with HiDPI DPR scaling; cached per name/size/colour/DPR."""
    t = tokens(); color = color or t['muted']; fill = fill or 'none'
    logical = max(1, int(size))
    if dpr is None:
        app = QApplication.instance()
        dpr = app.devicePixelRatio() if app is not None else 1.0
    scale = round(max(1.0, float(dpr)), 2)
    key = (name, logical, color, fill, round(float(stroke), 2), scale)
    if key not in _pixmaps:
        physical = max(1, round(logical * scale))
        pix = QPixmap(physical, physical); pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        try:
            QSvgRenderer(QByteArray(_svg(PATHS[name], color, stroke, 24, fill).encode())).render(painter)
        finally:
            painter.end()
        pix.setDevicePixelRatio(physical / logical)
        _pixmaps[key] = pix
    return _pixmaps[key]


def decorate(button, name):
    button.setProperty('iconName', name)
    t = tokens()
    if button.property('primary'):
        color = t['on_accent']
    elif button.property('vlm'):
        color = t.get('vlm_fg', t['fg'])
    elif button.property('role') == 'section':
        color = t['muted']
    else:
        color = None
    button.setIcon(icon(name, color))
    button.setIconSize(QSize(16, 16) if button.property('role') != 'section' else QSize(14, 14))


def ghost(button, labelled=False):
    """Icon-only or low-emphasis button: no fill or border until hovered. `labelled` gives a text button room around its label."""
    button.setProperty('ghost', True)
    if labelled: button.setProperty('labelled', True)
    return button


def _preserves_grid(layout):
    if layout.property('keepGrid'):
        return True
    # PySide6에서 QLayout.parentWidget()은 내부 C++ 스크롤 컨테이너의 소유권을 건드릴 수 있으므로 parent() 체인을 사용합니다.
    parent = layout.parent()
    while parent is not None and isinstance(parent, QLayout):
        if parent.property('keepGrid'):
            return True
        parent = parent.parent()
    return bool(parent is not None and parent.property('keepGrid'))


def on_grid(root):
    """Move the layouts under `root` onto the spacing scale.

    Qt's own defaults (6 px gaps, 9 to 11 px margins) are off the 4 px grid, and most layouts are built without
    setting either. Any gap or margin that is not a multiple of 4 becomes SPACE[1]; values already on the grid stay.
    Layouts whose layout or owning widget sets `keepGrid=True` preserve their explicit spacing and margins.
    Call it once a window or dialog is fully built.
    """
    step = SPACE[1]
    for layout in root.findChildren(QLayout):
        if _preserves_grid(layout):
            continue
        if isinstance(layout, (QGridLayout, QFormLayout)):
            if layout.horizontalSpacing() % 4: layout.setHorizontalSpacing(step)
            if layout.verticalSpacing() % 4: layout.setVerticalSpacing(step)
        elif layout.spacing() % 4: layout.setSpacing(step)
        margins = layout.contentsMargins(); values = [margins.left(), margins.top(), margins.right(), margins.bottom()]
        if any(value % 4 for value in values): layout.setContentsMargins(*[step if value % 4 else value for value in values])


def caption(text, role='muted'):
    """Label with a typographic role: 'section' (group header), 'title', 'field' (editor label) or 'muted' (hint)."""
    widget = QLabel(text); widget.setProperty('role', role); return widget


class ElidedLabel(QLabel):
    """Label that never wraps: each line is shortened to the width it gets and the full text stays in the tooltip."""
    def __init__(self, text='', role=None, mode=Qt.TextElideMode.ElideMiddle, keep=0, lines=1):
        super().__init__(); self.full = ''; self.mode = mode; self.keep = keep; self.lines = lines
        if role: self.setProperty('role', role)
        self.setSizePolicy(QSizePolicy.Policy.Preferred if keep else QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        self.full = text or ''; self.setToolTip(self.full); self.updateGeometry(); self._fit()

    def _fit(self):
        metrics = self.fontMetrics()
        super().setText('\n'.join(metrics.elidedText(line, self.mode, self.width()) for line in self.full.split('\n')))

    def _size(self, width):
        metrics = self.fontMetrics(); rows = self.full.split('\n')
        return QSize(width(max(metrics.horizontalAdvance(row) for row in rows) + 2), metrics.lineSpacing() * max(self.lines, len(rows)) + 2)

    def sizeHint(self): return self._size(lambda full: full)
    def minimumSizeHint(self): return self._size(lambda full: min(full, self.keep))
    def resizeEvent(self, event): super().resizeEvent(event); self._fit()


def asset(name, color, size=24):
    """Stylesheet url() needs a file, so each icon/colour pair is written once to the temp folder."""
    folder = Path(tempfile.gettempdir()) / 'bmk-studio-ui'; folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{color.lstrip('#')}-{size}.svg"
    if not path.exists(): path.write_text(_svg(PATHS[name], color, 2.4, size), encoding='utf-8')
    return path.as_posix()


def stylesheet(t, base_px=None):
    px = normalize_font_size(_font_size if base_px is None else base_px)
    return build_stylesheet(t, asset, font_size=px)


def apply_theme(app, mode='light', font_size=None):
    global _mode, _font_size
    target = mode if mode in THEMES else 'light'
    target_px = normalize_font_size(_font_size if font_size is None else font_size)
    if app is None:
        changed = (_mode != target) or (_font_size != target_px)
        _mode = target
        _font_size = target_px
        return changed
    # 이미 같은 테마와 글꼴 크기의 팔레트·스타일시트가 적용된 경우 전체 위젯 스타일 재계산을 건너뜁니다.
    if (
        _mode == target
        and _font_size == target_px
        and app.property('_bmk_theme_mode') == target
        and app.property('_bmk_font_size') == target_px
        and bool(app.styleSheet())
    ):
        return False
    _mode = target
    _font_size = target_px
    t = tokens()
    app.setFont(make_app_font(target_px))
    palette = QPalette()
    roles = {
        'Window': t['bg'],
        'WindowText': t['fg'],
        'Base': t['well'],
        'AlternateBase': t['surface2'],
        'Text': t['fg'],
        'Button': t['surface2'],
        'ButtonText': t['fg'],
        'Highlight': t['accent'],
        'HighlightedText': t['on_accent'],
        'ToolTipBase': t['surface2'],
        'ToolTipText': t['fg'],
        'PlaceholderText': t['muted'],
        'Link': t['accent'],
    }
    for role, value in roles.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t['disabled']))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(t, target_px))
    app.setProperty('_bmk_theme_mode', target)
    app.setProperty('_bmk_font_size', target_px)
    for widget in app.allWidgets():
        if isinstance(widget, QPushButton) and widget.property('iconName'):
            decorate(widget, widget.property('iconName'))
    return True
