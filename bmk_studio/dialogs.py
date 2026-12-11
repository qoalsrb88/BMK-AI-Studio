"""Focused editors, independent of the main application window."""
import json
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from PIL.ImageQt import ImageQt
from PySide6.QtCore import Qt,QThread,Signal,QRectF
from PySide6.QtGui import QPixmap,QImage,QColor,QPen,QBrush,QKeySequence,QShortcut
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QSlider,
    QGraphicsView,QGraphicsScene,QGraphicsEllipseItem,QSpinBox,QComboBox,QCheckBox,QDialogButtonBox,QPlainTextEdit,
    QListWidget,QListWidgetItem,QSplitter,QWidget)
from .core import resize_image,tone_delta,apply_tone_delta
from .appearance import CANVAS
from .ui_helpers import fit_to_screen

def line(*widgets):
    widget=QWidget();layout=QHBoxLayout(widget);layout.setContentsMargins(0,0,0,0)
    for w in widgets:layout.addWidget(w)
    return widget

class ImageCanvas(QGraphicsView):
    def __init__(self):
        super().__init__();self.setScene(QGraphicsScene(self));self.setBackgroundBrush(QColor(CANVAS))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag);self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self._pixmap_item=None;self._image_size=None
    def display(self,image,fit=False):
        pix=QPixmap.fromImage(ImageQt(image.convert('RGBA')))
        if self._pixmap_item is not None and self._image_size==image.size:
            self._pixmap_item.setPixmap(pix)
        else:
            self.scene().clear();self._pixmap_item=self.scene().addPixmap(pix);self._image_size=image.size
            self.scene().setSceneRect(QRectF(0,0,*image.size))
        if fit:self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
    def wheelEvent(self,event):
        factor=1.2 if event.angleDelta().y()>0 else 1/1.2
        if 0.05<=self.transform().m11()*factor<=64:self.scale(factor,factor)

