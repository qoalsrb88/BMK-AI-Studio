"""Wrapping rows of widgets and removable filter chips."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QWidget, QPushButton, QLabel, QSizePolicy


class Flow(QWidget):
    """Left-to-right row that wraps onto new lines.

    Children are positioned by hand and the widget fixes its own height for the current width, so it never
    reports heightForWidth: inside a resizable QScrollArea that would make the page as tall as every editor's
    preferred height instead of the viewport.
    """
    def __init__(self, spacing=8):
        super().__init__(); self.gap = spacing; self.widgets = []
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def add(self, widget):
        widget.setParent(self); self.widgets.append(widget); widget.show(); self.arrange(); return widget

    def clear(self):
        # Detach immediately: a deferred delete would leave the old widget painting until the event loop turns.
        for widget in self.widgets: widget.hide(); widget.setParent(None); widget.deleteLater()
        self.widgets = []; self.arrange()

    def sizeHint(self):
        hints = [w.sizeHint() for w in self.widgets if not w.isHidden()]
        if not hints: return QSize(0, 0)
        return QSize(sum(h.width() for h in hints) + self.gap * (len(hints) - 1), max(h.height() for h in hints))

    def minimumSizeHint(self):
        hints = [w.sizeHint() for w in self.widgets if not w.isHidden()]
        if not hints: return QSize(0, 0)
        # 긴 칩 하나가 좁은 사이드바 최소 폭을 강제로 넓히지 않도록 최소 너비는 0으로 둡니다.
        return QSize(0, max(h.height() for h in hints))

    def resizeEvent(self, event):
        super().resizeEvent(event); self.arrange()

    def showEvent(self, event):
        super().showEvent(event); self.arrange()

    def _fit_widget(self, widget, max_width):
        label = widget.property('_chip_label')
        if label is None:
            return widget.sizeHint()
        suffix = widget.property('_chip_suffix') or ''
        full_text = label + suffix
        if widget.text() != full_text:
            widget.setText(full_text)
        hint = widget.sizeHint()
        if max_width <= 20 or hint.width() <= max_width:
            return hint
        metrics = widget.fontMetrics()
        chrome = max(18, hint.width() - metrics.horizontalAdvance(full_text))
        avail_label = max(16, max_width - chrome - metrics.horizontalAdvance(suffix))
        elided = metrics.elidedText(label, Qt.TextElideMode.ElideRight, avail_label)
        widget.setText(elided + suffix)
        adjusted = widget.sizeHint()
        return QSize(min(adjusted.width(), max_width), adjusted.height())

    def arrange(self):
        available = self.width()
        width = max(available, 1); x = y = row = 0
        for widget in self.widgets:
            if widget.isHidden(): continue
            widget.ensurePolished()
            hint = self._fit_widget(widget, available)
            item_w = min(hint.width(), width) if available > 20 else hint.width()
            if x and x + item_w > width: x = 0; y += row + self.gap; row = 0
            widget.setGeometry(x, y, item_w, hint.height()); x += item_w + self.gap; row = max(row, hint.height())
        height = y + row
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height); self.updateGeometry()
            parent = self.parentWidget()
            if parent is not None:
                parent.updateGeometry()
                if parent.layout() is not None:
                    parent.layout().activate()


def flow(*widgets):
    """Widgets in a wrapping row, so narrow panels stack them instead of growing wider."""
    host = Flow()
    for widget in widgets: host.add(widget)
    return host


class ChipRow(Flow):
    """Shows one removable chip per active condition, or `empty_text` when there is none."""
    def __init__(self, empty_text=''):
        super().__init__(); self.empty_text = empty_text; self.chips = []; self.set_chips([])

    def set_chips(self, chips):
        """chips: list of (label, callback) where callback removes that condition; callback may be None."""
        self.clear(); self.chips = list(chips)
        if not self.chips:
            if self.empty_text:
                label = QLabel(self.empty_text); label.setProperty('role', 'muted'); self.add(label)
            return
        for text, callback in self.chips:
            suffix = '  ×' if callback else ''
            chip = QPushButton(text + suffix); chip.setProperty('chip', True); chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setProperty('_chip_label', text); chip.setProperty('_chip_suffix', suffix)
            chip.setToolTip(f'{text} · 클릭하면 이 조건을 해제합니다' if callback else text)
            # A chip callback takes no arguments; clicked(bool) must not replace
            # values captured in a callback's default parameters.
            if callback: chip.clicked.connect(lambda _checked=False, remove=callback: remove())
            else: chip.setEnabled(False)
            self.add(chip)
