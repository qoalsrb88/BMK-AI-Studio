"""이미지 편집·크롭·회전·스티치·톤 복원·색상 정규화·내보내기·세션 보관 UI 믹스인."""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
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
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
)

from .appearance import tokens
from .core import (
    crop_image,
    fingerprint,
    json_text,
    load_image,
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
                if getattr(self,'showing_original',False):
                    badge.setText('원본 보는 중 · 작업본으로')
                    badge.setToolTip('현재 원본을 보고 있습니다. 클릭하면 작업본 보기로 돌아갑니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t['accent']}; color:{t['on_accent']}; border:none; border-radius:10px; padding:2px 10px; font-weight:600; }}"
                        f"QPushButton:hover {{ background:{t['accent_hover']}; }}"
                    )
                elif self.operations:
                    badge.setText(f'작업본 · 편집 {len(self.operations)}건')
                    badge.setToolTip('현재 작업본을 보고 있습니다. 클릭하면 원본 보기로 전환합니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t['surface2']}; color:{t['fg']}; border:1px solid {t['border']}; border-radius:10px; padding:2px 10px; }}"
                        f"QPushButton:hover {{ border-color:{t['accent']}; }}"
                    )
                else:
                    badge.setText('작업본 (원본과 동일)')
                    badge.setToolTip('편집 전 상태입니다. 클릭하면 원본 보기로 전환합니다.')
                    badge.setStyleSheet(
                        f"QPushButton {{ background:{t['surface2']}; color:{t['muted']}; border:1px solid {t['border']}; border-radius:10px; padding:2px 10px; }}"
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
        dialog=QDialog(self);dialog.setWindowTitle('원본 색상 정규화');layout=QFormLayout(dialog)
        text=QLabel('원본을 다시 읽어 8비트 sRGB 작업본을 만듭니다. 현재 편집은 실행 취소로 돌아갈 수 있습니다.\nHDR 출력/모니터 제어가 아닌 SDR 변환입니다. 입력 색 공간을 확인하고 선택하세요.');text.setWordWrap(True);layout.addRow(text)
        mode=QComboBox();mode.addItem('내장 ICC → sRGB','icc');mode.addItem('고정밀 / 직접 입력 해석','hdr');layout.addRow('변환',mode)
        encoding=QComboBox();encoding.addItem('선형 RGB · sRGB 원색','linear');encoding.addItem('sRGB 감마 RGB','srgb');layout.addRow('입력 해석',encoding)
        exposure=QDoubleSpinBox();exposure.setRange(-16,16);exposure.setSuffix(' EV');layout.addRow('노출',exposure)
        tone=QComboBox();tone.addItem('명암 기반 Reinhard','reinhard');tone.addItem('0~1 범위로 자르기','clip');layout.addRow('HDR → SDR',tone)
        premult=QCheckBox('입력이 알파 사전 곱 RGB');layout.addRow(premult)
        def mode_changed():
            enabled=mode.currentData()=='hdr'
            for widget in (encoding,exposure,tone,premult):widget.setEnabled(enabled)
        mode.currentIndexChanged.connect(mode_changed)
        if _lazy_attr('high_precision')(path):
            mode.setCurrentIndex(1)
            if path.suffix.lower()=='.png':encoding.setCurrentIndex(1);tone.setCurrentIndex(1)
        mode_changed()
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel);layout.addRow(controls)
        controls.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(dialog.accept);controls.rejected.connect(dialog.reject)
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
    def export_image(self):
        if not self.require_image():return False
        stem=self.safe(lambda:_lazy_attr('export_stem')(self.appearance.get('export_pattern','{source}_edited'),self.path or 'image.png',self.current.size,self.note_title.text()))
        if stem is None:return False
        proposed=unique_path(self._export_dir(),stem)
        path,_=_app_attr('QFileDialog',QFileDialog).getSaveFileName(self,'PNG 작업본 내보내기',str(proposed),'PNG (*.png)')
        if path:
            def work():
                record={'schema':1,'source':str(self.path),'original_metadata':self.info,'work':self.note_body(),'crop_context':self.crop_context,'operations':self.operations}
                saved=save_derived(self.current,Path(path).with_suffix('.png'),record)
                self._remember_export_dir(saved)
                self.exported_state=self.edit_state()
                self.discard_recovery(self.path)
                self.schedule_workspace_status()
                self.statusBar().showMessage(f'저장 완료: {saved} · 기록: .bmk.json')
                return True
            return bool(self.safe(work))
        return False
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
