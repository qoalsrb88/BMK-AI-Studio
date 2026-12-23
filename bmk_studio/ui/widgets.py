"""재사용 UI 프리미티브 위젯 (CardFrame · CollapsibleCard · StatusPill · SegmentedBar · SliderField · ResizeGrip · ToastOverlay)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QTimer, QPoint, QSize
from PySide6.QtGui import QPainter, QColor, QPen, QCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
    QButtonGroup,
)


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class CardFrame(QFrame):
    """라운드 서피스 카드 컨테이너 (`default` | `accent` | `vlm` | `warn` | `danger` | `subtle`)."""

    def __init__(self, variant: str = 'default', margins: tuple[int, int, int, int] = (10, 10, 10, 10), spacing: int = 8, parent=None):
        super().__init__(parent)
        self.setProperty('card', variant)
        self.setProperty('keepGrid', True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*margins)
        self._layout.setSpacing(spacing)

    @property
    def body_layout(self) -> QVBoxLayout:
        return self._layout

    def set_variant(self, variant: str) -> None:
        self.setProperty('card', variant)
        _repolish(self)

    def add(self, *widgets) -> 'CardFrame':
        for w in widgets:
            if w is not None:
                self._layout.addWidget(w)
        return self


class CollapsibleCard(QFrame):
    """접이식 카드 섹션 — 우측 요약 텍스트 지원 및 기존 Section API(`key`, `default`, `toggled`, `set_expanded`, `add`) 호환."""

    toggled = Signal(str, bool)

    def __init__(self, key: str, title: str, expanded: bool = True, summary: str = '', variant: str = 'default', parent=None):
        super().__init__(parent)
        self.key = key
        self.default = expanded
        self.setProperty('card', variant)
        self.setProperty('keepGrid', True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 7, 10, 7)
        outer.setSpacing(0)

        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)

        self.header = QPushButton(title)
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setProperty('role', 'section')
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setAccessibleName(title + ' 섹션 접기 / 펼치기')
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.summary_label = QLabel(summary)
        self.summary_label.setProperty('role', 'summary')
        self.summary_label.setVisible(bool(summary))

        head_row.addWidget(self.header, 1, Qt.AlignmentFlag.AlignVCenter)
        head_row.addWidget(self.summary_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(head_row)

        self.body = QWidget()
        self.body.setProperty('keepGrid', True)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 8, 0, 0)
        self.body_layout.setSpacing(8)
        outer.addWidget(self.body)

        self.header.toggled.connect(self._apply)
        self._apply(expanded)

    def _apply(self, expanded: bool) -> None:
        from ..appearance import decorate
        self.body.setVisible(expanded)
        decorate(self.header, 'chevron-down' if expanded else 'chevron-right')
        self.toggled.emit(self.key, expanded)

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(bool(expanded))

    def set_summary(self, text: str) -> None:
        self.summary_label.setText(text or '')
        self.summary_label.setVisible(bool(text))

    def add(self, *widgets) -> 'CollapsibleCard':
        for widget in widgets:
            if widget is not None:
                self.body_layout.addWidget(widget)
        return self


class StatusPill(QPushButton):
    """둥근 알약형 상태 배지 (`idle` | `ok` | `vlm` | `info` | `warn`). 클릭 시 설정 점프 등으로 활용 가능."""

    def __init__(self, text: str = '', tone: str = 'idle', clickable: bool = False, parent=None):
        super().__init__(text, parent)
        self._clickable = clickable
        self.setProperty('statusPill', tone)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if clickable else Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not clickable)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_state(self, text: str, tone: str = 'idle', tooltip: str | None = None) -> None:
        self.setText(text)
        if self.property('statusPill') != tone:
            self.setProperty('statusPill', tone)
            _repolish(self)
        if tooltip is not None:
            self.setToolTip(tooltip)


class SegmentedBar(QFrame):
    """원클릭 세그먼트 필 버튼 그룹 (프리셋 4분할 · 문법 · 언어 토글 등)."""

    currentDataChanged = Signal(object)

    def __init__(self, items: list[tuple[object, str, str]], *, compact: bool = False, parent=None):
        super().__init__(parent)
        self.setProperty('segGroup', True)
        self.setProperty('keepGrid', True)
        self._buttons: list[QPushButton] = []
        self._data_list: list[object] = []
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)

        for idx, item in enumerate(items):
            data, label = item[0], item[1]
            tip = item[2] if len(item) > 2 else ''
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty('seg', 'compact' if compact else 'true')
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumWidth(0)
            if tip:
                btn.setToolTip(tip)
            if not compact:
                btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self._group.addButton(btn, idx)
            weight = 0 if compact else max(3, len(label.replace(' ', '').replace('·', '')))
            layout.addWidget(btn, weight)
            self._buttons.append(btn)
            self._data_list.append(data)

        if self._buttons:
            self._buttons[0].setChecked(True)
        self._group.idClicked.connect(self._on_clicked)

    def _on_clicked(self, idx: int) -> None:
        if 0 <= idx < len(self._data_list):
            self.currentDataChanged.emit(self._data_list[idx])

    def current_data(self):
        idx = self._group.checkedId()
        if 0 <= idx < len(self._data_list):
            return self._data_list[idx]
        return None

    def set_current_data(self, data, *, emit: bool = False) -> bool:
        for idx, value in enumerate(self._data_list):
            if value == data:
                self._buttons[idx].setChecked(True)
                if emit:
                    self.currentDataChanged.emit(value)
                return True
        return False

    def set_label(self, data, label: str) -> bool:
        for idx, value in enumerate(self._data_list):
            if value == data:
                self._buttons[idx].setText(label)
                return True
        return False


class SliderField(QWidget):
    """라벨 + 모던 슬라이더 + 선택적 -/+ 스텝 + 고정폭 수치 + 리셋 버튼 조합 컨트롤."""

    valueChanged = Signal(float)

    def __init__(
        self,
        label: str,
        minimum: float,
        maximum: float,
        step: float,
        value: float,
        *,
        decimals: int = 2,
        default_value: float | None = None,
        accent: str = 'accent',
        show_stepper: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setProperty('keepGrid', True)
        self._min = float(minimum)
        self._max = float(maximum)
        self._step = max(1e-6, float(step))
        self._decimals = max(0, int(decimals))
        self._default = default_value
        self._scale = round(1.0 / self._step)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.label = QLabel(label)
        self.label.setProperty('role', 'muted')
        self.label.setMinimumWidth(84)
        layout.addWidget(self.label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.minus_btn: QPushButton | None = None
        self.plus_btn: QPushButton | None = None
        if show_stepper:
            self.minus_btn = QPushButton('−')
            self.minus_btn.setFixedSize(22, 22)
            self.minus_btn.setStyleSheet('padding: 0; font-weight: 700;')
            self.minus_btn.clicked.connect(lambda: self.nudge(-1))
            layout.addWidget(self.minus_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        if accent == 'vlm':
            self.slider.setProperty('vlm', True)
        self.slider.setRange(round(self._min * self._scale), round(self._max * self._scale))
        self.slider.setSingleStep(1)
        self.slider.setPageStep(max(1, round(self._scale * self._step * 5)))
        layout.addWidget(self.slider, 1, Qt.AlignmentFlag.AlignVCenter)

        if show_stepper:
            self.plus_btn = QPushButton('+')
            self.plus_btn.setFixedSize(22, 22)
            self.plus_btn.setStyleSheet('padding: 0; font-weight: 700;')
            self.plus_btn.clicked.connect(lambda: self.nudge(1))
            layout.addWidget(self.plus_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.value_label = QLabel('')
        self.value_label.setProperty('role', 'summary')
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setMinimumWidth(36)
        layout.addWidget(self.value_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.reset_btn: QPushButton | None = None
        if default_value is not None:
            self.reset_btn = QPushButton('기본')
            self.reset_btn.setFixedHeight(24)
            self.reset_btn.setStyleSheet('padding: 0 7px; font-size: 12px;')
            self.reset_btn.clicked.connect(lambda: self.set_value(self._default, emit=True))
            layout.addWidget(self.reset_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.slider.valueChanged.connect(self._on_slider_changed)
        self.set_value(value, emit=False)

    def value(self) -> float:
        return round(self.slider.value() / self._scale, self._decimals)

    def set_value(self, val: float, *, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, float(val)))
        tick = round(clamped * self._scale)
        self.slider.blockSignals(True)
        self.slider.setValue(tick)
        self.slider.blockSignals(False)
        self._sync_text()
        if emit:
            self.valueChanged.emit(self.value())

    def nudge(self, delta_steps: int) -> None:
        self.set_value(self.value() + delta_steps * self._step, emit=True)

    def _sync_text(self) -> None:
        cur = self.value()
        self.value_label.setText(f'{cur:.{self._decimals}f}')
        if self.reset_btn is not None and self._default is not None:
            self.reset_btn.setEnabled(abs(cur - float(self._default)) > 1e-6)

    def _on_slider_changed(self, _tick: int) -> None:
        self._sync_text()
        self.valueChanged.emit(self.value())


class ResizeGrip(QWidget):
    """복사 프롬프트 프리뷰 하단 드래그 높이 조절 핸들 (`booru-tag-extractor` 그립 패턴)."""

    heightChanged = Signal(int)

    def __init__(self, target: QWidget, *, min_h: int = 72, max_h: int = 420, parent=None):
        super().__init__(parent)
        self._target = target
        self._min_h = min_h
        self._max_h = max_h
        self._drag_y: int | None = None
        self._start_h: int = 0
        self._hover = False
        self.setFixedHeight(14)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip('위아래로 드래그해 프롬프트 칸 높이를 조절합니다')
        self.setMouseTracking(True)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_y = int(event.globalPosition().y())
            self._start_h = max(self._min_h, self._target.height())
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_y is not None:
            dy = int(event.globalPosition().y()) - self._drag_y
            new_h = max(self._min_h, min(self._max_h, self._start_h + dy))
            self._target.setFixedHeight(new_h)
            self.heightChanged.emit(new_h)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_y is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_y = None
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        from ..appearance import tokens
        t = tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self._hover or self._drag_y is not None
        bar_w = 54 if active else 36
        bar_h = 4
        color = QColor(t['accent']) if active else QColor(t.get('border_strong', t['border']))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        x = (self.width() - bar_w) // 2
        y = (self.height() - bar_h) // 2
        painter.drawRoundedRect(x, y, bar_w, bar_h, 2, 2)
        painter.end()


class ToastOverlay(QFrame):
    """우하단 플로팅 슬림 토스트 알림 (자동 사라짐 + 선택적 1클릭 액션 버튼)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName('toastCard')
        self.setProperty('keepGrid', True)
        self.setWindowFlags(Qt.WindowType.SubWindow)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 8)
        layout.setSpacing(8)

        self._label = QLabel('')
        self._label.setWordWrap(False)
        self._action_btn = QPushButton('')
        self._action_btn.setProperty('primary', True)
        self._action_btn.setFixedHeight(26)
        self._action_btn.hide()
        self._close_btn = QPushButton('×')
        self._close_btn.setProperty('ghost', True)
        self._close_btn.setFixedSize(24, 24)
        self._close_btn.clicked.connect(self.hide)

        layout.addWidget(self._label, 1)
        layout.addWidget(self._action_btn)
        layout.addWidget(self._close_btn)

        self._action_cb = None
        self._action_btn.clicked.connect(self._trigger_action)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def _trigger_action(self) -> None:
        cb = self._action_cb
        self.hide()
        if callable(cb):
            cb()

    def show_toast(self, message: str, *, action_text: str = '', action_callback=None, duration_ms: int = 4500) -> None:
        self._label.setText(message)
        self._action_cb = action_callback
        if action_text and callable(action_callback):
            self._action_btn.setText(action_text)
            self._action_btn.show()
        else:
            self._action_btn.hide()
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(max(1200, int(duration_ms)))

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        hint = self.sizeHint()
        max_w = max(240, parent.width() - 48)
        w = min(hint.width(), max_w)
        h = hint.height()
        margin_x = 18
        margin_y = 36
        self.setGeometry(max(12, parent.width() - w - margin_x), max(12, parent.height() - h - margin_y), w, h)