class CompareDialog(QDialog):
    def __init__(self,before,after,parent=None):
        super().__init__(parent);self.setWindowTitle('전후 비교 · 왼쪽 원본 / 오른쪽 작업본');fit_to_screen(self,1100,850)
        self.before=before.copy();self.before.thumbnail((1200,900))
        self.after=resize_image(after,*self.before.size,'contain',background='#17212b')
        layout=QVBoxLayout(self)
        text='같은 위치를 슬라이더로 비교합니다. 휠 확대 / 드래그 이동.'
        if before.size!=after.size:text+=' 크기가 다른 작업본은 비율을 유지해 화면에 맞춥니다.'
        layout.addWidget(QLabel(text));self.canvas=ImageCanvas();layout.addWidget(self.canvas,1)
        self.slider=QSlider(Qt.Orientation.Horizontal);self.slider.setRange(0,100);self.slider.setValue(50);self.slider.valueChanged.connect(self.render)
        layout.addWidget(line(QLabel('원본'),self.slider,QLabel('작업본')))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('닫기')
        self.render();self.canvas.fitInView(self.canvas.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
    def render(self,*args):
        output=self.before.copy().convert('RGBA');x=round(output.width*self.slider.value()/100)
        output.paste(self.after.crop((x,0,output.width,output.height)),(x,0))
        self.canvas.display(output)
    def showEvent(self,event):
        super().showEvent(event);self.canvas.fitInView(self.canvas.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)

class ResizeDialog(QDialog):
    def __init__(self,image,parent=None):
        super().__init__(parent);self.setWindowTitle('출력 규격 · 비율과 크기');fit_to_screen(self,820,780);self.image=image
        self._aspect_ratio=image.width/max(1,image.height);self._syncing=False
        layout=QVBoxLayout(self);self.presets=QComboBox();self.presets.addItems(['직접 입력','1024 × 1024','832 × 1216','1216 × 832','1920 × 1080','1080 × 1920'])
        self.width=QSpinBox();self.height=QSpinBox()
        for w,value in ((self.width,image.width),(self.height,image.height)):w.setRange(1,32768);w.setValue(value)
        self.lock_ratio=QCheckBox('비율 유지');self.lock_ratio.setChecked(True)
        self.mode=QComboBox();self.mode.addItem('전체 유지 + 여백','contain');self.mode.addItem('가운데 크롭으로 채우기','cover');self.mode.addItem('지정 크기로 늘리기','stretch')
        self.background=QComboBox();self.background.addItems(['white','black','transparent'])
        layout.addWidget(self.presets);layout.addWidget(line(QLabel('너비'),self.width,QLabel('높이'),self.height,self.lock_ratio));layout.addWidget(line(self.mode,self.background))
        self.canvas=ImageCanvas();layout.addWidget(self.canvas,1);self.message=QLabel('');layout.addWidget(self.message)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject);layout.addWidget(self.buttons)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('적용');self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        self.presets.currentIndexChanged.connect(self.preset)
        self.width.valueChanged.connect(self.width_changed);self.height.valueChanged.connect(self.height_changed)
        self.lock_ratio.toggled.connect(self.lock_toggled)
        self.mode.currentIndexChanged.connect(self.preview);self.background.currentIndexChanged.connect(self.preview)
        self.preview()
    def preset(self,index):
        if index:
            w,h=map(int,self.presets.currentText().split(' × '))
            self._syncing=True
            try:
                self.width.setValue(w);self.height.setValue(h)
                if abs((w/max(1,h))-self._aspect_ratio)>1e-3:self.lock_ratio.setChecked(False)
            finally:self._syncing=False
            self.preview()
    def width_changed(self,value):
        if self._syncing:return
        self._syncing=True
        try:
            if self.presets.currentIndex()!=0:self.presets.blockSignals(True);self.presets.setCurrentIndex(0);self.presets.blockSignals(False)
            if self.lock_ratio.isChecked():self.height.setValue(max(1,min(32768,round(value/self._aspect_ratio))))
        finally:self._syncing=False
        self.preview()
    def height_changed(self,value):
        if self._syncing:return
        self._syncing=True
        try:
            if self.presets.currentIndex()!=0:self.presets.blockSignals(True);self.presets.setCurrentIndex(0);self.presets.blockSignals(False)
            if self.lock_ratio.isChecked():self.width.setValue(max(1,min(32768,round(value*self._aspect_ratio))))
        finally:self._syncing=False
        self.preview()
    def lock_toggled(self,checked):
        if checked and not self._syncing:self._aspect_ratio=self.width.value()/max(1,self.height.value())
    def settings(self):return self.width.value(),self.height.value(),self.mode.currentData(),self.background.currentText()
    def preview(self,*args):
        w,h,mode,bg=self.settings();valid=w*h<=64_000_000;self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)
        self.message.setText(f'{self.image.width} × {self.image.height} → {w} × {h} · {w*h/1e6:.2f} MP'+(' · 64 MP 제한 초과' if not valid else ''))
        scale=min(1,720/max(w,h));preview=resize_image(self.image,max(1,round(w*scale)),max(1,round(h*scale)),mode,bg)
        self.canvas.display(preview,True)
    def showEvent(self,event):super().showEvent(event);self.preview()

