"""이미지 편집·크롭·회전·스티치·톤 복원·색상 정규화·내보내기·세션 보관 UI 믹스인."""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .appearance import font_size, tokens
from .core import (
    crop_image,
    fingerprint,
    json_text,
    load_image,
    normalize_export_format,
    resize_image,
    save_derived,
    stitch_image,
    tone_restore,
    unique_path,
)
from .crop_ui import anchored_box, bounded_box, snap_value
from .library_disk import SearchExtras
from .ui_helpers import button, fit_to_screen


def _app_attr(name, default=None):
    """기존 테스트의 bmk_studio.app 패치를 보존하면서 순환 import 없이 속성을 조회합니다."""
    mod = sys.modules.get('bmk_studio.app')
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default


def _lazy_attr(name):
    """bmk_studio.app._lazy를 우선 호출해 지연 로드·패치 호환성을 유지합니다."""
    mod = sys.modules.get('bmk_studio.app')
    if mod is not None and hasattr(mod, '_lazy'):
        return mod._lazy(name)
    raise LookupError(f'지연 로드 대상을 찾을 수 없습니다: {name}')


class ImageEditMixin:
    def update_view_state_badge(self):
        """원본/작업본 보기 상태 배지와 Undo·Redo·편집 초기화 버튼 활성 상태를 동기화합니다."""
        badge=getattr(self,'view_mode_badge',None)
        if badge is not None:
            if not self.original:
                badge.hide()
            else:
                t=tokens()
                fs=max(12,font_size()-2)
                if getattr(self,'showing_original',False):
                    badge.setText('원본 보는 중 · 작업본으로')
                    badge.setToolTip('현재 원본을 보고 있습니다. 클릭하면 작업본 보기로 돌아갑니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t['accent']}; color:{t['on_accent']}; border:1px solid {t['accent']}; border-radius:11px; padding:2px 10px; font-size:{fs}px; font-weight:700; }}"
                        f"QPushButton:hover {{ background:{t['accent_hover']}; }}"
                    )
                elif self.operations:
                    badge.setText(f'작업본 · 편집 {len(self.operations)}건')
                    badge.setToolTip('현재 작업본을 보고 있습니다. 클릭하면 원본 보기로 전환합니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t.get('accent_bg', t['surface2'])}; color:{t.get('accent_fg', t['fg'])}; border:1px solid {t.get('accent_border', t['border'])}; border-radius:11px; padding:2px 10px; font-size:{fs}px; font-weight:700; }}"
                        f"QPushButton:hover {{ border-color:{t['accent']}; }}"
                    )
                else:
                    badge.setText('작업본 (원본과 동일)')
                    badge.setToolTip('편집 전 상태입니다. 클릭하면 원본 보기로 전환합니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t['surface2']}; color:{t['muted']}; border:1px solid {t['border']}; border-radius:11px; padding:2px 10px; font-size:{fs}px; font-weight:600; }}"
                        f"QPushButton:hover {{ color:{t['fg']}; border-color:{t.get('border_strong', t['border'])}; }}"
                    )
                badge.show()
        if hasattr(self,'undo_button'):
            self.undo_button.setEnabled(bool(self.history))
        if hasattr(self,'redo_button'):
            self.redo_button.setEnabled(bool(getattr(self,'redo_history',None)))
        if hasattr(self,'reset_edits_button'):
            self.reset_edits_button.setEnabled(bool(self.original and (self.operations or self.crop_context is not None)))
    def toggle_original_view(self):
        if not self.original:return
        if getattr(self,'showing_original',False):self.show_current()
        else:self.show_original()
    def show_original(self):
        if self.original:
            self.showing_original=True;self.viewer.display(self.original);self.crop_toggle.setChecked(False)
            self.update_view_state_badge()
    def show_current(self):
        if self.current:
            self.showing_original=False;self.viewer.display(self.current)
            if self.box:self.viewer.set_crop_box(self.box)
            self.update_view_state_badge()
    def compare_images(self):
        if self.require_image():_lazy_attr('CompareDialog')(self.original,self.current,self).exec()
    def resize_current(self):
        if not self.require_image():return
        token=self.current;dialog=_lazy_attr('ResizeDialog')(self.current,self)
        if dialog.exec()!=QDialog.DialogCode.Accepted or self.current is not token:return
        width,height,mode,bg=dialog.settings()
        def done(image):
            if self.current is token and not self.closing_requested:
                self.push();self.current=image;self.operations.append({'resize':[width,height],'mode':mode,'background':bg});self.viewer.display(image);self.set_box((0,0,*image.size));self.update_view_state_badge();self.schedule_workspace_status()
        self.task(lambda:resize_image(token,width,height,mode,bg),done)
    def push(self):
        self.history.append((self.current.copy(),self.rotation,self.box,self.crop_context, list(self.operations)))
        self.history=self.history[-10:]
        if hasattr(self,'redo_history'):self.redo_history.clear()
        self.showing_original=False
    def undo(self):
        if self.history:
            if not hasattr(self,'redo_history'):self.redo_history=[]
            self.redo_history.append((self.current.copy(),self.rotation,self.box,self.crop_context,list(self.operations)))
            self.redo_history=self.redo_history[-10:]
            self.current,self.rotation,self.box,self.crop_context,self.operations=self.history.pop()
            self.showing_original=False;self.viewer.display(self.current)
            if self.box:self.set_box(self.box)
            if not self.image_dirty():self.discard_recovery(self.path)
            self.update_view_state_badge();self.schedule_workspace_status()
    def redo(self):
        if getattr(self,'redo_history',None):
            self.history.append((self.current.copy(),self.rotation,self.box,self.crop_context,list(self.operations)))
            self.history=self.history[-10:]
            self.current,self.rotation,self.box,self.crop_context,self.operations=self.redo_history.pop()
            self.showing_original=False;self.viewer.display(self.current)
            if self.box:self.set_box(self.box)
            if not self.image_dirty():self.discard_recovery(self.path)
            self.update_view_state_badge();self.schedule_workspace_status()
    def reset_edits(self):
        """작업본을 원본 상태로 초기화합니다. 실행 취소(Ctrl+Z)로 되돌릴 수 있습니다."""
        if not self.require_image():return False
        if not self.operations and self.crop_context is None:
            if getattr(self,'showing_original',False):self.show_current()
            self.statusBar().showMessage('초기화할 편집 내용이 없습니다.',3000);return False
        self.push()
        self.current=self.original.copy();self.rotation=0;self.crop_context=None;self.operations=[];self.showing_original=False
        self.crop_toggle.setChecked(False);self.viewer.display(self.current);self.set_box((0,0,*self.current.size))
        self.discard_recovery(self.path);self.update_view_state_badge();self.schedule_workspace_status()
        self.statusBar().showMessage('모든 편집을 원본으로 초기화했습니다. 실행 취소(Ctrl+Z)로 되돌릴 수 있습니다.',5000)
        return True
    def toggle_crop(self,on):
        if on and self.current:
            self.showing_original=False
            self.viewer.display(self.current,fit=False)
            box=self.box or (0,0,*self.current.size)
            self.viewer.set_crop_box(box if tuple(box)!=(0,0,*self.current.size) else None)
            self.update_view_state_badge()
        self.viewer.crop_mode=on;self.viewer.crop_drag=None;self.viewer.crop_pan=None
        self.viewer.setDragMode(QGraphicsView.DragMode.NoDrag if on else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewer.viewport().unsetCursor();self.viewer.viewport().update()
    def new_crop_selection(self):
        if not self.require_image():return
        self.crop_toggle.setChecked(True);self.set_box((0,0,*self.current.size));self.viewer.set_crop_box(None)
        self.viewer.setFocus();self.crop_info.setText('드래그로 새 영역 지정 · Shift+드래그도 가능')
    def change_crop_snap(self):
        step=self.crop_snap.currentData() or 1;self.viewer.crop_snap=step
        for spin in self.coords:spin.setSingleStep(step)
        if hasattr(self,'appearance') and self.appearance.get('crop_snap')!=step:
            self.appearance['crop_snap']=step;self.store.state('appearance',self.appearance)
    def set_ratio(self,text):
        self.viewer.ratio=0 if text=='자유' else float(text.split(':')[0])/float(text.split(':')[1])
        if self.current and self.box and self.viewer.ratio:
            x,y,w,h=self.box
            self.set_box(anchored_box((x,y),(x+w,y+h),self.current.size,self.viewer.ratio))
    def swap_crop_ratio(self):
        """선택된 크롭 비율을 가로/세로 맞바꾸고(예: 2:3 <-> 3:2), 자유/1:1에서는 현재 영역의 너비·높이를 스왑합니다."""
        if not self.require_image():return
        text=self.ratio.currentText()
        if ':' in text:
            a,b=text.split(':',1)
            swapped=f'{b}:{a}'
            if swapped!=text and self.ratio.findText(swapped)>=0:
                self.ratio.setCurrentText(swapped)
                return
        if not self.box:return
        x,y,w,h=self.box;iw,ih=self.current.size
        cx,cy=x+w/2.0,y+h/2.0
        nw,nh=min(iw,h),min(ih,w)
        nx,ny=int(round(cx-nw/2.0)),int(round(cy-nh/2.0))
        if not self.crop_toggle.isChecked():self.crop_toggle.setChecked(True)
        self.set_box(bounded_box((nx,ny,nw,nh),(iw,ih)))
    def center_crop_box(self):
        """현재 크롭 영역의 크기를 유지한 채 이미지 정중앙으로 이동합니다."""
        if not self.require_image() or not self.box:return
        x,y,w,h=self.box;iw,ih=self.current.size
        if not self.crop_toggle.isChecked():self.crop_toggle.setChecked(True)
        nx=(iw-w)//2;ny=(ih-h)//2
        self.set_box(bounded_box((nx,ny,w,h),(iw,ih)))
    def set_box(self,box):
        self.box=bounded_box(box,self.current.size) if self.current else tuple(box)
        for spin,value in zip(self.coords,self.box):spin.blockSignals(True);spin.setValue(value);spin.blockSignals(False)
        self.viewer.set_crop_box(self.box)
        x,y,w,h=self.box;self.crop_info.setText(f'{w} × {h} px · X {x} / Y {y}')
    def coords_changed(self):
        if not self.current:return
        box=list(s.value() for s in self.coords);sender=self.sender()
        index=self.coords.index(sender) if sender in self.coords else 2
        box[index]=snap_value(box[index],self.viewer.crop_snap)
        x,y,w,h=bounded_box(box,self.current.size)
        if self.viewer.ratio and index in (2,3):
            if index==2:h=w/self.viewer.ratio
            else:w=h*self.viewer.ratio
            x,y,w,h=anchored_box((x,y),(x+w,y+h),self.current.size,self.viewer.ratio)
        self.set_box((x,y,w,h))
    def rotate(self,degrees=90):
        if self.require_image():
            deg=int(degrees)
            self.push();self.current=self.current.rotate(-deg,expand=True);self.rotation=(self.rotation+deg)%360;self.operations.append({'rotate':deg});self.viewer.display(self.current);self.set_box((0,0,*self.current.size));self.update_view_state_badge();self.schedule_workspace_status()
    def flip(self,axis='horizontal'):
        if not self.require_image():return
        from PIL import Image
        method=Image.Transpose.FLIP_LEFT_RIGHT if axis=='horizontal' else Image.Transpose.FLIP_TOP_BOTTOM
        self.push();self.current=self.current.transpose(method);self.operations.append({'flip':axis});self.viewer.display(self.current);self.set_box((0,0,*self.current.size));self.update_view_state_badge();self.schedule_workspace_status()
    def apply_crop(self):
        if not self.require_image():return
        def work():
            result=crop_image(self.current,self.box)
            self.push()
            # Persist the precise pre-crop working image, including earlier edits.
            basepath=unique_path(self.store.root/'crop_sources',datetime.now().strftime('%Y%m%d-%H%M%S'))
            self.current.save(basepath)
            self.crop_context={'base':str(basepath),'base_hash':fingerprint(basepath),'box':list(self.box),'rotation':0,'source':str(self.path)}
            self.current=result;self.operations.append({'crop':self.crop_context});self.rotation=0;self.viewer.display(result);self.set_box((0,0,*result.size));self.crop_toggle.setChecked(False);self.update_view_state_badge();self.schedule_workspace_status()
            self.statusBar().showMessage('크롭 적용 완료. 내보내기 후 외부 수정본을 불러와 합성할 수 있습니다.')
        self.safe(work)
    def open_crop_record(self):
        path,_=_app_attr('QFileDialog',QFileDialog).getOpenFileName(self,'크롭 작업 기록 열기','','BMK JSON (*.bmk.json)')
        if not path:return
        def work():
            record=json.loads(Path(path).read_text(encoding='utf-8'));ctx=record.get('crop_context')
            if not ctx:raise ValueError('크롭 좌표가 없는 기록입니다.')
            base=Path(ctx['base'])
            if fingerprint(base)!=ctx['base_hash']:raise ValueError('크롭 원본 파일이 변경되었습니다.')
            if self.load(base) is False:return
            self.crop_context=ctx;self.update_view_state_badge();self.statusBar().showMessage('크롭 작업을 복원했습니다. 외부 수정본을 불러오세요.')
        self.safe(work)
    def edit_stitch_mask(self):
        if not self.crop_context:self.error('먼저 크롭을 적용하거나 크롭 작업 기록을 여세요.');return
        ctx=self.crop_context
        def work():
            if fingerprint(ctx['base'])!=ctx['base_hash']:raise ValueError('크롭 원본이 변경되었습니다.')
            region=crop_image(load_image(ctx['base']),ctx['box'],ctx['rotation'])
            mask=None
            if ctx.get('mask'):
                from PIL import Image
                if fingerprint(ctx['mask'])!=ctx['mask_hash']:raise ValueError('저장된 마스크 파일이 변경되었습니다.')
                with Image.open(ctx['mask']) as saved:mask=saved.convert('L')
            dialog=_lazy_attr('MaskDialog')(region,mask,self)
            if dialog.exec()==QDialog.DialogCode.Accepted and self.crop_context is ctx:
                path=unique_path(self.store.root/'masks',datetime.now().strftime('%Y%m%d-%H%M%S'))
                dialog.canvas.result().save(path);self.push()
                self.crop_context={**ctx,'mask':str(path),'mask_hash':fingerprint(path)}
                self.operations.append({'mask':str(path)});self.update_view_state_badge();self.schedule_workspace_status()
                self.statusBar().showMessage('스티치 마스크를 저장했습니다. 외부 수정본 합성 시 적용됩니다.')
        self.safe(work)
    def stitch(self):
        if not self.crop_context:self.error('먼저 크롭을 적용하거나 저장된 크롭 작업을 여세요.');return
        path,_=_app_attr('QFileDialog',QFileDialog).getOpenFileName(self,'외부 수정 결과 선택','','Images (*.png *.jpg *.jpeg *.webp)')
        if not path:return
        ctx=dict(self.crop_context);token=self.current
        def prepare():
            if fingerprint(ctx['base'])!=ctx['base_hash']:raise ValueError('크롭 원본 파일이 변경되었습니다.')
            mask=None
            if ctx.get('mask'):
                from PIL import Image
                if fingerprint(ctx['mask'])!=ctx['mask_hash']:raise ValueError('저장된 마스크 파일이 변경되었습니다.')
                with Image.open(ctx['mask']) as im:mask=im.convert('L')
            return load_image(ctx['base']),load_image(path),mask
        prepared=self.session_operation(prepare,'스티치 이미지와 마스크를 확인하고 있습니다…')
        if prepared is None:return
        base,patch,mask=prepared;dialog=_lazy_attr('StitchDialog')(base,patch,mask,ctx,self.feather.value(),self)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        dx,dy,angle,scale,feather=dialog.settings()
        def compute():
            if fingerprint(ctx['base'])!=ctx['base_hash']:raise ValueError('미리보기 중 크롭 원본이 변경되었습니다.')
            if ctx.get('mask') and fingerprint(ctx['mask'])!=ctx['mask_hash']:raise ValueError('미리보기 중 마스크가 변경되었습니다.')
            return stitch_image(base,patch,ctx['box'],ctx['rotation'],feather,mask,(dx,dy),angle,scale)
        def done(result):
            if self.current is token and self.crop_context==ctx and not self.closing_requested:
                self.push();self.current=result;self.operations.append({'stitch':path,'context':ctx,'offset':[dx,dy],'angle':angle,'scale':scale,'feather':feather})
                self.crop_context=None;self.viewer.display(result);self.set_box((0,0,*result.size));self.update_view_state_badge();self.schedule_workspace_status()
        self.task(compute,done)
    def choose_reference(self):
        path,_=_app_attr('QFileDialog',QFileDialog).getOpenFileName(self,'톤 기준 이미지','','Images (*.png *.jpg *.jpeg *.webp)')
        if path:self.reference.setText(path)
    def normalize_color(self):
        if not self.require_image():return
        token=self.current;path=self.path;source_hash=self.source_hash
        dialog=QDialog(self);dialog.setWindowTitle('원본 색상 정규화');outer=QVBoxLayout(dialog);outer.setSpacing(6)
        text=QLabel('원본을 다시 읽어 8비트 sRGB 작업본을 만듭니다. 현재 편집은 실행 취소로 돌아갈 수 있습니다.\nHDR 출력/모니터 제어가 아닌 SDR 변환입니다. 입력 색 공간을 확인하고 선택하세요.');text.setWordWrap(True);outer.addWidget(text)
        # 실시간 미리보기 영역(원본 vs 변환 결과)
        preview_row=QHBoxLayout();preview_row.setSpacing(8)
        def _make_preview_box(title):
            t=tokens()
            box=QWidget();bl=QVBoxLayout(box);bl.setContentsMargins(0,0,0,0);bl.setSpacing(4)
            bl.addWidget(QLabel(title))
            lbl=QLabel('미리보기 준비 중…');lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setMinimumSize(180,120);lbl.setMaximumHeight(165)
            lbl.setStyleSheet(f"QLabel {{ background:{t.get('well', t['bg'])}; color:{t['muted']}; border:1px solid {t['border']}; border-radius:8px; }}")
            bl.addWidget(lbl,1)
            return box,lbl
        before_box,before_lbl=_make_preview_box('현재 표시본')
        after_box,after_lbl=_make_preview_box('정규화 실시간 미리보기')
        preview_row.addWidget(before_box,1);preview_row.addWidget(after_box,1)
        outer.addLayout(preview_row)
        preview_status=QLabel('');preview_status.setWordWrap(True);outer.addWidget(preview_status)

        def _pil_to_qimage(im,max_w=280,max_h=150):
            w,h=im.size
            if w>max_w or h>max_h:
                scale=min(max_w/max(1,w),max_h/max(1,h))
                tw,th=max(1,int(round(w*scale))),max(1,int(round(h*scale)))
                small=im.resize((tw,th),reducing_gap=2.0)
            else:
                small=im
            rgba=small if small.mode=='RGBA' else small.convert('RGBA')
            raw=rgba.tobytes('raw','RGBA')
            return QImage(raw,rgba.width,rgba.height,rgba.width*4,QImage.Format.Format_RGBA8888).copy()

        preview_state={'closed':False,'native_small':None,'icc_qim':None,'icc_err':None,'loading_native':False,'rerun':False,'job':None,'before_job':None,'gen':0}
        if self.original is not None:
            orig_snapshot=self.original
            def load_before(job):
                if job.isInterruptionRequested():return None
                return _pil_to_qimage(orig_snapshot)
            def before_ready(qim):
                if qim is not None and not preview_state['closed']:
                    before_lbl.setPixmap(QPixmap.fromImage(qim));before_lbl.setText('')
            bjob=self.run_discovery('원본 미리보기 축소',load_before,before_ready)
            preview_state['before_job']=bjob
            bjob.finished.connect(lambda:preview_state.__setitem__('before_job',None) if preview_state['before_job'] is bjob else None)

        form_host=QWidget();layout=QFormLayout(form_host);layout.setContentsMargins(0,2,0,2);layout.setVerticalSpacing(6);outer.addWidget(form_host)
        mode=QComboBox();mode.addItem('내장 ICC → sRGB','icc');mode.addItem('고정밀 / 직접 입력 해석','hdr');layout.addRow('변환',mode)
        encoding=QComboBox();encoding.addItem('선형 RGB · sRGB 원색','linear');encoding.addItem('sRGB 감마 RGB','srgb');layout.addRow('입력 해석',encoding)
        exposure=QDoubleSpinBox();exposure.setRange(-16,16);exposure.setSingleStep(0.1);exposure.setSuffix(' EV');exposure.setMinimumHeight(30)
        exposure_slider=QSlider(Qt.Orientation.Horizontal);exposure_slider.setRange(-40,40);exposure_slider.setValue(0)
        exposure_slider.setToolTip('노출 빠른 조절 (-4.0 ~ +4.0 EV · 더 넓은 범위는 숫자 칸 입력)')
        exp_row=QWidget();el=QHBoxLayout(exp_row);el.setContentsMargins(0,0,0,0);el.addWidget(exposure_slider,1);el.addWidget(exposure)
        layout.addRow('노출',exp_row)
        tone=QComboBox();tone.addItem('명암 기반 Reinhard','reinhard');tone.addItem('0~1 범위로 자르기','clip');layout.addRow('HDR → SDR',tone)
        premult=QCheckBox('입력이 알파 사전 곱 RGB');layout.addRow(premult)
        def _slider_to_spin(val):
            exposure.blockSignals(True);exposure.setValue(val/10.0);exposure.blockSignals(False);schedule_preview()
        def _spin_to_slider(val):
            exposure_slider.blockSignals(True);exposure_slider.setValue(max(-40,min(40,int(round(val*10)))));exposure_slider.blockSignals(False);schedule_preview()
        exposure_slider.valueChanged.connect(_slider_to_spin)
        exposure.valueChanged.connect(_spin_to_slider)

        preview_timer=QTimer(dialog);preview_timer.setSingleShot(True);preview_timer.setInterval(120)

        def render_preview():
            if preview_state['closed']:return
            cur_mode=mode.currentData()
            cur_opts={'mode':cur_mode,'encoding':encoding.currentData(),'exposure':exposure.value(),'tone_map':tone.currentData(),'premultiplied':premult.isChecked()}
            if cur_mode=='icc':
                # ICC 모드로 전환되면 실행 중이던 이전 HDR 작업과 세대를 즉시 무효화합니다.
                preview_state['gen']+=1;gen=preview_state['gen']
                preview_state['rerun']=False
                if preview_state['job'] is not None:
                    preview_state['job'].requestInterruption()
                if preview_state['icc_qim'] is not None or preview_state['icc_err'] is not None:
                    if preview_state['icc_qim'] is not None:
                        after_lbl.setPixmap(QPixmap.fromImage(preview_state['icc_qim']));after_lbl.setText('')
                        preview_status.setText('실시간 미리보기 · 내장 ICC → sRGB')
                    else:
                        after_lbl.setPixmap(QPixmap());after_lbl.setText('ICC 없음');preview_status.setText(preview_state['icc_err'])
                    return
            else:
                if preview_state['loading_native']:
                    preview_state['rerun']=True
                    return
                if preview_state['job'] is not None:
                    preview_state['job'].requestInterruption()
                preview_state['gen']+=1;gen=preview_state['gen']
            if cur_mode=='hdr' and preview_state['native_small'] is not None:
                small_ref=preview_state['native_small']
                preview_status.setText('실시간 미리보기 계산 중…')
                def render_hdr_cached(job):
                    if job.isInterruptionRequested():return None
                    try:
                        from .color import normalize_pixels
                        im=normalize_pixels(small_ref,cur_opts['encoding'],cur_opts['exposure'],cur_opts['tone_map'],cur_opts['premultiplied'])
                        if job.isInterruptionRequested():return None
                        return ('hdr_cached',_pil_to_qimage(im),None)
                    except Exception as exc:
                        return ('hdr_cached',None,str(exc))
                def hdr_cached_ready(payload):
                    if payload is None or preview_state['closed'] or gen!=preview_state['gen'] or mode.currentData()!='hdr':return
                    _,qim,err=payload
                    if qim is not None:
                        after_lbl.setPixmap(QPixmap.fromImage(qim));after_lbl.setText('')
                        preview_status.setText(f"실시간 미리보기 · {cur_opts['encoding']} / {cur_opts['exposure']:+.1f} EV / {cur_opts['tone_map']}")
                    else:
                        after_lbl.setPixmap(QPixmap());after_lbl.setText('미리보기 불가');preview_status.setText(err or '')
                job=self.run_discovery('색상 정규화 미리보기',render_hdr_cached,hdr_cached_ready)
                preview_state['job']=job
                job.finished.connect(lambda:preview_state.__setitem__('job',None) if preview_state['job'] is job else None)
                return
            if cur_mode=='hdr':
                preview_state['loading_native']=True
                preview_state['rerun']=False
            preview_status.setText('원본 미리보기 준비 중…')
            def load_preview(job):
                if job.isInterruptionRequested():
                    return None
                if cur_mode=='icc':
                    try:
                        img,_=_lazy_attr('normalize_source')(path,mode='icc')
                        if job.isInterruptionRequested():return None
                        return ('icc',_pil_to_qimage(img),None)
                    except Exception as exc:
                        return ('icc',None,str(exc))
                try:
                    from .color import native_pixels,normalize_pixels
                    pixels,_=native_pixels(path)
                    if job.isInterruptionRequested():return None
                    step=max(1,max(pixels.shape[0],pixels.shape[1])//480)
                    small=pixels[::step,::step].copy()
                    img=normalize_pixels(small,cur_opts['encoding'],cur_opts['exposure'],cur_opts['tone_map'],cur_opts['premultiplied'])
                    if job.isInterruptionRequested():return None
                    return ('hdr',(small,_pil_to_qimage(img)),None)
                except Exception as exc:
                    return ('hdr',None,str(exc))
            def preview_ready(payload):
                if cur_mode=='hdr':
                    preview_state['loading_native']=False
                if payload is None or preview_state['closed']:return
                kind,data,err=payload
                # ICC/HDR 캐시는 재사용 가능하도록 저장하되, 화면 반영은 세대·현재 모드가 일치할 때만 수행합니다.
                if kind=='icc':
                    preview_state['icc_qim']=data;preview_state['icc_err']=err
                    if gen!=preview_state['gen'] or mode.currentData()!='icc':return
                    render_preview()
                elif data is not None:
                    small,qim=data
                    preview_state['native_small']=small
                    if gen!=preview_state['gen'] or mode.currentData()!='hdr':return
                    if preview_state['rerun']:
                        preview_state['rerun']=False
                        render_preview()
                    else:
                        after_lbl.setPixmap(QPixmap.fromImage(qim));after_lbl.setText('')
                        preview_status.setText(f"실시간 미리보기 · {cur_opts['encoding']} / {cur_opts['exposure']:+.1f} EV / {cur_opts['tone_map']}")
                elif err:
                    if gen!=preview_state['gen'] or mode.currentData()!='hdr':return
                    after_lbl.setPixmap(QPixmap());after_lbl.setText('미리보기 불가');preview_status.setText(err)
            job=self.run_discovery('색상 정규화 미리보기',load_preview,preview_ready)
            preview_state['job']=job
            def on_done():
                if preview_state['job'] is job:
                    preview_state['job']=None
                if cur_mode=='hdr':
                    preview_state['loading_native']=False
            job.finished.connect(on_done)

        preview_timer.timeout.connect(render_preview)
        def schedule_preview(*_a):
            if not preview_state['closed']:
                preview_timer.start()

        def mode_changed():
            enabled=mode.currentData()=='hdr'
            for widget in (encoding,exposure,exposure_slider,tone,premult):widget.setEnabled(enabled)
            schedule_preview()
        mode.currentIndexChanged.connect(mode_changed)
        encoding.currentIndexChanged.connect(schedule_preview)
        tone.currentIndexChanged.connect(schedule_preview)
        premult.toggled.connect(schedule_preview)
        if _lazy_attr('high_precision')(path):
            mode.setCurrentIndex(1)
            if path.suffix.lower()=='.png':encoding.setCurrentIndex(1);tone.setCurrentIndex(1)
        mode_changed()
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel);outer.addWidget(controls)
        controls.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(dialog.accept);controls.rejected.connect(dialog.reject)
        def _cleanup_preview(*_a):
            preview_state['closed']=True;preview_timer.stop()
            for key in ('job','before_job'):
                if preview_state[key] is not None:
                    preview_state[key].requestInterruption()
        dialog.finished.connect(_cleanup_preview)
        dialog.adjustSize()
        hint=dialog.sizeHint()
        fit_to_screen(dialog,max(680,hint.width()),max(540,hint.height()+12),margin_y=48)
        if dialog.exec()!=QDialog.DialogCode.Accepted or self.current is not token:return
        options={'mode':mode.currentData(),'encoding':encoding.currentData(),'exposure':exposure.value(),'tone_map':tone.currentData(),'premultiplied':premult.isChecked()}
        def work():
            if fingerprint(path)!=source_hash:raise ValueError('원본이 변경되어 색상 변환을 중단했습니다.')
            result=_lazy_attr('normalize_source')(path,**options)
            if fingerprint(path)!=source_hash:raise ValueError('변환 중 원본이 변경되었습니다.')
            return result
        def done(result):
            if self.current is not token or self.path!=path or self.closing_requested:return
            image,record=result;self.push();self.current=image;self.rotation=0;self.crop_context=None
            self.operations=[{'color_normalization':record}];self.viewer.display(image);self.set_box((0,0,*image.size));self.update_view_state_badge();self.schedule_workspace_status()
            self.statusBar().showMessage('sRGB 작업본으로 정규화했습니다. 원본 파일은 유지됩니다.')
        self.task(work,done)
    def preview_tone(self):
        if not self.require_image():return
        ref=self.reference.text().strip()
        if not ref:self.error('기준 이미지를 선택하세요.');return
        token=self.current
        def work():
            dialog=_lazy_attr('ToneDialog')(token,load_image(ref),self.strength.value(),self.levels.value(),self.luminance.isChecked(),self)
            if dialog.exec()==QDialog.DialogCode.Accepted and self.current is token:
                self.strength.setValue(dialog.strength.value()/100);self.restore_tone()
        self.safe(work)
    def restore_tone(self):
        if not self.require_image():return
        ref=self.reference.text().strip()
        if not ref:self.error('기준 이미지를 선택하세요.');return
        content=self.current.copy();token=self.current;strength=self.strength.value();levels=self.levels.value();lum=self.luminance.isChecked()
        backend=self.tone_backend.currentData()
        self.statusBar().showMessage('톤 복원 계산 중… 다른 이미지로 이동하면 결과를 적용하지 않습니다.')
        def done(result):
            if self.current is token and not self.closing_requested:
                self.push();self.current=result;self.operations.append({'tone':ref,'strength':strength,'levels':levels,'luminance':lum,'backend':backend});self.viewer.display(result);self.update_view_state_badge();self.schedule_workspace_status();self.statusBar().showMessage('톤 복원을 적용했습니다. 원본 보기 / 실행 취소로 비교할 수 있습니다.')
        restore=_lazy_attr('tone_restore_cuda') if backend=='cuda' else tone_restore
        self.task(lambda:restore(content,load_image(ref),strength,levels,lum),done)
    def _export_preferences(self):
        app_cfg=getattr(self,'appearance',None) or {}
        try:fmt,ext=normalize_export_format(app_cfg.get('export_format','PNG'))
        except ValueError:fmt,ext=('PNG','.png')
        try:quality=max(1,min(100,int(app_cfg.get('export_quality',92))))
        except (TypeError,ValueError):quality=92
        lossless=bool(app_cfg.get('export_lossless',False))
        return fmt,ext,quality,lossless
    def _image_work_body(self):
        """현재 이미지에 귀속된 작업 프롬프트·메모 본문을 반환합니다(별도 노트 편집 중 혼입 방지)."""
        if not getattr(self,'note_mode',False):
            return self.note_body()
        saved=self.store.asset(self.path) if self.path else None
        return {
            'schema':1,
            'source':str(self.path) if self.path else None,
            'prompt':saved[0] if saved else '',
            'negative':saved[1] if saved else '',
            'notes':saved[2] if saved else '',
        }
    def _save_export_file(self,destination,image_format,quality,lossless):
        record={'schema':1,'source':str(self.path),'original_metadata':self.info,'work':self._image_work_body(),'crop_context':self.crop_context,'operations':self.operations}
        saved=save_derived(self.current,destination,record,image_format=image_format,quality=quality,lossless=lossless)
        self._remember_export_dir(saved)
        self.exported_state=self.edit_state()
        self.discard_recovery(self.path)
        self.schedule_workspace_status()
        extra=f' · {image_format}'+(f' (무손실)' if image_format=='WEBP' and lossless else (f' (품질 {quality})' if image_format!='PNG' else ''))
        self.statusBar().showMessage(f'저장 완료: {saved}{extra} · 기록: .bmk.json')
        return saved
    def export_image(self):
        if not self.require_image():return False
        fmt,ext,quality,lossless=self._export_preferences()
        note_name='' if getattr(self,'note_mode',False) else self.note_title.text()
        stem=self.safe(lambda:_lazy_attr('export_stem')(self.appearance.get('export_pattern','{source}_edited'),self.path or 'image.png',self.current.size,note_name))
        if stem is None:return False
        proposed=unique_path(self._export_dir(),stem,ext)
        filter_order={'PNG':['PNG (*.png)','WebP (*.webp)','JPEG (*.jpg *.jpeg)'],'WEBP':['WebP (*.webp)','PNG (*.png)','JPEG (*.jpg *.jpeg)'],'JPEG':['JPEG (*.jpg *.jpeg)','PNG (*.png)','WebP (*.webp)']}[fmt]
        filters=';;'.join(filter_order)
        path,chosen_filter=_app_attr('QFileDialog',QFileDialog).getSaveFileName(self,'작업본 내보내기',str(proposed),filters)
        if path:
            chosen_path=Path(path)
            if chosen_path.suffix.lower() in ('.png','.webp','.jpg','.jpeg'):
                out_fmt,_=normalize_export_format(None,chosen_path)
            elif 'PNG' in (chosen_filter or ''):
                out_fmt='PNG'
            elif 'WebP' in (chosen_filter or ''):
                out_fmt='WEBP'
            elif 'JPEG' in (chosen_filter or ''):
                out_fmt='JPEG'
            else:
                out_fmt=fmt
            return bool(self.safe(lambda:self._save_export_file(chosen_path,out_fmt,quality,lossless)))
        return False
    def quick_export_shortcut(self):
        """Ctrl+Shift+E 단축키 진입: 이미지 라이브러리 작업 화면에서만 실행합니다."""
        if hasattr(self,'main_tabs') and self.main_tabs.currentIndex()!=1:
            self.statusBar().showMessage('빠른 내보내기는 이미지 라이브러리 화면에서만 사용할 수 있습니다.',3000)
            return False
        if getattr(self,'note_mode',False):
            self.statusBar().showMessage('별도 노트 편집 중에는 빠른 내보내기를 실행하지 않습니다. 이미지 작업 탭으로 전환하세요.',3000)
            return False
        return self.quick_export_image()
    def quick_export_image(self):
        """저장된 기본 포맷·품질과 마지막 내보내기 폴더로 대화상자 없이 즉시 작업본을 내보냅니다(원본 불변)."""
        if not self.require_image():return False
        fmt,ext,quality,lossless=self._export_preferences()
        note_name='' if getattr(self,'note_mode',False) else self.note_title.text()
        stem=self.safe(lambda:_lazy_attr('export_stem')(self.appearance.get('export_pattern','{source}_edited'),self.path or 'image.png',self.current.size,note_name))
        if stem is None:return False
        target=unique_path(self._export_dir(),stem,ext)
        return bool(self.safe(lambda:self._save_export_file(target,fmt,quality,lossless)))
    def export_options_dialog(self):
        """내보내기 포맷(PNG/WebP/JPEG)·품질·WebP 무손실을 지정하고 저장하거나 바로 내보냅니다."""
        fmt,_,quality,lossless=self._export_preferences()
        dialog=QDialog(self);dialog.setWindowTitle('내보내기 형식 / 품질 설정');layout=QFormLayout(dialog)
        fmt_combo=QComboBox()
        fmt_combo.addItem('PNG · 무손실 (알파 보존)','PNG')
        fmt_combo.addItem('WebP · 고압축 (알파 보존)','WEBP')
        fmt_combo.addItem('JPEG · 범용 손실 (알파는 흰 배경 합성)','JPEG')
        fmt_combo.setCurrentIndex(max(0,fmt_combo.findData(fmt)))
        quality_spin=QSpinBox();quality_spin.setRange(1,100);quality_spin.setValue(quality);quality_spin.setSuffix(' %')
        quality_slider=QSlider(Qt.Orientation.Horizontal);quality_slider.setRange(1,100);quality_slider.setValue(quality)
        quality_slider.valueChanged.connect(quality_spin.setValue);quality_spin.valueChanged.connect(quality_slider.setValue)
        q_row=QWidget();ql=QHBoxLayout(q_row);ql.setContentsMargins(0,0,0,0);ql.addWidget(quality_slider,1);ql.addWidget(quality_spin)
        lossless_check=QCheckBox('WebP 무손실 모드');lossless_check.setChecked(lossless)
        def _sync_enabled():
            cur=fmt_combo.currentData()
            is_webp=cur=='WEBP';is_png=cur=='PNG'
            lossless_check.setEnabled(is_webp)
            q_enabled=(not is_png) and (not (is_webp and lossless_check.isChecked()))
            quality_spin.setEnabled(q_enabled);quality_slider.setEnabled(q_enabled)
        fmt_combo.currentIndexChanged.connect(_sync_enabled);lossless_check.toggled.connect(_sync_enabled);_sync_enabled()
        layout.addRow('기본 형식',fmt_combo);layout.addRow('품질',q_row);layout.addRow('',lossless_check)
        layout.addRow(QLabel('원본 이미지는 절대 덮어쓰지 않으며 .bmk.json 작업 기록을 함께 저장합니다.'))
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText('설정 저장')
        quick_btn=controls.addButton('저장 후 빠른 내보내기',QDialogButtonBox.ButtonRole.ActionRole)
        quick_btn.setEnabled(bool(self.current))
        run_quick={'go':False}
        def _save_and_quick():
            run_quick['go']=True;dialog.accept()
        quick_btn.clicked.connect(_save_and_quick)
        controls.accepted.connect(dialog.accept);controls.rejected.connect(dialog.reject)
        layout.addRow(controls);fit_to_screen(dialog,460,260)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return False
        self.appearance['export_format']=fmt_combo.currentData()
        self.appearance['export_quality']=quality_spin.value()
        self.appearance['export_lossless']=lossless_check.isChecked()
        self.store.state('appearance',self.appearance)
        if run_quick['go']:
            return self.quick_export_image()
        self.statusBar().showMessage(f"기본 내보내기 설정 저장: {self.appearance['export_format']} (품질 {self.appearance['export_quality']})",4000)
        return True
    def edit_state(self):return json_text({'operations':self.operations,'crop_context':self.crop_context})
    def image_dirty(self):return bool(self.operations) and self.edit_state() not in (self.exported_state,self.checkpoint_state)
    def checkpoint_payload(self):
        return copy.deepcopy({'schema':1,'source':str(self.path),'source_hash':self.source_hash,'operations':self.operations,
               'crop_context':self.crop_context,'rotation':self.rotation,'box':self.box,'exported_state':self.exported_state})
    def discard_recovery(self,path):
        if path is None:return
        key=str(path);self.recovery_versions[key]=self.recovery_versions.get(key,0)+1
        self.recovery_saved.pop(key,None);self.recovery.remove(path)
    def auto_checkpoint(self):
        if self.closing_requested or self.recovery_job or self.loading or QApplication.activeModalWidget() or not self.appearance.get('auto_checkpoint',True):return
        if not self.image_dirty():return
        key=str(self.path);signature=self.edit_state()
        if self.recovery_saved.get(key)==signature:return
        self.save_draft();self.save_window_state();state=self.checkpoint_payload()
        # Editing operations replace PIL images; the captured image is immutable here.
        content=self.current;version=self.recovery_versions.get(key,0)
        job_cls=_app_attr('Job')
        job=job_cls(lambda:self.recovery.save(content,state));self.recovery_job=job;self.jobs.append(job)
        def saved(result):
            if self.recovery_versions.get(key,0)!=version:self.recovery.remove(key);return
            self.recovery_saved[key]=signature;self.schedule_workspace_status()
            if str(self.path)==key:self.statusBar().showMessage('자동 복구본 저장 완료 · 원본은 유지됩니다.',3000)
        def finish():self.jobs.remove(job);self.recovery_job=None;self.schedule_workspace_status()
        job.result.connect(saved);job.failed.connect(lambda error:self.statusBar().showMessage('자동 복구 저장 실패: '+error));job.finished.connect(finish);job.start();self.schedule_workspace_status()
    def session_operation(self,fn,title,quiet=False):
        wait_cls=_app_attr('CheckpointWait')
        job_cls=_app_attr('Job')
        dialog=wait_cls(self);dialog.setWindowTitle('편집 작업');layout=QVBoxLayout(dialog);layout.addWidget(QLabel(title))
        progress=QProgressBar();progress.setRange(0,0);layout.addWidget(progress)
        results=[];errors=[];job=job_cls(fn);self.jobs.append(job)
        job.result.connect(results.append);job.failed.connect(errors.append)
        def finish():self.jobs.remove(job);dialog.accept()
        job.finished.connect(finish);job.start();dialog.exec()
        self.session_error=errors[0] if errors else ''
        if errors and not quiet:self.error(errors[0])
        return results[0] if results and not errors else None
    def save_edit_session(self):
        if not self.require_image():return False
        self.save_draft();content=self.current.copy()
        state=self.checkpoint_payload()
        saved=self.session_operation(lambda:self.sessions.save(content,state),'이미지와 크롭 작업을 보관하고 있습니다…')
        if saved:
            self.discard_recovery(self.path)
            self.checkpoint_state=json_text({'operations':state['operations'],'crop_context':state['crop_context']});self.save_window_state();self.schedule_workspace_status();self.statusBar().showMessage('편집 작업을 보관했습니다. 원본을 다시 열면 작업본이 복원됩니다.');return True
        return False
    def open_edit_sessions(self):
        dialog=QDialog(self);dialog.setWindowTitle('보관한 편집 작업');fit_to_screen(dialog,720,400);layout=QVBoxLayout(dialog)
        items=QListWidget();layout.addWidget(items)
        entries=dict(self.sessions.entries());entries.update(dict(self.recovery.entries()))
        for path in self.store.hidden_paths():
            if not Path(path).is_file():entries.setdefault(path,'원본 경로를 찾을 수 없음')
        missing=self.store.db.execute('SELECT path FROM source_identity').fetchall()
        for (path,) in missing:
            if not Path(path).is_file():entries.setdefault(path,'원본 경로를 찾을 수 없음')
        for path,updated in entries.items():
            item=QListWidgetItem(f'{Path(path).name}\n{updated} · {path}');item.setData(Qt.ItemDataRole.UserRole,path);items.addItem(item)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Open|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Open).setText('열기');buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        reconnect=button('선택 원본 재연결…',lambda:self.reconnect_selected(items,dialog));layout.addWidget(reconnect)
        if dialog.exec()==QDialog.DialogCode.Accepted and items.currentItem():self.safe(lambda:self.load(items.currentItem().data(Qt.ItemDataRole.UserRole)))
    def reconnect_selected(self,items,dialog):
        item=items.currentItem()
        if item is None:return
        if self.jobs:self.statusBar().showMessage('진행 중인 작업이 끝난 뒤 재연결하세요.');return
        old=item.data(Qt.ItemDataRole.UserRole)
        new,_=_app_attr('QFileDialog',QFileDialog).getOpenFileName(self,'이동한 동일 원본 선택 — SHA256 검증','','Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.exr)')
        if not new:return
        self.save_draft()
        result=self.session_operation(lambda:_lazy_attr('relink_source')(self.store.root,old,new),'원본과 보관 작업의 해시를 검증하고 연결을 복사합니다…')
        if result:
            self.removed_paths=self.store.hidden_paths();self.search_extra=SearchExtras(self.store);self.refresh_favorite_badges()
            self.library.remove_paths([old]);self.library_items.pop(old,None);self.searchable.pop(old,None);self.index_stamps.pop(old,None)
            self.add_paths([result],False);item.setData(Qt.ItemDataRole.UserRole,result);item.setText('재연결 완료 · '+result)
            self.statusBar().showMessage('재연결 완료 · 이전 기록은 유지했습니다. 열기를 눌러 복원하세요.')
