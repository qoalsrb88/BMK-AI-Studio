"""Empty-state hints painted inside item views that have nothing to show."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import QListWidget


def paint_hint(view, text):
    """Draw a centred, word-wrapped hint on the viewport; call after the view's own paintEvent."""
    rect = view.viewport().rect().adjusted(24, 16, -24, -16)
    if rect.height() < 40 or not text: return
    painter = QPainter(view.viewport())
    try:
        painter.setPen(view.palette().color(QPalette.ColorRole.PlaceholderText))
        font = painter.font()
        # QSS가 font-size: 13px(pixelSize)로 지정되면 pointSizeF()가 -1을 반환하므로 분기 처리합니다.
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() + 0.5)
        elif font.pixelSize() > 0:
            font.setPixelSize(font.pixelSize() + 1)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
    finally:
        painter.end()


class HintListWidget(QListWidget):
    """QListWidget that shows `hint` while it has no items."""
    def __init__(self, hint='', parent=None):
        super().__init__(parent); self.hint = hint
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.count() == 0: paint_hint(self, self.hint)