class MaskCanvas(ImageCanvas):
    """베이스 이미지·마스크 오버레이·실제 크기 브러시 커서를 레이어 분리해 지연 없이 편집합니다."""
    historyChanged=Signal()
    def __init__(self,image,mask=None):
        super().__init__()
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.original_size=image.size;self.image=image.copy();self.image.thumbnail((1024,1024))
        self.mask=mask.convert('L').resize(self.image.size) if mask else Image.new('L',self.image.size,255)
        self.brush=40;self.erase=False;self.last=None;self.undo_stack=[];self.redo_stack=[]
        self._space_pan=False;self._pan_origin=None;self._pan_scroll=None;self._hover_scene=None
        # 레이어 0: 베이스 이미지 (1회 생성 후 불변)
        base_pix=QPixmap.fromImage(ImageQt(self.image.convert('RGBA')))
        self.scene().clear()
        self._base_item=self.scene().addPixmap(base_pix);self._base_item.setZValue(0)
        self._pixmap_item=self._base_item;self._image_size=self.image.size
        self.scene().setSceneRect(QRectF(0,0,*self.image.size))
        # 레이어 1: 마스크 오버레이 (NumPy RGBA 버퍼 재사용으로 전체 이미지 재합성 제거)
        w,h=self.image.size
        self._overlay_rgba=np.zeros((h,w,4),dtype=np.uint8)
        self._overlay_rgba[...,0]=0x4a;self._overlay_rgba[...,1]=0xe6;self._overlay_rgba[...,2]=0xc4
        self._overlay_item=self.scene().addPixmap(QPixmap());self._overlay_item.setZValue(1)
        # 레이어 2: 실제 브러시 크기 원형 커서 (씬 좌표계라 확대/축소와 정확히 비례)
        self._cursor_item=QGraphicsEllipseItem();self._cursor_item.setZValue(2)
        self._cursor_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton);self._cursor_item.hide()
        self._cursor_outer=QGraphicsEllipseItem(self._cursor_item)
        self._cursor_outer.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        outer_pen=QPen(QColor(0,0,0,170),1.0);outer_pen.setCosmetic(True)
        self._cursor_outer.setPen(outer_pen);self._cursor_outer.setBrush(Qt.BrushStyle.NoBrush)
        self.scene().addItem(self._cursor_item)
        self._update_cursor_style()
        self.render(True)
    def brush_radius_scene(self):
        return max(1.0,self.brush*self.image.width/max(1,self.original_size[0])/2.0)
    def set_brush(self,value):
        self.brush=max(1,min(1000,int(value)))
        self._update_cursor_geometry()
    def set_erase(self,on):
        self.erase=bool(on)
        self._update_cursor_style()
    def _update_cursor_style(self):
        color=QColor('#ff5a5f') if self.erase else QColor('#22d3aa')
        fill=QColor(255,90,95,38) if self.erase else QColor(74,230,196,38)
        pen=QPen(color,2.0);pen.setCosmetic(True)
        self._cursor_item.setPen(pen);self._cursor_item.setBrush(QBrush(fill))
    def _update_cursor_geometry(self):
        if self._space_pan or self._pan_origin is not None or self._hover_scene is None:
            self._cursor_item.hide();return
        r=self.brush_radius_scene()
        self._cursor_item.setRect(-r,-r,r*2,r*2)
        self._cursor_outer.setRect(-r,-r,r*2,r*2)
        self._cursor_item.setPos(self._hover_scene)
        self._cursor_item.show()
    def render(self,fit=False):
        arr=np.asarray(self.mask,dtype=np.uint16)
        self._overlay_rgba[...,3]=((arr*77)>>8).astype(np.uint8)
        h,w=self._overlay_rgba.shape[:2]
        qimg=QImage(self._overlay_rgba.data,w,h,w*4,QImage.Format.Format_RGBA8888)
        self._overlay_item.setPixmap(QPixmap.fromImage(qimg))
        if fit:self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
    def paint(self,point):
        p=(point.x(),point.y());radius=self.brush_radius_scene()
        draw=ImageDraw.Draw(self.mask);value=0 if self.erase else 255
        if self.last is not None:draw.line([self.last,p],fill=value,width=max(1,round(radius*2)))
        draw.ellipse((p[0]-radius,p[1]-radius,p[0]+radius,p[1]+radius),fill=value);self.last=p;self.render()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.MiddleButton or (event.button()==Qt.MouseButton.LeftButton and self._space_pan):
            self._pan_origin=event.position().toPoint()
            self._pan_scroll=(self.horizontalScrollBar().value(),self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor);self._cursor_item.hide();event.accept();return
        if event.button()==Qt.MouseButton.LeftButton:
            self.undo_stack.append(self.mask.copy());self.undo_stack=self.undo_stack[-20:];self.redo_stack.clear();self.historyChanged.emit()
            pt=self.mapToScene(event.position().toPoint());self._hover_scene=pt;self._update_cursor_geometry()
            self.paint(pt);event.accept();return
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self._pan_origin is not None:
            delta=event.position().toPoint()-self._pan_origin
            self.horizontalScrollBar().setValue(self._pan_scroll[0]-delta.x())
            self.verticalScrollBar().setValue(self._pan_scroll[1]-delta.y())
            event.accept();return
        pt=self.mapToScene(event.position().toPoint());self._hover_scene=pt;self._update_cursor_geometry()
        if self.last is not None:self.paint(pt);event.accept();return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self._pan_origin is not None and event.button() in (Qt.MouseButton.MiddleButton,Qt.MouseButton.LeftButton):
            self._pan_origin=None;self._pan_scroll=None
            if self._space_pan:self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:self.viewport().unsetCursor();self._update_cursor_geometry()
            event.accept();return
        if event.button()==Qt.MouseButton.LeftButton:self.last=None;event.accept();return
        super().mouseReleaseEvent(event)
    def leaveEvent(self,event):
        self._hover_scene=None;self._cursor_item.hide();super().leaveEvent(event)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pan=True;self.last=None;self.viewport().setCursor(Qt.CursorShape.OpenHandCursor);self._cursor_item.hide();event.accept();return
        super().keyPressEvent(event)
    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pan=False;self._pan_origin=None;self._pan_scroll=None;self.viewport().unsetCursor();self._update_cursor_geometry();event.accept();return
        super().keyReleaseEvent(event)
    def focusOutEvent(self,event):
        self._space_pan=False;self._pan_origin=None;self._pan_scroll=None;self.viewport().unsetCursor();super().focusOutEvent(event)
    def fill(self,value):
        self.undo_stack.append(self.mask.copy());self.undo_stack=self.undo_stack[-20:];self.redo_stack.clear();self.mask=Image.new('L',self.image.size,value);self.render();self.historyChanged.emit()
    def undo(self):
        if self.undo_stack:self.redo_stack.append(self.mask.copy());self.redo_stack=self.redo_stack[-20:];self.mask=self.undo_stack.pop();self.render();self.historyChanged.emit()
    def redo(self):
        if self.redo_stack:self.undo_stack.append(self.mask.copy());self.undo_stack=self.undo_stack[-20:];self.mask=self.redo_stack.pop();self.render();self.historyChanged.emit()
    def result(self):return self.mask.resize(self.original_size,Image.Resampling.BILINEAR)

