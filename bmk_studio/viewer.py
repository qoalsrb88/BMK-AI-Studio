"""독립 이미지 캔버스 뷰어 위젯(확대·이동·보간·오버스크롤·크롭 오버레이)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QActionGroup, QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QMenu

from .appearance import CANVAS, CANVAS_TEXT, font_size, make_app_font
from .crop_ui import CropInteraction


class Viewer(CropInteraction, QGraphicsView):
    cropChanged = Signal(object)
    interpolationChanged = Signal(str)
    zoomChanged = Signal(float)
    WELCOME = '이미지와 프롬프트를 한곳에서\n\n이미지·폴더를 열거나 이 창으로 드롭하세요.\n\n원본 읽기 → 작업 프롬프트 → 편집 → 내보내기'

    def __init__(self, placeholder=WELCOME):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor(CANVAS))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # 이미지는 드래그로 이동하므로 화면에 맞춘 상태에서도 여백 스크롤바가 노출되지 않게 숨깁니다.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.crop_mode = False
        self.crop_item = None
        self.image_rect = QRectF()
        self.ratio = 0
        self.origin = None
        self.pixmap_item = None
        self.interpolation = 'smooth'
        self.overscroll = 25
        self.init_crop()
        self.placeholder = placeholder
        self.show_placeholder()

    def show_placeholder(self):
        """빈 캔버스 중앙 안내를 표시하고 이전 이미지의 sceneRect 잔여를 초기화합니다."""
        if self.pixmap_item is not None:
            return
        self.scene().clear()
        self.scene().setSceneRect(QRectF())
        self.resetTransform()
        if not self.placeholder:
            return
        item = self.scene().addText(self.placeholder)
        item.setDefaultTextColor(QColor(CANVAS_TEXT))
        item.setFont(make_app_font(font_size() + 2))
        item.setTextWidth(min(460, max(200, self.viewport().width() - 48)))
        option = item.document().defaultTextOption()
        option.setAlignment(Qt.AlignmentFlag.AlignCenter)
        item.document().setDefaultTextOption(option)
        self.scene().setSceneRect(item.sceneBoundingRect())

    def announce_zoom(self):
        self.zoomChanged.emit(self.transform().m11() if self.pixmap_item is not None else 0.0)

    def display(self, image, fit=True):
        self.crop_drag = None
        self.crop_pan = None
        self.set_crop_box(None)
        self.image_rect = QRectF()
        self.scene().clear()
        self.pixmap_item = None
        self.crop_item = None
        self.origin = None
        if image is None:
            self.show_placeholder()
            self.announce_zoom()
            return
        from PIL.ImageQt import ImageQt
        pix = QPixmap.fromImage(ImageQt(image.convert('RGBA')))
        self.pixmap_item = self.scene().addPixmap(pix)
        self.set_interpolation(self.interpolation)
        self.image_rect = QRectF(0, 0, image.width, image.height)
        self.scene().setSceneRect(self.image_rect)
        if fit:
            self.fit()
        else:
            self.update_scroll_margin()
            self.announce_zoom()

    def fit(self):
        if self.image_rect.isEmpty():
            return
        self.scene().setSceneRect(self.image_rect)
        self.fitInView(self.image_rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.update_scroll_margin()
        self.centerOn(self.image_rect.center())
        self.announce_zoom()

    def actual_size(self):
        if self.image_rect.isEmpty():
            return
        self.resetTransform()
        self.update_scroll_margin()
        self.centerOn(self.image_rect.center())
        self.announce_zoom()

    def zoom_by(self, factor):
        if self.pixmap_item is None or self.image_rect.isEmpty():
            return False
        target = self.transform().m11() * factor
        if 0.01 <= target <= 64:
            self.scale(factor, factor)
            self.update_scroll_margin()
            self.announce_zoom()
            return True
        return False

    def zoom_in(self):
        return self.zoom_by(1.2)

    def zoom_out(self):
        return self.zoom_by(1 / 1.2)

    def update_scroll_margin(self):
        if self.image_rect.isEmpty():
            return
        scale = max(self.transform().m11(), 0.00001)
        # 뷰포트 비율만큼 가장자리 이동 여유를 주되 표시 이미지 절반을 넘기지 않습니다.
        x = min(self.viewport().width() / scale * self.overscroll / 100, self.image_rect.width() / 2)
        y = min(self.viewport().height() / scale * self.overscroll / 100, self.image_rect.height() / 2)
        self.scene().setSceneRect(self.image_rect.adjusted(-x, -y, x, y))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'image_rect'):
            self.update_scroll_margin()
        if getattr(self, 'pixmap_item', None) is None and getattr(self, 'placeholder', None):
            self.show_placeholder()

    def set_interpolation(self, mode):
        self.interpolation = mode if mode in ('nearest', 'smooth') else 'smooth'
        smooth = self.interpolation == 'smooth'
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
        if self.pixmap_item:
            self.pixmap_item.setTransformationMode(
                Qt.TransformationMode.SmoothTransformation if smooth else Qt.TransformationMode.FastTransformation
            )
        self.viewport().update()

    def interpolation_menu(self):
        menu = QMenu(self)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for label, mode in [('필터 적용 안 함 · 도트 이미지', 'nearest'), ('부드럽게 · 일반 이미지', 'smooth')]:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.interpolation == mode)
            group.addAction(action)
            action.triggered.connect(lambda checked=False, m=mode: self.choose_interpolation(m))
        menu.addSeparator()
        menu.addAction('화면 맞춤', self.fit)
        menu.addAction('100%', self.actual_size)
        return menu

    def choose_interpolation(self, mode):
        self.set_interpolation(mode)
        self.interpolationChanged.emit(self.interpolation)

    def contextMenuEvent(self, event):
        menu = self.interpolation_menu()
        menu.exec(event.globalPos())
        menu.deleteLater()

    def keyPressEvent(self, event):
        if self.pixmap_item is not None:
            mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            key = event.key()
            if mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier) and key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.zoom_in()
                event.accept()
                return
            if mods == Qt.KeyboardModifier.NoModifier and key == Qt.Key.Key_Minus:
                self.zoom_out()
                event.accept()
                return
            if mods == Qt.KeyboardModifier.NoModifier and key == Qt.Key.Key_0:
                self.fit()
                event.accept()
                return
            if mods == Qt.KeyboardModifier.NoModifier and key == Qt.Key.Key_1:
                self.actual_size()
                event.accept()
                return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        self.zoom_by(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)