class FloatingBatchBar(QFrame):
    """갤러리 2장 이상 다중 선택 시 하단 중앙에 뜨는 플로팅 일괄 액션 바 (좁은 폭 자동 줄바꿈)."""

    def __init__(self, owner, parent: QWidget):
        super().__init__(parent)
        self.owner = owner
        self.setObjectName('floatingBatchBar')
        self.setWindowFlags(Qt.WindowType.SubWindow)

        self.count_label = QLabel('0장 선택', self)
        self.count_label.setProperty('role', 'countPill')
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.tag_btn = QPushButton('일괄 태깅', self)
        self.tag_btn.setProperty('primary', True)
        self.tag_btn.setToolTip('선택한 이미지를 로컬 WD 모델로 일괄 태깅')
        self.tag_btn.clicked.connect(owner.run_selected_tags)

        self.vlm_btn = QPushButton('V5 보강', self)
        self.vlm_btn.setProperty('vlm', True)
        self.vlm_btn.setToolTip('선택한 이미지를 VLM으로 일괄 보강')
        self.vlm_btn.clicked.connect(owner.run_selected_vlm)

        self.collection_btn = QPushButton('컬렉션', self)
        self.collection_btn.setToolTip('선택한 이미지를 컬렉션에 추가')
        self.collection_btn.clicked.connect(self._open_collection_menu)

        self.fav_btn = QPushButton('즐겨찾기', self)
        self.fav_btn.setToolTip('선택한 이미지 즐겨찾기 토글 (F)')
        self.fav_btn.clicked.connect(owner.toggle_selection_favorite)

        self.compare_btn = QPushButton('A/B 비교', self)
        self.compare_btn.setToolTip('선택한 2개 이미지를 즉시 나란히 비교')
        self.compare_btn.clicked.connect(owner.compare_selection)

        self.remove_btn = QPushButton('제거', self)
        self.remove_btn.setProperty('danger', True)
        self.remove_btn.setToolTip('목록에서만 제거 · 원본 파일은 유지됩니다 (Del)')
        self.remove_btn.clicked.connect(owner.remove_library_selection)

        self.clear_btn = QPushButton('×', self)
        self.clear_btn.setProperty('ghost', True)
        self.clear_btn.setFixedSize(26, 26)
        self.clear_btn.setToolTip('선택 해제')
        self.clear_btn.setAccessibleName('다중 선택 해제')
        self.clear_btn.clicked.connect(self._clear_selection)

        self._items = [
            self.count_label,
            self.tag_btn,
            self.vlm_btn,
            self.collection_btn,
            self.fav_btn,
            self.compare_btn,
            self.remove_btn,
            self.clear_btn,
        ]
        self.hide()

    def _clear_selection(self) -> None:
        if hasattr(self.owner, 'library'):
            self.owner.library.clearSelection()

    def _open_collection_menu(self) -> None:
        menu = QMenu(self)
        names = [name for name, in self.owner.store.db.execute('SELECT name FROM collections ORDER BY name')]
        if names:
            for name in names:
                menu.addAction(name, lambda _checked=False, target=name: self.owner.assign_collection(target, True))
        else:
            empty = menu.addAction('컬렉션이 없습니다')
            empty.setEnabled(False)
        menu.addSeparator()
        menu.addAction('새 컬렉션 만들기…', self.owner.new_collection)
        pos = self.collection_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4))
        menu.exec(pos)

    def sync_selection(self, count: int, *, visible_mode: bool = True) -> None:
        show = bool(visible_mode and count >= 2)
        if not show:
            if self.isVisible():
                self.hide()
            return
        self.count_label.setText(f'{count}장 선택')
        self.compare_btn.setVisible(count == 2)
        self.reposition()
        if not self.isVisible():
            self.show()
        self.raise_()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        pad_x, pad_y, gap_x, gap_y = 10, 7, 6, 5
        max_outer_w = max(220, parent.width() - 24)
        max_inner_w = max(180, max_outer_w - pad_x * 2)

        visible_items = [w for w in self._items if not w.isHidden()]
        if not visible_items:
            return

        rows: list[list[tuple[QWidget, int, int]]] = []
        cur_row: list[tuple[QWidget, int, int]] = []
        cur_w = 0
        for w in visible_items:
            hint = w.sizeHint()
            iw = min(hint.width(), max_inner_w)
            ih = max(26, hint.height())
            needed = iw if not cur_row else (cur_w + gap_x + iw)
            if cur_row and needed > max_inner_w:
                rows.append(cur_row)
                cur_row = [(w, iw, ih)]
                cur_w = iw
            else:
                cur_row.append((w, iw, ih))
                cur_w = needed
        if cur_row:
            rows.append(cur_row)

        row_widths = [sum(iw for _, iw, _ in r) + gap_x * (len(r) - 1) for r in rows]
        row_heights = [max(ih for _, _, ih in r) for r in rows]
        inner_w = max(row_widths) if row_widths else 0
        inner_h = sum(row_heights) + gap_y * max(0, len(rows) - 1)

        outer_w = min(max_outer_w, inner_w + pad_x * 2)
        outer_h = inner_h + pad_y * 2

        y = pad_y
        for r, rw, rh in zip(rows, row_widths, row_heights):
            x = pad_x + max(0, (outer_w - pad_x * 2 - rw) // 2)
            for widget, iw, ih in r:
                wy = y + (rh - ih) // 2
                widget.setGeometry(x, wy, iw, ih)
                x += iw + gap_x
            y += rh + gap_y

        px = max(12, (parent.width() - outer_w) // 2)
        sb = parent.horizontalScrollBar() if hasattr(parent, 'horizontalScrollBar') else None
        sb_h = sb.height() if (sb is not None and sb.isVisible()) else 0
        py = max(12, parent.height() - outer_h - 14 - sb_h)
        self.setGeometry(px, py, outer_w, outer_h)