class MaskDialog(QDialog):
    def __init__(self,image,mask=None,parent=None):
        super().__init__(parent);self.setWindowTitle('스티치 마스크 · 초록색 영역에 수정본 적용');fit_to_screen(self,1000,850)
        layout=QVBoxLayout(self)
        hint=QLabel('선택 영역만 합성합니다 · 휠: 확대 · Space/중클릭 드래그: 이동 · [ / ]: 브러시 크기 · X: 추가/지우기 · Ctrl+Z/Y: 취소/다시 실행')
        hint.setWordWrap(True);layout.addWidget(hint)
        self.canvas=MaskCanvas(image,mask);layout.addWidget(self.canvas,1)
        self.mode_combo=QComboBox();self.mode_combo.addItems(['선택 추가','선택 지우기'])
        self.mode_combo.currentIndexChanged.connect(lambda i:self.canvas.set_erase(bool(i)))
        self.brush_spin=QSpinBox();self.brush_spin.setRange(1,1000);self.brush_spin.setValue(40)
        self.brush_spin.valueChanged.connect(self.canvas.set_brush)
        full=QPushButton('전체 선택');full.clicked.connect(lambda:self.canvas.fill(255))
        clear=QPushButton('전체 지우기');clear.clicked.connect(lambda:self.canvas.fill(0))
        self.undo_button=QPushButton('획 취소');self.undo_button.setToolTip('획 취소 · Ctrl+Z');self.undo_button.clicked.connect(self.canvas.undo)
        self.redo_button=QPushButton('다시 실행');self.redo_button.setToolTip('획 다시 실행 · Ctrl+Shift+Z / Ctrl+Y');self.redo_button.clicked.connect(self.canvas.redo)
        self.canvas.historyChanged.connect(self._sync_history_buttons);self._sync_history_buttons()
        for w in (self.mode_combo,full,clear,self.undo_button,self.redo_button):
            w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._undo_shortcut=QShortcut(QKeySequence('Ctrl+Z'),self);self._undo_shortcut.activated.connect(self.canvas.undo)
        self._redo_shortcut=QShortcut(QKeySequence('Ctrl+Shift+Z'),self);self._redo_shortcut.activated.connect(self.canvas.redo)
        self._redo_shortcut_y=QShortcut(QKeySequence('Ctrl+Y'),self);self._redo_shortcut_y.activated.connect(self.canvas.redo)
        self._shrink_shortcut=QShortcut(QKeySequence('['),self);self._shrink_shortcut.activated.connect(lambda:self.adjust_brush(-1))
        self._grow_shortcut=QShortcut(QKeySequence(']'),self);self._grow_shortcut.activated.connect(lambda:self.adjust_brush(1))
        self._toggle_mode_shortcut=QShortcut(QKeySequence('X'),self);self._toggle_mode_shortcut.activated.connect(self.toggle_erase_mode)
        layout.addWidget(line(self.mode_combo,QLabel('브러시 px'),self.brush_spin,full,clear,self.undo_button,self.redo_button))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('마스크 적용');buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
    def _sync_history_buttons(self):
        self.undo_button.setEnabled(bool(self.canvas.undo_stack))
        self.redo_button.setEnabled(bool(self.canvas.redo_stack))
    def adjust_brush(self,direction):
        val=self.brush_spin.value()
        if direction>0:
            step=5 if val<40 else 10 if val<150 else 25
        else:
            step=5 if val<=40 else 10 if val<=150 else 25
        self.brush_spin.setValue(max(1,min(1000,val+direction*step)))
    def toggle_erase_mode(self):
        self.mode_combo.setCurrentIndex(1-self.mode_combo.currentIndex())
    def showEvent(self,event):
        super().showEvent(event)
        self.canvas.fitInView(self.canvas.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
        self.canvas.setFocus()

class PreviewJob(QThread):
    result=Signal(object);failed=Signal(str)
    def __init__(self,image,reference,levels,luminance):
        super().__init__();self.image=image;self.reference=reference;self.levels=levels;self.luminance=luminance
    def run(self):
        try:
            before=self.image.copy();before.thumbnail((1024,1024))
            scale=self.image.width/before.width
            levels=max(1,self.levels-round(math.log2(scale)))
            delta=tone_delta(before,self.reference,levels,self.luminance)
            self.result.emit((before,delta))
        except Exception as exc:self.failed.emit(str(exc))

class ToneDialog(QDialog):
    def __init__(self,image,reference,strength,levels,luminance,parent=None):
        super().__init__(parent);self.setWindowTitle('톤 복원 미리보기');fit_to_screen(self,1100,850);self.before=None;self.delta=None;self.closing=False
        self._before_rgba=None;self._corrected_strength=None;self._corrected_img=None
        layout=QVBoxLayout(self);self.status=QLabel('축소 미리보기 계산 중… 적용 시 원본 해상도로 다시 계산합니다.');layout.addWidget(self.status)
        self.canvas=ImageCanvas();layout.addWidget(self.canvas,1)
        self.strength=QSlider(Qt.Orientation.Horizontal);self.strength.setRange(0,200);self.strength.setValue(round(strength*100));self.value=QLabel(f'{strength:.2f}')
        self.split=QSlider(Qt.Orientation.Horizontal);self.split.setRange(0,100);self.split.setValue(50)
        layout.addWidget(line(QLabel('복원 강도'),self.strength,self.value));layout.addWidget(line(QLabel('원본'),self.split,QLabel('보정본')))
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(False);self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject);layout.addWidget(self.buttons)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setText('원본 해상도로 적용');self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        self.strength.valueChanged.connect(self.render);self.split.valueChanged.connect(self.render)
        self.job=PreviewJob(image,reference,levels,luminance);self.job.result.connect(self.ready);self.job.failed.connect(self.failed);self.job.start()
    def ready(self,result):
        if self.closing:return
        self.before,self.delta=result;self._before_rgba=self.before.convert('RGBA');self._corrected_strength=None;self._corrected_img=None
        self.render();self.canvas.fitInView(self.canvas.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
        self.status.setText('축소 미리보기 · 왼쪽 원본 / 오른쪽 보정본 · 적용 시 원본 해상도로 계산')
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(True)
    def failed(self,message):self.status.setText('미리보기 실패: '+message)
    def render(self,*args):
        sv=self.strength.value()
        self.value.setText(f'{sv/100:.2f}')
        if self.before is None:return
        if self._corrected_strength!=sv or self._corrected_img is None:
            self._corrected_img=apply_tone_delta(self.before,self.delta,sv/100)
            self._corrected_strength=sv
        corrected=self._corrected_img
        x=round(self.before.width*self.split.value()/100)
        output=(self._before_rgba or self.before.convert('RGBA')).copy()
        if x<corrected.width:
            output.paste(corrected.crop((x,0,corrected.width,corrected.height)),(x,0))
        self.canvas.display(output)
    def done(self,result):
        # Worker owns only a <=1024px preview calculation; retain dialog until it finishes.
        if self.job.isRunning():
            if self.closing:return
            self.closing=True;self.buttons.setEnabled(False)
            self.status.setText('미리보기 계산을 마무리한 뒤 닫습니다.')
            self.job.finished.connect(lambda:super(ToneDialog,self).done(result));return
        super().done(result)

class RevisionDialog(QDialog):
    def __init__(self,revisions,parent=None):
        super().__init__(parent);self.setWindowTitle('노트 버전 이력 · 복원 시 새 버전으로 기록');fit_to_screen(self,1040,720);self.revision_id=None
        self._revisions=list(revisions)
        layout=QVBoxLayout(self);split=QSplitter();layout.addWidget(split,1)
        self.list=QListWidget()
        right=QWidget();rl=QVBoxLayout(right);rl.setContentsMargins(0,0,0,0)
        self.view_mode=QComboBox();self.view_mode.addItem('변경점 비교 (Diff)','diff');self.view_mode.addItem('전체 본문 (JSON)','raw')
        self.compare_base=QComboBox();self.compare_base.addItem('직전 버전과 비교','prev');self.compare_base.addItem('최신 버전과 비교','latest')
        self.diff_summary=QLabel('');self.diff_summary.setWordWrap(True)
        controls=QHBoxLayout();controls.setContentsMargins(0,0,0,0)
        controls.addWidget(self.view_mode);controls.addWidget(self.compare_base);controls.addStretch(1)
        rl.addLayout(controls);rl.addWidget(self.diff_summary)
        self.preview=QPlainTextEdit();self.preview.setReadOnly(True);self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        rl.addWidget(self.preview,1)
        split.addWidget(self.list);split.addWidget(right);split.setSizes([300,740])
        for rev in self._revisions:
            item=QListWidgetItem(f'#{rev[0]} · {rev[1]}\n{rev[3]}');item.setData(Qt.ItemDataRole.UserRole,rev);self.list.addItem(item)
        self.list.currentItemChanged.connect(self.select)
        self.view_mode.currentIndexChanged.connect(lambda *_:self._refresh_preview())
        self.compare_base.currentIndexChanged.connect(lambda *_:self._refresh_preview())
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.RestoreDefaults|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).setText('선택 버전 복원');buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        if self.list.count():self.list.setCurrentRow(0)
    def select(self,item,*args):
        if item:
            rev=item.data(Qt.ItemDataRole.UserRole);self.revision_id=rev[0];self._refresh_preview()
    @staticmethod
    def _parse_doc(raw):
        try:
            parsed=json.loads(raw)
            return parsed if isinstance(parsed,dict) else None
        except ValueError:
            return None
    def _refresh_preview(self):
        row=self.list.currentRow()
        if row<0 or row>=len(self._revisions):return
        rev=self._revisions[row]
        mode=self.view_mode.currentData()
        self.compare_base.setEnabled(mode=='diff')
        if mode=='raw':
            self.diff_summary.setText(f'#{rev[0]} 전체 JSON')
            self.preview.setPlainText(rev[2])
            self.preview.setExtraSelections([])
            return
        from .note_sync import compute_unified_diff,describe_diff_summary,format_note_for_diff
        from .note_sync_ui import apply_unified_diff_highlights
        cur_doc=self._parse_doc(rev[2])
        cur_text=format_note_for_diff(rev[3],rev[4],cur_doc) if cur_doc is not None else rev[2]
        base_mode=self.compare_base.currentData()
        base=None
        if base_mode=='prev' and row+1<len(self._revisions):
            base=self._revisions[row+1]
        elif base_mode=='latest' and row>0:
            base=self._revisions[0]
        if base is None:
            label='최초 버전 (비교할 이전 버전 없음)' if base_mode=='prev' else '현재 최신 버전'
            self.diff_summary.setText(label)
            self.preview.setPlainText(cur_text)
            self.preview.setExtraSelections([])
            return
        base_doc=self._parse_doc(base[2])
        base_text=format_note_for_diff(base[3],base[4],base_doc) if base_doc is not None else base[2]
        if base_mode=='prev':
            summary=describe_diff_summary(base[3],base[4],base_doc,rev[3],rev[4],cur_doc)
            diff_text=compute_unified_diff(base_text,cur_text,f'이전 #{base[0]} ({base[1]})',f'선택 #{rev[0]} ({rev[1]})')
            self.diff_summary.setText(f'#{base[0]} → #{rev[0]} · {summary}')
        else:
            summary=describe_diff_summary(rev[3],rev[4],cur_doc,base[3],base[4],base_doc)
            diff_text=compute_unified_diff(cur_text,base_text,f'선택 #{rev[0]} ({rev[1]})',f'최신 #{base[0]} ({base[1]})')
            self.diff_summary.setText(f'#{rev[0]} ↔ 최신 #{base[0]} · {summary}')
        self.preview.setPlainText(diff_text)
        apply_unified_diff_highlights(self.preview)
