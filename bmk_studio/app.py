from __future__ import annotations
import json
import os
import sys
import copy
import base64
import stat
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QMimeData, QUrl, QRectF, QTimer, QSettings, QSize, QEvent, QSignalBlocker
from PySide6.QtGui import QPixmap, QColor, QPen, QKeySequence, QAction, QActionGroup, QPainter, QDesktopServices, QFontDatabase, QFont, QTextCursor, QIcon, QTextOption
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QLabel, QPushButton, QLineEdit, QPlainTextEdit, QTextEdit, QTabWidget, QListWidget,
    QListWidgetItem, QFileDialog, QMessageBox, QComboBox, QAbstractSpinBox, QDoubleSpinBox, QSpinBox,
    QCheckBox, QGraphicsView, QGraphicsScene, QGraphicsRectItem, QAbstractItemView,
    QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QProgressBar, QTreeWidget, QTreeWidgetItem, QScrollArea, QTabBar, QMenu, QSlider, QStackedWidget, QFrame, QHeaderView, QInputDialog, QSizePolicy, QButtonGroup)
from . import shell_actions
from .workspace import WorkspaceMixin, TrackedJobs, bar, PANES, SIDEBAR_WIDTH
from .discovery_ui import DiscoveryMixin
from .main_tabs import MainTabsMixin
from .note_sync_ui import NoteSyncMixin
from .notes_ui import NotesMixin, NoteTreeWidget, NoteFindReplaceBar
from .image_edit_ui import ImageEditMixin
from .tagging_ui import TaggingMixin
from .ui_helpers import button, row, replace_text, fit_to_screen
from .viewer import Viewer
from .appearance import apply_theme, decorate, icon, ghost, caption, tokens, on_grid, ElidedLabel, CANVAS, CANVAS_DARK, CANVAS_TEXT, CONTROL, FONT_SIZE_DEFAULT, make_app_font
from .ui.tokens import reset_font_cache
from .ui.widgets import CardFrame, StatusPill, ToastOverlay, FloatingBatchBar
from .hints import HintListWidget
from .background import JobCenter
from .prompt_highlight import PromptEdit, format_prompt_stats, refresh_all as refresh_highlighting
from .chips import ChipRow, flow
from .metadata import format_key_params_summary
from .adaptive_tabs import AdaptiveTabWidget
from .crop_ui import CropInteraction,bounded_box,anchored_box,snap_value
from . import data_location, __version__
from .core import (Store, connect_db, data_dir, inspect_image, load_image, json_text, fingerprint,
    unique_path, save_derived, crop_image, stitch_image, tone_restore, EXTENSIONS, file_stamp, resize_image, normalize_category, validate_note, searchable_tags,
    NOTE_IMPORT_CONFIRM, note_json_files, note_import_question, note_import_summary)
from .vendor.prompt_converter import BMKPromptSyntaxConverter
from .tagger import Tagger, model_signature, inference_signature
from .library import IndexJob, FolderWatch, folder_snapshot
from .library_view import LibraryView
from .library_disk import SearchExtras
from .sessions import Sessions

# 기동 시 불필요한 다이얼로그·네트워크·이미지 가공 모듈은 실제 사용 시점에 지연 로드합니다.
# PyInstaller가 정적 바이트코드 분석으로 모든 하위 모듈을 누락 없이 수집하도록 함수 내부에 명시적 import를 둡니다.
def _load_data_directory_dialog():
    from .data_dialog import DataDirectoryDialog
    return DataDirectoryDialog

def _load_batch_tag_job():
    from .batch import BatchTagJob
    return BatchTagJob

def _load_relink_source():
    from .relink import relink_source
    return relink_source

def _load_export_stem():
    from .prompt_tools import export_stem
    return export_stem

def _load_wildcard_dialog():
    from .wildcard_dialog import WildcardDialog
    return WildcardDialog

def _load_note_fields_dialog():
    from .note_fields import NoteFieldsDialog
    return NoteFieldsDialog

def _load_compile_loras():
    from .note_fields import compile_loras
    return compile_loras

def _load_model_download_dialog():
    from .model_dialog import ModelDownloadDialog
    return ModelDownloadDialog

def _load_queue_dialog():
    from .queue_dialog import QueueDialog
    return QueueDialog

def _load_tone_restore_cuda():
    from .gpu_tone import tone_restore_cuda
    return tone_restore_cuda

def _load_normalize_source():
    from .color import normalize_source
    return normalize_source

def _load_high_precision():
    from .color import high_precision
    return high_precision

def _load_stitch_dialog():
    from .stitch_dialog import StitchDialog
    return StitchDialog

def _load_resize_dialog():
    from .dialogs import ResizeDialog
    return ResizeDialog

def _load_compare_dialog():
    from .dialogs import CompareDialog
    return CompareDialog

def _load_mask_dialog():
    from .dialogs import MaskDialog
    return MaskDialog

def _load_tone_dialog():
    from .dialogs import ToneDialog
    return ToneDialog

def _load_revision_dialog():
    from .dialogs import RevisionDialog
    return RevisionDialog

_LAZY_LOADERS = {
    'DataDirectoryDialog': _load_data_directory_dialog,
    'BatchTagJob': _load_batch_tag_job,
    'relink_source': _load_relink_source,
    'export_stem': _load_export_stem,
    'WildcardDialog': _load_wildcard_dialog,
    'NoteFieldsDialog': _load_note_fields_dialog,
    'compile_loras': _load_compile_loras,
    'ModelDownloadDialog': _load_model_download_dialog,
    'QueueDialog': _load_queue_dialog,
    'tone_restore_cuda': _load_tone_restore_cuda,
    'normalize_source': _load_normalize_source,
    'high_precision': _load_high_precision,
    'StitchDialog': _load_stitch_dialog,
    'ResizeDialog': _load_resize_dialog,
    'CompareDialog': _load_compare_dialog,
    'MaskDialog': _load_mask_dialog,
    'ToneDialog': _load_tone_dialog,
    'RevisionDialog': _load_revision_dialog,
}

def __getattr__(name):
    loader = _LAZY_LOADERS.get(name)
    if loader is None:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    value = loader()
    globals()[name] = value
    return value

def _lazy(name):
    return globals()[name] if name in globals() else __getattr__(name)

def configure_app(app):
    # offscreen 플랫폼(시각 QA)에서만 Windows 시스템 폰트를 직접 등록하고, 일반 Windows GUI는 시스템 폰트를 그대로 씁니다.
    if app.platformName().lower() == 'offscreen':
        fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
        for name in ('malgun.ttf','malgunbd.ttf','segoeui.ttf'):
            if (fonts/name).is_file():QFontDatabase.addApplicationFont(str(fonts/name))
        reset_font_cache()
    app.setFont(make_app_font(FONT_SIZE_DEFAULT))
    app.setStyle('Fusion');apply_theme(app, font_size=FONT_SIZE_DEFAULT)

class Job(QThread):
    result = Signal(object)
    failed = Signal(str)
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
    def run(self):
        try:
            self.result.emit(self.fn())
        except Exception as exc:
            self.failed.emit(str(exc))

class CheckpointWait(QDialog):
    def reject(self):pass
    def closeEvent(self,event):event.ignore()

class Studio(MainTabsMixin,DiscoveryMixin,WorkspaceMixin,NoteSyncMixin,NotesMixin,ImageEditMixin,TaggingMixin,QMainWindow):
    def __init__(self, root=None, location_config=None, legacy_settings=False):
        super().__init__()
        self.setWindowTitle(f'BMK AI Studio {__version__} · 이미지와 프롬프트 작업실')
        self.location_config=Path(location_config) if location_config else (Path(root).parent/'test-data-location.json' if root is not None else data_location.config_path())
        self.data_switch_ready=False;self.data_reset_ready=False;self._missing_scan_job=None
        self.resize(1500,960)
        self.setMinimumSize(1120,620)
        self.setAcceptDrops(True)
        self.store = Store(root)
        self.sessions=Sessions(self.store.root)
        self.recovery=Sessions(self.store.root/'recovery')
        self.recovery_job=None;self.recovery_versions={};self.recovery_saved={}
        self.restoring_documents=True
        queue=self.store.state('tag_queue') or {}
        self.tag_queue=list(dict.fromkeys(path for path in queue.get('active',[])+queue.get('pending',[]) if isinstance(path,str))) if isinstance(queue,dict) else []
        self.queue_active=[];self.queue_running=False;self.queue_dialog=None
        self._legacy_settings=bool(legacy_settings) and not (bool(data_location.session_directory) or bool(os.environ.get('BMK_STUDIO_DATA','').strip()))
        self.settings = None
        self.path = None
        self.info = None
        self.original = None
        self.current = None
        self.crop_context = None
        self.rotation = 0
        self.box = None
        self.scores = None
        self.jobs = TrackedJobs(self.schedule_workspace_status)
        self.tagger = Tagger()
        self.tag_busy = False
        self.note_id = None
        self.note_extra = {}
        self.note_mode = False
        self.document_index = 0
        self.closed_note_ids = []
        self.note_loaded = None
        self.note_tab_clock = 0
        self.loading = False
        self.history = []
        self.redo_history = []
        self.showing_original = False
        self.operations = []
        self.exported_state = ''
        self.checkpoint_state = ''
        self.source_hash = None
        self.library_items={}
        self.searchable={}
        self.search_extra=SearchExtras(self.store)
        self.removed_paths=self.store.hidden_paths()
        self.removal_history=[]
        self.index_stamps={}
        self.index_retries={}
        self.pending_index=set()
        self.indexing=set()
        self.index_job=None
        self.batch_job=None
        self.watch_job=None
        self.folder=None
        self.load_stamp=None
        self.closing_requested=False;self.closed=False
        appearance=self.store.state('appearance') or {}
        apply_theme(QApplication.instance(),appearance.get('theme','light'),font_size=appearance.get('font_size',FONT_SIZE_DEFAULT))
        self.build()
        self.appearance=appearance
        self.apply_appearance(refresh_notes=False)
        self.restore_note_sort()
        self.refresh_notes()
        self.restore_library()
        self.restore_window_state()
        self.restore_documents()
        self.restoring_documents=False;self.save_documents();self.enforce_note_tab_limit()
        self.recovery_timer=QTimer(self);self.recovery_timer.setInterval(10000);self.recovery_timer.timeout.connect(self.auto_checkpoint);self.recovery_timer.start()
        self.initialize_workspace();self.restore_main_workspace();self.init_note_sync()
        need_tags=self.store.needs_tag_search()
        need_meta=self.store.needs_image_index_meta_backfill()
        if need_tags or need_meta:
            root=self.store.root
            def migrate_search_indexes(job):
                store=Store(root)
                try:
                    tag_count=store.backfill_tag_search() if need_tags else 0
                    meta_count=store.backfill_image_index_meta(batch_size=256,cancelled=job.isInterruptionRequested) if need_meta else 0
                    return (tag_count,meta_count)
                finally:store.db.close()
            def search_indexes_ready(counts):
                if counts[0]:
                    self.search_extra.clear();self.library.refresh_query()
            self.run_discovery('검색 색인 최적화',migrate_search_indexes,search_indexes_ready)
        self.statusBar().showMessage('이미지·폴더를 드롭하거나 Ctrl+O로 시작하세요. 원본 파일은 수정하지 않습니다.')

    def prompt_header(self,label,editor):
        copy=button('',lambda:self.copy_text(editor.toPlainText()));decorate(copy,'copy');ghost(copy)
        copy.setFixedSize(CONTROL,CONTROL);copy.setToolTip(label+' 전체 복사');copy.setAccessibleName(label+' 전체 복사')
        counter=caption(format_prompt_stats(editor.toPlainText()),'muted')
        counter.setToolTip('글자 수 · 주석 제외 태그 수 (작업 칸에서 Ctrl+↑/↓로 가중치 조절)')
        def _sync_header():
            text=editor.toPlainText()
            copy.setEnabled(bool(text))
            counter.setText(format_prompt_stats(text))
        _sync_header()
        editor.textChanged.connect(_sync_header)
        header=bar(caption(label,'field'),None,counter,copy)
        header.counter_label=counter
        return header

    def apply_appearance(self,refresh_notes=True):
        changed=apply_theme(
            QApplication.instance(),
            self.appearance.get('theme','light'),
            font_size=self.appearance.get('font_size',FONT_SIZE_DEFAULT),
        )
        canvas_color = CANVAS_DARK if self.appearance.get('canvas_bg') == 'dark' else CANVAS
        self.viewer.setBackgroundBrush(QColor(canvas_color))
        if changed:
            refresh_highlighting()
            if hasattr(self,'tag_chips_host'):self.render_tags()
            if hasattr(self,'library'):
                if self.library.records.rows:
                    self.library.records.dataChanged.emit(
                        self.library.records.index(0),
                        self.library.records.index(len(self.library.records.rows)-1),
                        [Qt.ItemDataRole.SizeHintRole],
                    )
                self.library.doItemsLayout()
                if getattr(self,'active_workspace',None)=='work':
                    from .workspace import filmstrip_height
                    strip_h=filmstrip_height(self.library,96)
                    self.library.setMinimumHeight(strip_h);self.library.setMaximumHeight(strip_h+10)
                if hasattr(self,'floating_batch_bar') and self.floating_batch_bar.isVisible():
                    self.floating_batch_bar.reposition()
                self.library.viewport().update()
            if hasattr(self,'disk_browser'):
                self.disk_browser.resize_icons()
            if hasattr(self,'viewer') and self.viewer.pixmap_item is None:
                self.viewer.show_placeholder()
        for key,section in getattr(self,'sections',{}).items():section.set_expanded((self.appearance.get('sections') or {}).get(key,section.default))
        if refresh_notes and changed and hasattr(self,'notes'):self.refresh_notes()
        if hasattr(self,'note_tabs') and self.preview_index():self.set_tab_preview(self.preview_index(),True)  # recolor the icon for the theme
        if hasattr(self,'view_mode_badge'):self.update_view_state_badge()
        self.viewer.set_interpolation(self.appearance.get('interpolation','smooth'))
        try:self.viewer.overscroll=max(0,min(50,int(self.appearance.get('overscroll',25))))
        except (ValueError,TypeError):self.viewer.overscroll=25
        self.viewer.update_scroll_margin()
        if hasattr(self,'disk_browser'):
            self.disk_browser.viewer.setBackgroundBrush(self.viewer.backgroundBrush());self.disk_browser.viewer.set_interpolation(self.viewer.interpolation);self.disk_browser.viewer.overscroll=self.viewer.overscroll;self.disk_browser.viewer.update_scroll_margin()
        self.thumbnail_slider.setValue(max(40,min(512,int(self.appearance.get('thumbnail_size',128)))))
        self.crop_snap.setCurrentIndex(max(0,self.crop_snap.findData(self.appearance.get('crop_snap',1))))
        for i,name in enumerate(('image','note','tag','edit','info')):self.tabs.setTabIcon(i,icon(name))
        self.tabs.fit()
        if hasattr(self,'update_header_status_pills'):self.update_header_status_pills()

    def resize_thumbnails(self,size):
        self.library.set_thumbnail_size(96 if getattr(self,'active_workspace',None)=='work' else size);self.thumbnail_label.setText(f'{size}px')
        if hasattr(self,'appearance') and self.appearance.get('thumbnail_size')!=size:
            self.appearance['thumbnail_size']=size;self.store.state('appearance',self.appearance)

    def save_interpolation(self,mode):
        self.appearance['interpolation']=mode;self.store.state('appearance',self.appearance)
        self.statusBar().showMessage('미리보기 보간 설정 저장 · 원본과 내보내기 픽셀은 변경되지 않습니다.',5000)

    def open_settings(self, initial_tab=None):
        from .ui.settings_hub import SettingsHubDialog
        SettingsHubDialog(self, initial_tab=initial_tab).exec()

    def open_command_palette(self):
        from .ui.command_palette import CommandPaletteDialog
        CommandPaletteDialog(self).exec()

    def toggle_quick_look(self):
        """Space 퀵룩: 갤러리 ↔ 큰 미리보기 즉시 토글 (텍스트 입력·크롭 편집 중 비간섭)."""
        if QApplication.activeModalWidget() is not None:
            return False
        if not hasattr(self, 'main_tabs') or self.main_tabs.currentIndex() != 1:
            return False
        if getattr(self.viewer, 'crop_mode', False):
            return False
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)):
            return False
        if isinstance(focus, QComboBox) and focus.isEditable():
            return False
        mode = getattr(self, 'active_workspace', 'browse')
        if mode == 'browse':
            target = None
            selected = self.selection_paths()
            cur = self.library.currentIndex()
            cur_path = cur.data(Qt.ItemDataRole.UserRole) if cur.isValid() else None
            if cur_path and (not selected or cur_path in selected):
                target = cur_path
            elif selected:
                target = selected[0]
            if target and str(self.path) != target:
                if self.safe(lambda: self.load(target)) is not True:
                    return False
            if self.path is None:
                return False
            self.workspace_mode.setCurrentIndex(1)
            self.viewer.setFocus()
            return True
        if mode == 'work':
            self.workspace_mode.setCurrentIndex(0)
            self.library.setFocus()
            return True
        return False

    def eventFilter(self, watched, event):
        if (
            watched is getattr(self, 'viewer', None)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
            and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier) == Qt.KeyboardModifier.NoModifier
            and not event.isAutoRepeat()
            and not getattr(self.viewer, 'crop_mode', False)
        ):
            if self.toggle_quick_look():
                return True
        return super().eventFilter(watched, event)

    def show_toast(self, message, *, action_text='', action_callback=None, duration_ms=4200):
        if hasattr(self, 'toast'):
            self.toast.show_toast(message, action_text=action_text, action_callback=action_callback, duration_ms=duration_ms)

    def update_header_status_pills(self):
        if hasattr(self, 'header_wd_pill'):
            raw = self.model_path.text().strip() if hasattr(self, 'model_path') else ''
            if raw and Path(raw).is_dir():
                self.header_wd_pill.set_state('WD 준비됨', 'ok', f'WD v3 모델 준비됨: {raw} (클릭해 설정 열기)')
            elif raw:
                self.header_wd_pill.set_state('WD 확인', 'warn', f'WD v3 모델 폴더를 찾을 수 없습니다: {raw}')
            else:
                self.header_wd_pill.set_state('WD 미설정', 'idle', 'WD v3 모델 폴더 설정 (클릭)')
        if hasattr(self, 'header_vlm_pill') and hasattr(self, 'vlm_settings'):
            from .vlm import VLM_PROVIDER_METAS, VLM_PROVIDER_SET, is_provider_configured
            from .vlm_secrets import load_vlm_secrets
            pid = self.vlm_settings.get('active_provider', 'gemini')
            meta = VLM_PROVIDER_METAS.get(pid, VLM_PROVIDER_METAS['gemini'])
            secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
            if is_provider_configured(pid, self.vlm_settings, secrets):
                prof = self.vlm_settings.get('profiles', {}).get(pid, {})
                model_id = prof.get('model') or meta['short_label']
                self.header_vlm_pill.set_state(f"{meta['short_label']} 준비됨", 'vlm', f"VLM 백엔드: {meta['short_label']} · {model_id} (클릭해 설정 열기)")
            else:
                self.header_vlm_pill.set_state('VLM 미설정', 'idle', 'VLM 심층 보강 설정 (클릭)')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'toast') and self.toast.isVisible():
            self.toast.reposition()
        show_pills = self.width() >= 1260
        if hasattr(self, 'header_wd_pill'):
            self.header_wd_pill.setVisible(show_pills)
        if hasattr(self, 'header_vlm_pill'):
            self.header_vlm_pill.setVisible(show_pills)

    def cleanup_cache_dialog(self,parent=None):
        if self.jobs:
            self.error('폴더 감시·태깅·색인 등 진행 중인 작업을 마친 뒤 캐시를 정리하세요.');return False
        from .maintenance import estimate_cache_bytes,cleanup_cache_and_temp,format_bytes
        stats=estimate_cache_bytes(self.store.root)
        box=QMessageBox(parent or self);box.setIcon(QMessageBox.Icon.Question);box.setWindowTitle('캐시·임시 데이터 정리')
        box.setText(
            f"현재 캐시 사용량: 약 {format_bytes(stats['total_bytes'])}\n"
            f"- 폴더 탐색 썸네일: {stats['folder_files']}개 ({format_bytes(stats['folder_bytes'])})\n"
            f"- 라이브러리 썸네일(160px): {stats['small_rows']}개 ({format_bytes(stats['small_bytes'])})\n"
            f"- 큰 썸네일(512px): {stats['large_rows']}개 ({format_bytes(stats['large_bytes'])})\n"
            f"- 유사·의미 검색 캐시: 유사 {stats['visual_rows']}개 / 의미 {stats['semantic_rows']}개 ({format_bytes(stats['semantic_bytes'])})\n\n"
            "노트·전역 설정·라이브러리 목록·즐겨찾기·컬렉션·보관 작업·내보낸 이미지·AI 모델은 유지됩니다.\n"
            "라이브러리 썸네일은 화면에 표시될 때 원본에서 자동으로 다시 생성됩니다."
        )
        run_btn=box.addButton('캐시 정리',QMessageBox.ButtonRole.AcceptRole)
        cancel_btn=box.addButton('취소',QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn);box.setEscapeButton(cancel_btn);box.exec()
        if box.clickedButton() is not run_btn:return False
        if self.jobs:
            self.error('진행 중인 백그라운드 작업이 시작되었습니다. 완료 후 다시 시도하세요.');return False
        self.stop_note_sync();self.autosave.stop();self.recovery_timer.stop();self.library.stop_search();self.disk_browser.set_active(False)
        if self.jobs:
            self.library.resume_search()
            if getattr(self,'active_workspace',None)=='disk':self.disk_browser.set_active(True)
            self.recovery_timer.start()
            self.resume_note_sync()
            self.error('진행 중인 백그라운드 작업이 시작되었습니다. 완료 후 다시 시도하세요.');return False
        summary=None
        try:
            self.save_draft();self.save_documents()
            self.store.db.close()
            summary=cleanup_cache_and_temp(self.store.root)
        except Exception as exc:
            self.error('캐시 정리 실패: '+str(exc))
        finally:
            self.store.db=connect_db(self.store.root/'library.sqlite3',wal=True)
            self.library.clear_thumbnail_caches()
            self.disk_browser.icons.clear();self.disk_browser._cache_bytes=0
            self.library.resume_search()
            if getattr(self,'active_workspace',None)=='disk':self.disk_browser.set_active(True)
            self.recovery_timer.start()
            self.resume_note_sync()
        if summary is not None:
            self.statusBar().showMessage(f"캐시·임시 데이터 정리 완료 · 약 {format_bytes(summary['total_bytes'])} 비움" + (' · DB 압축됨' if summary['vacuumed'] else ''),6000)
            return True
        return False

    def reset_data_dialog(self,parent=None):
        if self.jobs:
            self.error('폴더 감시·태깅·색인·다운로드 등 진행 중인 작업을 마친 뒤 초기화하세요.');return False
        dialog=QDialog(parent or self);dialog.setWindowTitle('사용자 데이터 초기화')
        layout=QVBoxLayout(dialog)
        warn=QLabel(
            '사용자 데이터 폴더의 노트·버전 이력·라이브러리 목록·즐겨찾기·컬렉션·보관 작업·전역 설정·썸네일 캐시를 초기화합니다.\n\n'
            '기존 데이터는 영구 삭제하지 않고 데이터 폴더 안의 ".reset-backup-<시각>" 폴더로 안전하게 이동한 뒤 앱을 종료합니다.\n'
            '다음 실행부터 초기 상태로 시작합니다.'
        )
        warn.setWordWrap(True);layout.addWidget(warn)
        keep_exports=QCheckBox('내보낸 이미지 (exports) 유지');keep_exports.setChecked(True)
        keep_models=QCheckBox('다운로드한 AI 모델 (models) 유지');keep_models.setChecked(True)
        keep_wildcards=QCheckBox('와일드카드 (wildcards) 유지');keep_wildcards.setChecked(True)
        for cb in (keep_exports,keep_models,keep_wildcards):layout.addWidget(cb)
        confirm_check=QCheckBox('위 내용을 확인했으며 사용자 데이터를 초기화하고 앱을 종료합니다.')
        layout.addWidget(confirm_check)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        reset_btn=buttons.addButton('초기화 후 종료',QDialogButtonBox.ButtonRole.DestructiveRole)
        reset_btn.setEnabled(False)
        confirm_check.toggled.connect(reset_btn.setEnabled)
        reset_btn.clicked.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        fit_to_screen(dialog,560,340)
        if dialog.exec()!=QDialog.DialogCode.Accepted or not confirm_check.isChecked():return False
        if not self.confirm_image_change():return False
        if self.jobs:
            self.error('진행 중인 백그라운드 작업이 있습니다. 완료 또는 취소 후 다시 시도하세요.');return False
        self.stop_note_sync();self.autosave.stop();self.recovery_timer.stop();self.workspace_timer.stop()
        if hasattr(self,'saved_note_timer'):self.saved_note_timer.stop()
        self.library.stop_search();self.disk_browser.set_active(False)
        if self.jobs:
            self.library.resume_search()
            if getattr(self,'active_workspace',None)=='disk':self.disk_browser.set_active(True)
            self.recovery_timer.start()
            self.resume_note_sync()
            self.error('진행 중인 백그라운드 작업이 있습니다. 완료 또는 취소 후 다시 시도하세요.');return False
        from .maintenance import ResetRollbackError,reset_user_data
        # 예약된 색인 재시도(QTimer.singleShot)와 갤러리 재도색이 백업 이동·완료 팝업 도중 새 DB를 생성하지 않도록 선제 차단합니다.
        prev_lib_db=self.library.database
        self.closing_requested=True;self.index_cancelled=True;self.pending_index.clear()
        self.library.database=None
        if self.library.pages:self.library.pages.database=None
        try:
            self.store.db.close()
            result=reset_user_data(
                self.store.root,
                keep_exports=keep_exports.isChecked(),
                keep_models=keep_models.isChecked(),
                keep_wildcards=keep_wildcards.isChecked(),
            )
        except ResetRollbackError as exc:
            # 부분 이동 롤백까지 실패한 경우 빈 DB를 새로 열지 않고 백업 위치를 안내한 뒤 안전 종료합니다.
            self.data_reset_ready=True
            QMessageBox.critical(parent or self,'사용자 데이터 초기화 중단',str(exc)+'\n\n추가 손상을 막기 위해 앱을 종료합니다.')
            self.close()
            return True
        except Exception as exc:
            self.closing_requested=False;self.index_cancelled=False
            self.library.database=prev_lib_db
            if self.library.pages:self.library.pages.database=prev_lib_db
            self.store.db=connect_db(self.store.root/'library.sqlite3',wal=True)
            self.library.resume_search()
            if getattr(self,'active_workspace',None)=='disk':self.disk_browser.set_active(True)
            self.recovery_timer.start()
            self.resume_note_sync()
            self.error('사용자 데이터 초기화 실패: '+str(exc));return False
        self.data_reset_ready=True
        backup_msg=f"기존 데이터를 다음 폴더로 이동했습니다:\n{result['backup_dir']}\n\n" if result.get('backup_dir') else ''
        QMessageBox.information(parent or self,'사용자 데이터 초기화 완료',backup_msg+'앱을 종료합니다. 다시 실행하면 초기 상태로 시작합니다.')
        self.close()
        return True

    def change_data_directory(self):
        if data_location.session_directory or os.environ.get('BMK_STUDIO_DATA','').strip():return False
        if self.jobs:
            self.error('폴더 감시·태깅·다운로드 등 진행 중인 작업을 마친 뒤 데이터 폴더를 변경하세요.');return False
        self.stop_note_sync()  # no note folder sync may start while the data folder is chosen and copied
        dialog=_lazy('DataDirectoryDialog')(self.store.root,self)
        if dialog.exec()!=QDialog.DialogCode.Accepted:self.resume_note_sync();return False
        if self.jobs:
            self.resume_note_sync();self.error('폴더 선택 중 시작된 백그라운드 작업이 있습니다. 완료 또는 취소 후 다시 변경하세요.');return False
        self.autosave.stop();self.recovery_timer.stop();self.library.stop_search();self.disk_browser.set_active(False)
        success=False
        try:
            self.save_draft();self.save_documents();self.save_window_state();self.save_queue()
            if self.image_dirty() and not self.save_edit_session():return False
            self.store.db.commit()
            result=self.session_operation(lambda:data_location.activate_directory(self.store.root,dialog.target.text(),dialog.mode.currentData(),self.location_config),'사용자 데이터를 확인하고 복사합니다. 완료되면 앱을 종료합니다…')
            if not result:return False
            success=True;self.data_switch_ready=True;self.closing_requested=True
            self.statusBar().showMessage('사용자 데이터 폴더 변경 완료 · 다음 실행부터 '+result['directory'])
            QTimer.singleShot(0,self.close);return True
        finally:
            if not success:
                self.recovery_timer.start();self.library.resume_search();self.disk_browser.set_active(self.workspace_mode.currentData()=='disk')
                self.autosave.start();self.resume_note_sync()

    def build(self):
        host = QWidget()
        outer = QVBoxLayout(host)
        outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        brand_wrap = QWidget()
        brand_row = QHBoxLayout(brand_wrap);brand_row.setContentsMargins(0,0,8,0);brand_row.setSpacing(8)
        brand_mark = QLabel('B');brand_mark.setObjectName('brandMark');brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel('BMK AI Studio');title.setObjectName('brand')
        brand_row.addWidget(brand_mark);brand_row.addWidget(title)
        self.workspace_mode=QComboBox();self.workspace_mode.addItem('탐색 · 갤러리','browse');self.workspace_mode.addItem('작업 · 미리보기','work');self.workspace_mode.addItem('폴더 탐색','disk')
        self.workspace_mode.setAccessibleName('화면 모드');self.workspace_mode.currentIndexChanged.connect(self.switch_workspace)
        self.header_wd_pill=StatusPill('WD 미설정','idle',clickable=True)
        self.header_wd_pill.clicked.connect(lambda:self.open_settings('tagging'))
        self.header_vlm_pill=StatusPill('VLM 미설정','idle',clickable=True)
        self.header_vlm_pill.clicked.connect(lambda:self.open_settings('vlm'))
        self.palette_button=button('',self.open_command_palette);decorate(self.palette_button,'search');ghost(self.palette_button);self.palette_button.setFixedSize(CONTROL,CONTROL)
        self.palette_button.setToolTip('명령 팔레트 · Ctrl+K');self.palette_button.setAccessibleName('명령 팔레트')
        self.settings_button=button('',self.open_settings);decorate(self.settings_button,'settings');ghost(self.settings_button);self.settings_button.setFixedSize(CONTROL,CONTROL)
        self.settings_button.setToolTip('설정 · 테마 / AI 모델 / VLM / 내보내기');self.settings_button.setAccessibleName('전역 설정')
        # One header row: brand(index 0), main navigation (inserted at index 1 by build_main_tabs), actions, AI status pills, settings.
        header=QFrame();header.setObjectName('header');self.header_layout=QHBoxLayout(header);self.header_layout.setContentsMargins(12,8,12,8);self.header_layout.setSpacing(8)
        self.header_layout.addWidget(brand_wrap);self.header_layout.addWidget(self.workspace_mode);self.header_layout.addStretch(1)
        self.image_actions=[]
        for text,fn,name,tip,primary in (
            ('이미지 추가',self.open_file,'image','Ctrl+O',True),
            ('폴더 추가',self.open_folder,'folder','',False),
            ('붙여넣기',self.paste,'paste','클립보드 이미지 붙여넣기 · Ctrl+Shift+V',False),
            ('작업 폴더',lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root))),'external','사용자 데이터 폴더 열기 · 내보내기 기본 위치',False),
        ):
            item=button(text,fn,primary)
            if not primary and name in ('paste','external'): ghost(item,True)
            decorate(item,name);item.setToolTip(tip);self.header_layout.addWidget(item)
            if name!='external':self.image_actions.append(item)
        self.header_layout.addWidget(self.header_wd_pill)
        self.header_layout.addWidget(self.header_vlm_pill)
        self.header_layout.addWidget(self.palette_button)
        self.header_layout.addWidget(self.settings_button);outer.addWidget(header)
        body_host = QWidget();body_outer = QVBoxLayout(body_host);body_outer.setContentsMargins(10,8,10,6);body_outer.setSpacing(8)
        outer.addWidget(body_host,1)
        splitter = QSplitter();self.main_splitter=splitter
        body_outer.addWidget(splitter,1)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0,8,8,0)
        self.search = QLineEdit(); self.search.setPlaceholderText('파일명·메타·작업·추정 태그 검색')
        self.search.textChanged.connect(self.search_changed)
        self.build_browser_controls(ll)
        self.library = LibraryView(self.store.root/'library.sqlite3',self); self.library.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.library.setIconSize(QSize(64,64));self.library.setUniformItemSizes(True)
        self.floating_batch_bar = FloatingBatchBar(self, self.library)
        self.library.floating_batch_bar = self.floating_batch_bar
        self.library.itemClicked.connect(lambda item:self.safe(lambda:self.load(item.data(Qt.ItemDataRole.UserRole))))
        self.library.removeRequested.connect(lambda path:self.remove_library_paths([path]))
        self.library.doubleClicked.connect(lambda index:self.workspace_mode.setCurrentIndex(1))
        self.thumbnail_label=caption('64px');self.thumbnail_slider=QSlider(Qt.Orientation.Horizontal);self.thumbnail_slider.setFixedWidth(90)
        self.thumbnail_slider.setRange(40,512);self.thumbnail_slider.setValue(64);self.thumbnail_slider.setAccessibleName('갤러리 썸네일 크기');self.thumbnail_slider.setToolTip('갤러리 썸네일 크기 · Ctrl+휠')
        self.thumbnail_slider.valueChanged.connect(self.resize_thumbnails)
        manage=self.add_section(ll,'manage','목록 관리')
        manage.add(button('선택 항목을 목록에서 제거',self.remove_library_selection))
        self.restore_removed_button=button('목록 제거 되돌리기',self.undo_library_removal);self.restore_removed_button.setEnabled(False);manage.add(self.restore_removed_button)
        self.clean_missing_button=button('원본 없는 항목 정리…',self.clean_missing_library_items);manage.add(self.clean_missing_button)
        self.watch_toggle=QCheckBox('열어 둔 폴더의 새 이미지 자동 수집')
        self.watch_toggle.toggled.connect(self.toggle_watch);manage.add(self.watch_toggle)
        self.library_status=caption('폴더를 열면 감시를 켤 수 있습니다.');self.library_status.setWordWrap(True);manage.add(self.library_status);ll.addStretch(1)
        self.library.searching.connect(lambda active:self.library_status.setText('디스크 검색 중…' if active else f'{self.library.proxy.rowCount()} / {self.library.count()}개 이미지'))
        self.note_browser=CardFrame(variant='default',margins=(8,8,8,8),spacing=6);self.note_browser.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding);nl=self.note_browser.body_layout
        self.note_sort=QComboBox();self.note_sort.addItem('최근 수정','updated');self.note_sort.addItem('이름순','name');self.note_sort.addItem('이름 역순','name_desc')
        self.note_sort.setToolTip('노트 목록 정렬 순서');self.note_sort.setAccessibleName('노트 정렬')
        self.note_sort.currentIndexChanged.connect(self.change_note_sort)
        nl.addWidget(bar(caption('프롬프트 노트','cardTitle'),None,self.note_sort))
        self.note_search=QLineEdit();self.note_search.setPlaceholderText('노트 검색 (공백으로 다중 단어)');self.note_search.textChanged.connect(self.refresh_notes)
        self.new_note_button=button('새 노트',self.new_note,True);self.new_note_button.setToolTip('새 노트 · Ctrl+N');nl.addWidget(bar((self.note_search,1),self.new_note_button))
        self.notes = NoteTreeWidget();self.notes.setHeaderHidden(True); self.notes.itemClicked.connect(self.open_note); self.notes.itemActivated.connect(self.keep_note)
        self.notes.notesDropped.connect(self.move_tree_notes);self.notes.folderDropped.connect(self.drop_tree_folder)
        nl.addWidget(self.notes,2)
        # Arrow keys browse like clicks; a short delay skips the notes passed while a key is held down.
        self.notes.installEventFilter(self);self.note_preview_timer=QTimer(self);self.note_preview_timer.setSingleShot(True);self.note_preview_timer.setInterval(80);self.note_preview_timer.timeout.connect(self.preview_tree_current)
        self.notes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.notes.customContextMenuRequested.connect(self.note_tree_context_menu)
        self.notes.itemCollapsed.connect(self.save_note_tree);self.notes.itemExpanded.connect(self.save_note_tree)
        self.rename_note_action=QAction('이름 바꾸기…',self.notes);self.rename_note_action.setShortcut(QKeySequence('F2'));self.rename_note_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.rename_note_action.triggered.connect(lambda:self.rename_tree_note());self.notes.addAction(self.rename_note_action)
        # Column 1 carries the note count per folder; icons distinguish folders from documents.
        self.notes.setColumnCount(2);self.notes.setIconSize(QSize(16,16));self.notes.header().setStretchLastSection(False)
        self.notes.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);self.notes.header().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.show_archived=QCheckBox('보관함 보기');self.show_archived.toggled.connect(self.refresh_notes)
        self.note_import=QPushButton('가져오기');imports=QMenu(self.note_import);imports.addAction('노트 파일 가져오기…',self.import_notes);imports.addAction('노트 폴더 가져오기…',self.import_note_folder);self.note_import.setMenu(imports)
        nl.addWidget(bar(self.show_archived,None,self.note_import));self.build_note_sync(nl)
        self.notes.setMinimumHeight(150)
        sidebar=QScrollArea();sidebar.setWidgetResizable(True);sidebar.setWidget(left);self.sidebar=sidebar;splitter.addWidget(sidebar)
        # Wide enough for the widest row plus the vertical bar, so opening a section never brings a horizontal bar.
        sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);sidebar.setMinimumWidth(SIDEBAR_WIDTH)
        center_host=QWidget();center_layout=QVBoxLayout(center_host);center_layout.setContentsMargins(4,0,4,0)
        self.selection_label=caption('선택 0개');self.browser_count=QLabel('0개')
        self.selection_actions=button('선택 작업',self.selection_menu)
        self.sort_order=QComboBox()
        for label,key in (
            ('추가 순서','added'),
            ('파일명 ↑','name_asc'),
            ('파일명 ↓','name_desc'),
            ('수정일 ↓','mtime_desc'),
            ('수정일 ↑','mtime_asc'),
            ('생성일 ↓','created_desc'),
            ('생성일 ↑','created_asc'),
            ('별점 높은순','rating_desc'),
            ('해상도 큰순','pixels_desc'),
        ):
            self.sort_order.addItem(label,key)
        self.sort_order.setToolTip('라이브러리 정렬')
        self.sort_order.currentIndexChanged.connect(self.apply_library_sort)
        self.pin_button=button('A 고정',self.pin_compare);self.pin_button.setCheckable(True);self.pin_button.setToolTip('현재 이미지를 비교 기준 A로 고정')
        self.compare_button=button('A/B 비교',self.compare_selection)
        self._last_pane_widths = list(PANES)
        def _toggle_side_pane(pane_idx: int, widget: QWidget, on: bool):
            sizes = self.main_splitter.sizes()
            if not on and len(sizes) == 3 and sizes[pane_idx] > 0:
                self._last_pane_widths[pane_idx] = sizes[pane_idx]
            widget.setVisible(on)
            if on:
                cur_sizes = self.main_splitter.sizes()
                if len(cur_sizes) == 3 and cur_sizes[pane_idx] <= 0:
                    target_w = max(SIDEBAR_WIDTH if pane_idx == 0 else 360, self._last_pane_widths[pane_idx])
                    center_w = max(240, cur_sizes[1] - target_w)
                    cur_sizes[pane_idx] = target_w
                    cur_sizes[1] = center_w
                    self.main_splitter.setSizes(cur_sizes)
        self.sidebar_toggle=QPushButton();self.sidebar_toggle.setCheckable(True);self.sidebar_toggle.setChecked(True);ghost(self.sidebar_toggle);decorate(self.sidebar_toggle,'sidebar-left');self.sidebar_toggle.setFixedSize(CONTROL,CONTROL)
        self.sidebar_toggle.setToolTip('좌측 필터 패널 표시 / 숨기기 · Ctrl+B');self.sidebar_toggle.setAccessibleName('필터 패널')
        self.sidebar_toggle.toggled.connect(lambda on:_toggle_side_pane(0,self.sidebar,on))
        self.inspector_toggle=QPushButton();self.inspector_toggle.setCheckable(True);self.inspector_toggle.setChecked(True);ghost(self.inspector_toggle);decorate(self.inspector_toggle,'sidebar-right');self.inspector_toggle.setFixedSize(CONTROL,CONTROL)
        self.inspector_toggle.setToolTip('우측 정보 패널 표시 / 숨기기 · Ctrl+I');self.inspector_toggle.setAccessibleName('정보 패널')
        self.inspector_toggle.toggled.connect(lambda on:_toggle_side_pane(2,self.tabs,on))
        # Toolbar: sidebar toggle, view-mode tabs (inserted by build_main_tabs), then actions.
        self.gallery_toolbar=bar(self.sidebar_toggle,None,self.selection_actions,self.pin_button,self.compare_button,self.inspector_toggle)
        self.gallery_footer=bar(self.browser_count,self.selection_label,None,self.sort_order,self.thumbnail_label,self.thumbnail_slider)
        center_layout.addWidget(self.gallery_toolbar)
        center = QWidget();self.preview_panel=center;cl=QVBoxLayout(center);cl.setContentsMargins(0,0,0,0)
        # One line: name and size keep their width first, the folder takes the rest and is shortened in the middle.
        self.file_label=ElidedLabel('이미지를 여기에 놓으세요',keep=220);self.file_folder=ElidedLabel('',role='muted')
        self.view_mode_badge=QPushButton('');self.view_mode_badge.setCursor(Qt.CursorShape.PointingHandCursor);self.view_mode_badge.clicked.connect(self.toggle_original_view);self.view_mode_badge.hide()
        cl.addWidget(bar(self.file_label,(self.file_folder,1),self.view_mode_badge))
        self.viewer=Viewer(); self.viewer.cropChanged.connect(self.set_box); self.viewer.installEventFilter(self); cl.addWidget(self.viewer,1)
        self.zoom_label=caption('—');self.zoom_label.setMinimumWidth(44);self.zoom_label.setToolTip('현재 확대율')
        self.viewer.zoomChanged.connect(lambda z:self.zoom_label.setText(f'{z*100:.0f}%' if z>0 else '—'))
        self.viewer.interpolationChanged.connect(self.save_interpolation)
        fit=button('',self.viewer.fit);decorate(fit,'fit')
        self.undo_button=button('',self.undo);decorate(self.undo_button,'undo');self.undo_button.setEnabled(False)
        self.redo_button=button('',self.redo);decorate(self.redo_button,'redo');self.redo_button.setEnabled(False)
        for item,label,tip in ((fit,'화면 맞춤','화면 맞춤 · Ctrl+0 / 0'),(self.undo_button,'실행 취소','실행 취소 · Ctrl+Z'),(self.redo_button,'다시 실행','다시 실행 · Ctrl+Shift+Z / Ctrl+Y')):ghost(item);item.setFixedSize(CONTROL,CONTROL);item.setToolTip(tip);item.setAccessibleName(label)
        self.viewer_more=QPushButton('더 보기');self.viewer_more.setToolTip('보기 / 복사 / 보관');self.viewer_more.setMenu(self.viewer_menu(self.viewer_more))
        actual=ghost(button('1:1',self.viewer.actual_size));actual.setToolTip('실제 크기 (100%) · 1');actual.setAccessibleName('실제 크기 (100%)')
        cl.addWidget(bar(fit,actual,self.zoom_label,None,self.undo_button,self.redo_button,self.viewer_more,button('작업본 내보내기',self.export_image,True)))
        center_layout.addWidget(center,1);center_layout.addWidget(self.library,1);center_layout.addWidget(self.gallery_footer)
        # Save and job state live in the status bar; the job segment opens the job list.
        self.save_status=caption('텍스트 저장됨');self.statusBar().addPermanentWidget(self.save_status)
        self.jobs_status=QPushButton('작업 대기');ghost(self.jobs_status);self.jobs_status.setToolTip('진행 중인 작업 목록 열기');self.jobs_status.clicked.connect(lambda:JobCenter(self).exec())
        self.statusBar().addPermanentWidget(self.jobs_status)
        splitter.addWidget(center_host)
        self.tabs=AdaptiveTabWidget(); splitter.addWidget(self.tabs)
        splitter.setSizes(list(PANES))
        original_page=QWidget(); ol=QVBoxLayout(original_page); ol.setSpacing(8)
        orig_meta_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=6)
        self.source=caption('원본 메타데이터'); self.source.setWordWrap(True); orig_meta_card.add(self.source)
        # 인스펙터 1클릭 즐겨찾기·별점·소속 컬렉션 표시/해제 바
        self.inspector_organize=QWidget();iol=QVBoxLayout(self.inspector_organize);iol.setContentsMargins(0,0,0,0);iol.setSpacing(5)
        self.inspector_fav_btn=QPushButton('☆ 즐겨찾기');self.inspector_fav_btn.setCheckable(True);ghost(self.inspector_fav_btn,True)
        self.inspector_fav_btn.setToolTip('현재 이미지 즐겨찾기 토글');self.inspector_fav_btn.clicked.connect(self.toggle_current_favorite)
        self.inspector_star_buttons=[]
        star_row=QHBoxLayout();star_row.setContentsMargins(0,0,0,0);star_row.setSpacing(2);star_row.addWidget(self.inspector_fav_btn)
        for n in range(1,6):
            sb=QPushButton('☆');sb.setCheckable(True);ghost(sb);sb.setFixedSize(28,CONTROL)
            sb.setToolTip(f'개인 별점 ★{n} (다시 클릭 시 해제)');sb.setAccessibleName(f'별점 {n}점')
            sb.clicked.connect(lambda checked=False,stars=n:self.rate_current_image(stars))
            self.inspector_star_buttons.append(sb);star_row.addWidget(sb)
        star_row.addStretch(1);iol.addLayout(star_row)
        self.inspector_collections=ChipRow('소속 컬렉션 없음');iol.addWidget(self.inspector_collections)
        orig_meta_card.add(self.inspector_organize)
        ol.addWidget(orig_meta_card)
        orig_prompt_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=6);orig_prompt_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding)
        self.positive=PromptEdit(); self.positive.setReadOnly(True); self.positive.setPlaceholderText('파일에 저장된 프롬프트')
        self.negative=PromptEdit(); self.negative.setReadOnly(True); self.negative.setPlaceholderText('파일에 저장된 네거티브')
        orig_prompt_card.body_layout.addWidget(self.prompt_header('프롬프트',self.positive));orig_prompt_card.body_layout.addWidget(self.positive,3)
        orig_prompt_card.body_layout.addWidget(self.prompt_header('네거티브',self.negative));orig_prompt_card.body_layout.addWidget(self.negative,2)
        ol.addWidget(orig_prompt_card,1)
        orig_actions_card=CardFrame(variant='subtle',margins=(8,6,8,6),spacing=6)
        orig_actions_card.add(row(button('프롬프트 복사',lambda:self.copy_text(self.positive.toPlainText())),button('작업으로 가져오기',self.use_original,True)))
        orig_actions_card.add(button('노트에 저장…',self.save_image_to_note))
        ol.addWidget(orig_actions_card)
        self.tabs.addTab(original_page,'원본')
        work=QWidget();self.image_work_layout=QVBoxLayout(work);self.prompt_editor=QWidget();self.image_work_layout.addWidget(self.prompt_editor);wl=QVBoxLayout(self.prompt_editor)
        wl.setContentsMargins(0,0,0,0);wl.setSpacing(8)  # the tab page (or the note page) already supplies the margin
        self.note_tabs=QTabBar();self.note_tabs.setExpanding(False);self.note_tabs.setTabsClosable(True)
        self.note_tabs.addTab('이미지 작업');self.note_tabs.setTabData(0,{'id':None,'image':True})
        self.note_tabs.setTabButton(0,QTabBar.ButtonPosition.RightSide,None)
        self.note_tabs.currentChanged.connect(self.activate_document);self.note_tabs.tabCloseRequested.connect(self.close_document)
        self.note_tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.note_tabs.customContextMenuRequested.connect(self.note_tab_context_menu)
        self.note_tabs.setMovable(True);self.note_tabs.tabMoved.connect(self.note_tab_moved);self.note_tabs.installEventFilter(self)
        self.note_tabs.tabBarDoubleClicked.connect(self.promote_preview)
        wl.addWidget(self.note_tabs)
        self.note_title=QLineEdit(); self.note_title.setPlaceholderText('프로젝트 / 캐릭터 / 노트 이름')
        # An editable combo only shows a placeholder that is set on its line edit.
        self.note_category=QComboBox();self.note_category.setEditable(True);self.note_category.lineEdit().setPlaceholderText('예: 캐릭터/의상')
        self.note_heading=CardFrame(variant='default',margins=(10,8,10,8),spacing=6)
        heading_host=QWidget();heading=QGridLayout(heading_host);heading.setContentsMargins(0,0,0,0);heading.setHorizontalSpacing(8);heading.setVerticalSpacing(4)
        heading.addWidget(caption('제목','field'),0,0);heading.addWidget(caption('분류 (폴더)','field'),0,1);heading.addWidget(self.note_title,1,0);heading.addWidget(self.note_category,1,1)
        heading.setColumnStretch(0,3);heading.setColumnStretch(1,2);self.note_heading.add(heading_host);wl.addWidget(self.note_heading)
        self.draft=PromptEdit(); self.draft.setPlaceholderText('다음 생성에 사용할 프롬프트');self.work_prompt_header=self.prompt_header('작업 프롬프트',self.draft)
        self.draft_negative=PromptEdit(); self.draft_negative.setPlaceholderText('작업 네거티브');self.work_negative_header=self.prompt_header('작업 네거티브',self.draft_negative)
        self.memo=QPlainTextEdit(); self.memo.setProperty('well',True); self.memo.setPlaceholderText('설정·서비스·작업 메모')
        self.find_bar=NoteFindReplaceBar([self.draft,self.draft_negative,self.memo],on_status=lambda msg:self.statusBar().showMessage(msg,4000))
        wl.addWidget(self.find_bar)
        work_editor_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=6);work_editor_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding)
        work_editor_card.body_layout.addWidget(self.work_prompt_header); work_editor_card.body_layout.addWidget(self.draft,4)
        work_editor_card.body_layout.addWidget(self.work_negative_header); work_editor_card.body_layout.addWidget(self.draft_negative,2)
        wl.addWidget(work_editor_card,6)
        # Read-only LoRA line, shown only for a note that keeps LoRA settings; same order as the ComfyUI notes node.
        self.lora_box=CardFrame(variant='subtle',margins=(10,8,10,8),spacing=5);ll=self.lora_box.body_layout
        self.lora_view=PromptEdit();self.lora_view.setReadOnly(True);self.lora_view.setMaximumHeight(68);self.lora_view.setPlaceholderText('사용 중인 LoRA가 없습니다')
        self.lora_view.setToolTip('ComfyUI 노트 노드가 복사하는 LoRA 텍스트입니다. 더블클릭하거나 편집 버튼을 누르면 LoRA 목록을 바로 수정합니다.')
        self.lora_view.viewport().installEventFilter(self)
        # wordWrap=True는 QScrollArea에서 heightForWidth()를 유발해 모든 QPlainTextEdit을 192px로 팽창시키므로 1줄 + 툴팁으로 유지합니다.
        self.lora_off=caption('');self.lora_off.setWordWrap(False);self.lora_off.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        lora_copy=button('',lambda:self.copy_text(self.lora_view.toPlainText()));decorate(lora_copy,'copy');ghost(lora_copy)
        lora_copy.setFixedSize(CONTROL,CONTROL);lora_copy.setToolTip('LoRA 전체 복사');lora_copy.setAccessibleName('LoRA 전체 복사')
        lora_copy.setEnabled(bool(self.lora_view.toPlainText()))
        self.lora_view.textChanged.connect(lambda:lora_copy.setEnabled(bool(self.lora_view.toPlainText())))
        self.lora_edit_button=ghost(button('편집',lambda:self.edit_note_fields(0)),True)
        self.lora_edit_button.setToolTip('LoRA 목록 바로 편집 (더블클릭으로도 열기)')
        ll.addWidget(bar(caption('LoRA','cardTitle'),None,self.lora_edit_button,lora_copy));ll.addWidget(self.lora_view);ll.addWidget(self.lora_off)
        self.lora_box.hide();wl.addWidget(self.lora_box)
        memo_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=5);memo_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding)
        memo_card.body_layout.addWidget(caption('메모','field')); memo_card.body_layout.addWidget(self.memo,1)
        self.memo.setMinimumHeight(64)
        wl.addWidget(memo_card,2)
        self.conversion=QComboBox(); self.conversion.addItems(BMKPromptSyntaxConverter.MODES);self.conversion.setMinimumContentsLength(10);self.conversion.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        # Prompt tools act on the text above; document actions sit below with the primary save on the right.
        # Conversion stays one click; the other prompt tools share a menu, so the row is one line at any panel width.
        self.prompt_tools=QPushButton('도구');tools=QMenu(self.prompt_tools);tools.setToolTipsVisible(True);self.prompt_tools.setMenu(tools)
        for label,fn,tip in (('본문 찾기 / 바꾸기…',lambda:self.open_find_replace(True),'Ctrl+F / Ctrl+H'),
                             ('LoRA 추가 / 편집…',lambda:self.edit_note_fields(0),'현재 노트의 LoRA 목록 편집'),
                             ('와일드카드 편집 / 확장…',self.expand_work_wildcards,''),('조각 보관함 · 기존 노트에서 가져오기…',self.prompt_snippets,''),
                             ('중복 태그 정리',self.dedupe,'가중치 문법이 없는 평문 태그에만 적용')):tools.addAction(label,fn).setToolTip(tip)
        work_footer_card=CardFrame(variant='subtle',margins=(8,7,8,7),spacing=6)
        work_footer_card.add(bar(self.conversion,button('문법 변환',self.convert),None,self.prompt_tools))
        self.note_save_button=button('노트 저장',self.save_note,True)
        self.note_history_button=button('버전 이력',self.note_history);self.note_history_button.setToolTip('버전 이력 / 복원')
        self.note_archive_button=button('보관',self.archive_current_note)  # show_archive_action names what the click does
        self.note_more=QPushButton('더 보기');more=QMenu(self.note_more);more.addAction('JSON 내보내기',self.export_note);more.addAction('BMK 추가 필드',self.edit_note_fields);more.addAction('전체 JSON 편집',self.edit_note_json);self.note_more.setMenu(more)
        self.image_note_save=button('노트에 저장…',self.save_image_to_note)
        self.note_actions=bar(self.image_note_save,None,self.note_history_button,self.note_archive_button,self.note_more,self.note_save_button);work_footer_card.add(self.note_actions)
        wl.addWidget(work_footer_card)
        self.note_only_controls=[self.note_tabs,self.note_heading,self.note_title,self.note_category,self.note_save_button,self.note_history_button,self.note_archive_button,self.note_more]
        self.tabs.addTab(work,'작업 프롬프트')
        self.tabs.addTab(self.build_tagging_tab(),'태깅')
        edit=QWidget(); edit_layout=QVBoxLayout(edit); edit_layout.setSpacing(8)
        # The five tools are all in view as one segmented row instead of behind a drop-down.
        self.edit_tool=QTabBar();self.edit_tool.setObjectName('segment');self.edit_tool.setProperty('tight',True);self.edit_tool.setDrawBase(False);self.edit_tool.setUsesScrollButtons(False);self.edit_tool.setElideMode(Qt.TextElideMode.ElideRight)
        for name in ('크롭','크기 / 회전','스티치','톤 복원','고급 색상'):self.edit_tool.addTab(name)
        edit_layout.addWidget(self.edit_tool);self.edit_pages=QStackedWidget();edit_layout.addWidget(self.edit_pages,1)
        crop_page=QWidget();el=QVBoxLayout(crop_page);el.setSpacing(8);self.edit_pages.addWidget(crop_page)
        crop_mode_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=7)
        self.crop_toggle=QCheckBox('크롭 영역 편집 (드래그 / 크기 조절)');self.crop_toggle.toggled.connect(self.toggle_crop)
        self.crop_info=QLabel('영역 내부: 이동 · 모서리/변: 크기 조절');self.crop_info.setProperty('role','summary');self.crop_info.setWordWrap(True)
        crop_mode_card.add(self.crop_toggle,self.crop_info)
        # 비율 필 그리드 (기존 self.ratio QComboBox 파사드와 양방향 동기화 · 배타적 그룹으로 재클릭 해제 방지)
        ratio_items=['자유','1:1','2:3','3:2','3:4','4:3','9:16','16:9']
        self.ratio=QComboBox();self.ratio.addItems(ratio_items);self.ratio.currentTextChanged.connect(self.set_ratio);self.ratio.hide()
        self._ratio_pills={};self._ratio_group=QButtonGroup(crop_mode_card);self._ratio_group.setExclusive(True)
        ratio_grid_host=QWidget();ratio_grid=QGridLayout(ratio_grid_host);ratio_grid.setContentsMargins(0,0,0,0);ratio_grid.setSpacing(5)
        for idx,r_label in enumerate(ratio_items):
            pbtn=QPushButton(r_label);pbtn.setCheckable(True);pbtn.setProperty('pillToggle','true');pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._ratio_group.addButton(pbtn,idx)
            pbtn.clicked.connect(lambda _chk=False,val=r_label:self.ratio.setCurrentText(val))
            self._ratio_pills[r_label]=pbtn
            ratio_grid.addWidget(pbtn,idx//4,idx%4)
        def _sync_ratio_pills(text):
            btn=self._ratio_pills.get(text)
            if btn is not None:
                self._ratio_group.blockSignals(True)
                btn.setChecked(True)
                self._ratio_group.blockSignals(False)
        self.ratio.currentTextChanged.connect(_sync_ratio_pills);_sync_ratio_pills(self.ratio.currentText())
        self.ratio_swap_button=button('가로/세로',self.swap_crop_ratio);self.ratio_swap_button.setToolTip('선택한 비율의 가로·세로를 맞바꿉니다 (예: 2:3 ↔ 3:2)')
        self.crop_center_button=button('중앙 정렬',self.center_crop_box);self.crop_center_button.setToolTip('현재 크롭 영역을 이미지 정중앙으로 이동합니다')
        crop_mode_card.add(bar(caption('비율 프리셋','field'),None,self.ratio_swap_button),ratio_grid_host)
        self.crop_snap=QComboBox()
        for value in (1,8,16,32,64):self.crop_snap.addItem('끄기 · 1 px' if value==1 else f'{value} px',value)
        self.crop_snap.currentIndexChanged.connect(self.change_crop_snap)
        crop_mode_card.add(bar(caption('스냅','muted'),(self.crop_snap,1)))
        crop_mode_card.add(flow(self.crop_center_button,button('새 영역',self.new_crop_selection),button('90° 회전',self.rotate)))
        el.addWidget(crop_mode_card)
        coords_card=CardFrame(variant='accent',margins=(10,9,10,9),spacing=8)
        coords_card.add(caption('좌표 · 크기 (px)','cardTitle'))
        self.coords=[];box=QWidget();grid=QGridLayout(box);grid.setContentsMargins(0,0,0,0);grid.setHorizontalSpacing(8);grid.setVerticalSpacing(6)
        for n,name in enumerate(('X','Y','너비','높이')):
            spin=QSpinBox();spin.setRange(0,100000);spin.setMinimumWidth(64);spin.setKeyboardTracking(False);spin.valueChanged.connect(self.coords_changed);spin.setAccessibleName(name);self.coords.append(spin)
            grid.addWidget(caption(name,'muted'),n//2,n%2*2);grid.addWidget(spin,n//2,n%2*2+1)
        grid.setColumnStretch(1,1);grid.setColumnStretch(3,1);coords_card.add(box,button('크롭 적용',self.apply_crop,True))
        el.addWidget(coords_card)
        hint_card=CardFrame(variant='subtle',margins=(10,8,10,8),spacing=4)
        hint=caption('바깥/Shift+드래그: 새 영역 · Alt: 스냅 해제\n휠: 확대 · Space+드래그/가운데 버튼: 화면 이동\n방향키: 스냅 단위 이동 · Esc: 현재 드래그 취소','micro');hint.setWordWrap(True)
        hint_card.add(hint);el.addWidget(hint_card)
        el.addStretch()
        resize_page=QWidget();el=QVBoxLayout(resize_page);el.setSpacing(8);self.edit_pages.addWidget(resize_page)
        rot_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=7)
        rot_card.add(caption('회전 · 반전','cardTitle'))
        resize_note=caption('작업본을 회전하거나 좌우·상하로 반전합니다.');resize_note.setWordWrap(True);rot_card.add(resize_note)
        rot_card.add(flow(button('반시계 90°',lambda:self.rotate(-90)),button('시계 90°',lambda:self.rotate(90)),button('180° 회전',lambda:self.rotate(180))))
        rot_card.add(row(button('좌우 반전',lambda:self.flip('horizontal')),button('상하 반전',lambda:self.flip('vertical'))))
        el.addWidget(rot_card)
        size_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=7)
        size_card.add(caption('출력 규격 · 초기화','cardTitle'))
        size_card.add(button('출력 규격 / 리사이즈',self.resize_current,True))
        self.reset_edits_button=button('편집 초기화 (원본으로)',self.reset_edits);self.reset_edits_button.setProperty('danger',True);self.reset_edits_button.setEnabled(False)
        size_card.add(self.reset_edits_button)
        el.addWidget(size_card)
        el.addStretch()
        stitch_page=QWidget();el=QVBoxLayout(stitch_page);el.setSpacing(8);self.edit_pages.addWidget(stitch_page)
        stitch_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=8)
        stitch_card.add(caption('부분 수정 스티치 (크롭 → 외부 수정 → 합성)','cardTitle'))
        self.feather=QSpinBox();self.feather.setRange(0,512);self.feather.setValue(24)
        stitch_card.add(row(caption('경계 부드러움 (px)','muted'),self.feather))
        stitch_card.add(button('스티치 마스크 그리기',self.edit_stitch_mask))
        stitch_card.add(button('외부 수정본 불러와 합성',self.stitch,True))
        stitch_card.add(button('저장된 크롭 작업 다시 열기',self.open_crop_record))
        el.addWidget(stitch_card)
        el.addStretch()
        tone_page=QWidget();el=QVBoxLayout(tone_page);el.setSpacing(8);self.edit_pages.addWidget(tone_page)
        tone_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=8)
        tone_card.add(caption('TONE RESTORE · 기준 이미지 톤 복원','cardTitle'))
        tone_note=caption('구도가 대응하는 기준 이미지의 색감과 명암을 작업본에 반영합니다.');tone_note.setWordWrap(True);tone_card.add(tone_note)
        self.tone_backend=QComboBox();self.tone_backend.addItem('CPU · 기본','cpu');self.tone_backend.addItem('CUDA GPU','cuda');tone_card.add(bar(caption('연산 장치','muted'),(self.tone_backend,1)))
        self.reference=QLineEdit();self.reference.setPlaceholderText('색·명암 기준 이미지');tone_card.add(bar((self.reference,1),button('찾기',self.choose_reference)))
        self.strength=QDoubleSpinBox();self.strength.setRange(0,2);self.strength.setValue(.8);self.strength.setSingleStep(.1)
        self.levels=QSpinBox();self.levels.setRange(1,10);self.levels.setValue(5)
        tone_card.add(row(caption('강도','muted'),self.strength,caption('단계','muted'),self.levels))
        self.luminance=QCheckBox('명암만 복원 (대상 색차 유지)');tone_card.add(self.luminance)
        tone_card.add(flow(button('톤 미리보기 / 비교',self.preview_tone),button('톤 복원 적용',self.restore_tone,True)))
        el.addWidget(tone_card);el.addStretch()
        color_page=QWidget();el=QVBoxLayout(color_page);el.setSpacing(8);self.edit_pages.addWidget(color_page)
        color_card=CardFrame(variant='default',margins=(10,9,10,9),spacing=8)
        color_card.add(caption('고급 색상 정규화 (ICC / HDR)','cardTitle'))
        color_note=caption('원본의 색상 프로필 및 HDR 정보를 해석해 별도 sRGB 작업본으로 변환합니다.');color_note.setWordWrap(True);color_card.add(color_note)
        color_card.add(button('ICC / HDR 원본 색상 정규화',self.normalize_color,True))
        el.addWidget(color_card);el.addStretch()
        for index in range(self.edit_pages.count()):self.edit_pages.widget(index).layout().setContentsMargins(0,0,0,0)
        self.edit_tool.currentChanged.connect(self.edit_pages.setCurrentIndex)
        def change_tool(index):
            if index!=0:self.crop_toggle.setChecked(False)
            self.workspace_mode.setCurrentIndex(1)
        self.edit_tool.currentChanged.connect(change_tool)
        self.crop_toggle.toggled.connect(lambda on:self.workspace_mode.setCurrentIndex(1) if on else None)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);scroll.setWidget(edit);self.tabs.addTab(scroll,'편집')
        # Leaving the edit tab ends crop editing so the handles do not linger over other tabs.
        self.tabs.currentChanged.connect(lambda index:self.crop_toggle.setChecked(False) if self.tabs.widget(index) is not scroll and self.crop_toggle.isChecked() else None)
        metadata_panel=QWidget();ml=QVBoxLayout(metadata_panel);ml.setSpacing(8)
        params_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=6)
        self.params_summary=QLineEdit();self.params_summary.setReadOnly(True);self.params_summary.setPlaceholderText('핵심 생성 파라미터 요약')
        self.copy_params_button=ghost(button('요약 복사',lambda:self.copy_text(self.params_summary.text())),True)
        self.copy_params_button.setEnabled(False)
        self.params_summary.textChanged.connect(lambda t:self.copy_params_button.setEnabled(bool(t.strip())))
        params_card.add(caption('핵심 파라미터 요약','cardTitle'))
        params_card.add(bar((self.params_summary,1),self.copy_params_button))
        self.generation_settings=QPlainTextEdit();self.generation_settings.setReadOnly(True);self.generation_settings.setProperty('well',True);self.generation_settings.setMaximumHeight(170)
        params_card.add(caption('파일에 기록된 생성 설정','field'),self.generation_settings)
        ml.addWidget(params_card)
        # Sampler branches exist only for ComfyUI workflow images; load() shows this block when the file has any.
        self.branch_box=CardFrame(variant='accent',margins=(10,8,10,8),spacing=6);bl=self.branch_box.body_layout;bl.addWidget(caption('ComfyUI 샘플러 분기','cardTitle'))
        self.branch_choice=QComboBox();self.branch_choice.currentIndexChanged.connect(self.show_branch)
        bl.addWidget(self.branch_choice)
        self.branch_preview=QPlainTextEdit();self.branch_preview.setReadOnly(True);self.branch_preview.setProperty('well',True);self.branch_preview.setMaximumHeight(150);bl.addWidget(self.branch_preview)
        bl.addWidget(button('선택 분기의 정적 텍스트를 작업 프롬프트로 복사',self.use_branch));self.branch_box.hide();ml.addWidget(self.branch_box)
        raw_card=CardFrame(variant='default',margins=(10,8,10,8),spacing=6);raw_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding)
        self.raw=QPlainTextEdit();self.raw.setReadOnly(True);self.raw.setProperty('well',True);raw_card.body_layout.addWidget(caption('전체 메타데이터','field'));raw_card.body_layout.addWidget(self.raw,1)
        ml.addWidget(raw_card,1);self.tabs.addTab(metadata_panel,'메타정보')
        from .disk_browser import DiskBrowser
        self.disk_browser=DiskBrowser(self,Viewer);self.disk_browser.hide();body_outer.addWidget(self.disk_browser,1)
        self.build_main_tabs(body_outer)
        self.disk_browser.side_layout.addWidget(button('프롬프트를 노트에 저장…',lambda:self.save_image_to_note(True)))
        on_grid(host)
        self.setCentralWidget(host)
        self.toast = ToastOverlay(self)
        self.autosave=QTimer(self);self.autosave.setSingleShot(True);self.autosave.setInterval(600);self.autosave.timeout.connect(self.save_draft)
        def _mark_draft_dirty(*args):
            if not self.loading:
                self.autosave.start()
                self.schedule_workspace_status()
        for editor in (self.draft,self.draft_negative,self.memo): editor.textChanged.connect(_mark_draft_dirty)
        self.note_title.textChanged.connect(_mark_draft_dirty)
        self.note_category.currentTextChanged.connect(_mark_draft_dirty)
        for shortcut,fn in [('Ctrl+O',self.open_file),('Ctrl+Shift+V',self.paste),('Ctrl+S',lambda:self.save_note() if self.note_mode else self.save_draft()),('Ctrl+Shift+E',self.quick_export_shortcut)]:
            action=QAction(self);action.setShortcut(QKeySequence(shortcut));action.triggered.connect(fn);self.addAction(action)
        self.app_shortcuts={}
        for key,sequences,fn in [
            ('Ctrl+F',['Ctrl+F'],self.focus_search),
            ('Ctrl+H',['Ctrl+H'],lambda:self.open_find_replace(True)),
            ('Ctrl+1',['Ctrl+1'],lambda:self.main_tabs.setCurrentIndex(0)),
            ('Ctrl+2',['Ctrl+2'],lambda:self.main_tabs.setCurrentIndex(1)),
            ('Ctrl+3',['Ctrl+3'],lambda:self.main_tabs.setCurrentIndex(2)),
            ('Ctrl+Z',['Ctrl+Z'],self.undo_shortcut),
            ('Ctrl+Shift+Z',['Ctrl+Shift+Z','Ctrl+Y'],self.redo_shortcut),
            ('Ctrl+=',['Ctrl+=','Ctrl++'],lambda:self.zoom_active_viewer('in')),
            ('Ctrl+-',['Ctrl+-'],lambda:self.zoom_active_viewer('out')),
            ('Ctrl+0',['Ctrl+0'],lambda:self.zoom_active_viewer('fit')),
            ('Ctrl+B',['Ctrl+B'],lambda:self.sidebar_toggle.toggle() if self.main_tabs.currentIndex()==1 else None),
            ('Ctrl+I',['Ctrl+I'],lambda:self.inspector_toggle.toggle() if self.main_tabs.currentIndex()==1 else None),
            ('Ctrl+K',['Ctrl+K'],self.open_command_palette),
        ]:
            action=QAction(self);action.setShortcuts([QKeySequence(seq) for seq in sequences]);action.triggered.connect(fn);self.addAction(action);self.app_shortcuts[key]=action
        self.note_shortcuts={}
        for shortcut,label,fn in [('Ctrl+N','새 노트',lambda:self.from_notes_tab(self.new_note)),('Ctrl+Shift+T','닫은 탭 다시 열기',lambda:self.from_notes_tab(self.reopen_note)),
                                 ('Ctrl+W','현재 노트 탭 닫기',lambda:self.close_document(self.note_tabs.currentIndex())),
                                 ('Ctrl+Tab','다음 노트 탭',lambda:self.cycle_note(1)),('Ctrl+Shift+Tab','이전 노트 탭',lambda:self.cycle_note(-1))]:
            action=QAction(label,self);action.setShortcut(QKeySequence(shortcut));action.triggered.connect(fn);self.addAction(action);self.note_shortcuts[shortcut]=action
        self.update_note_shortcuts()

    def focus_search(self):
        focus=QApplication.focusWidget()
        in_find_bar=focus is not None and (focus is getattr(self,'find_bar',None) or (hasattr(self,'find_bar') and self.find_bar.isAncestorOf(focus)))
        if focus in (self.draft,self.draft_negative,self.memo) or in_find_bar:
            self.open_find_replace(False);return
        tab=self.main_tabs.currentIndex() if hasattr(self,'main_tabs') else 1
        if tab==0:
            self.disk_browser.search.setFocus();self.disk_browser.search.selectAll()
        elif tab==2:
            self.note_search.setFocus();self.note_search.selectAll()
        else:
            section=getattr(self,'sections',{}).get('search')
            if section is not None and not section.header.isChecked():section.set_expanded(True)
            self.search.setFocus();self.search.selectAll()
    def _is_text_input(self,widget):
        if isinstance(widget,(QLineEdit,QPlainTextEdit,QTextEdit,QAbstractSpinBox)):return not widget.isReadOnly()
        return False
    def undo_shortcut(self):
        focus=QApplication.focusWidget()
        find_bar=getattr(self,'find_bar',None)
        in_find_bar=find_bar is not None and focus is not None and (focus is find_bar or find_bar.isAncestorOf(focus))
        if find_bar is not None and find_bar.has_pending_batch_undo() and (in_find_bar or focus in (self.draft,self.draft_negative,self.memo)):
            find_bar.undo_last_replace();return
        if self._is_text_input(focus):
            if hasattr(focus,'undo'):focus.undo()
            return
        if hasattr(self,'main_tabs') and self.main_tabs.currentIndex()==1:self.undo()
    def redo_shortcut(self):
        focus=QApplication.focusWidget()
        if self._is_text_input(focus):
            if hasattr(focus,'redo'):focus.redo()
            return
        if hasattr(self,'main_tabs') and self.main_tabs.currentIndex()==1:self.redo()
    def active_viewer(self):
        tab=self.main_tabs.currentIndex() if hasattr(self,'main_tabs') else 1
        if tab==0 and self.disk_browser.isVisible():return self.disk_browser.viewer
        if tab==1 and self.preview_panel.isVisible():return self.viewer
        return None
    def zoom_active_viewer(self,mode):
        viewer=self.active_viewer()
        if viewer is None or viewer.pixmap_item is None:return
        if mode=='in':viewer.zoom_in()
        elif mode=='out':viewer.zoom_out()
        elif mode=='fit':viewer.fit()
    def safe(self,fn):
        try: return fn()
        except Exception as exc: self.error(str(exc))
    def error(self,message):
        QMessageBox.warning(self,'BMK AI Studio',message)
    def task(self,fn,callback):
        job=Job(fn);self.jobs.append(job)
        job.result.connect(lambda result:self.safe(lambda:callback(result)))
        job.failed.connect(self.error)
        def finish():
            self.jobs.remove(job)
            self.schedule_workspace_status()
        job.finished.connect(finish)
        job.start()
        self.schedule_workspace_status()
        return job
    def require_image(self):
        if self.current is None:
            self.statusBar().showMessage('먼저 이미지를 열어주세요.');return False
        return True
    def handle_missing_source(self,path):
        raw=str(path)
        try:resolved=str(Path(path).resolve())
        except OSError:resolved=raw
        key=resolved if resolved in self.library_items else (raw if raw in self.library_items else resolved)
        in_library=key in self.library_items
        box=QMessageBox(self);box.setIcon(QMessageBox.Icon.Warning);box.setWindowTitle('원본 이미지를 찾을 수 없음')
        box.setText(f'원본 파일이 삭제되었거나 이동했습니다.\n\n{key}\n\n목록에서 제거해도 보관한 편집 작업과 메모는 유지되며, 되돌리기로 복구할 수 있습니다.')
        remove_btn=box.addButton('목록에서 제거',QMessageBox.ButtonRole.DestructiveRole) if in_library else None
        relink_btn=box.addButton('이동한 원본 재연결…',QMessageBox.ButtonRole.ActionRole)
        close_btn=box.addButton('닫기',QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(close_btn);box.setEscapeButton(close_btn)
        box.exec()
        clicked=box.clickedButton()
        if remove_btn is not None and clicked is remove_btn:
            self.remove_library_paths([key])
        elif clicked is relink_btn:
            self.relink_missing_path(key)
        if hasattr(self,'library'):self.library.viewport().update()

    def relink_missing_path(self,old_path):
        if self.jobs:
            self.statusBar().showMessage('진행 중인 작업이 끝난 뒤 재연결하세요.',5000);return False
        new,_=QFileDialog.getOpenFileName(self,'이동한 동일 원본 선택 — SHA256 검증','','Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.exr)')
        if not new:return False
        self.save_draft()
        result=self.session_operation(lambda:_lazy('relink_source')(self.store.root,old_path,new),'원본과 보관 작업의 해시를 검증하고 연결을 복사합니다…')
        if not result:return False
        self.removed_paths=self.store.hidden_paths();self.search_extra=SearchExtras(self.store);self.refresh_favorite_badges()
        self.library.remove_paths([old_path]);self.library_items.pop(old_path,None);self.searchable.pop(old_path,None);self.index_stamps.pop(old_path,None)
        if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
        self.add_paths([result],False)
        self.load(result)
        self.statusBar().showMessage('재연결 완료 · 이전 기록은 유지하고 새 경로를 열었습니다.',5000)
        return True

    def clean_missing_library_items(self):
        if self._missing_scan_job is not None:
            self.statusBar().showMessage('이미 원본 없는 항목을 검사하고 있습니다.',4000);return
        snapshot=list(self.library_items.keys())
        if not snapshot:
            self.statusBar().showMessage('검사할 라이브러리 항목이 없습니다.',4000);return
        def scan(job):
            missing=[]
            for p in snapshot:
                if job.isInterruptionRequested():return None
                try:exists=Path(p).is_file()
                except OSError:exists=False
                if not exists:missing.append(p)
            return missing
        def ready(missing):
            if missing is None or self.closed or self.closing_requested:return
            # 검사 도중 목록에서 이미 제거된 항목은 제외합니다.
            missing=[p for p in missing if p in self.library_items]
            if not missing:
                self.statusBar().showMessage('원본이 없는 라이브러리 항목이 없습니다.',4000);return
            dialog=QDialog(self);dialog.setWindowTitle('원본 없는 항목 정리')
            layout=QVBoxLayout(dialog)
            info=QLabel(f'원본 파일을 찾을 수 없는 항목 {len(missing)}개를 발견했습니다.\n외장 드라이브가 분리된 상태라면 연결 후 다시 확인하세요.\n목록에서 제거해도 보관한 편집 작업과 메모는 유지되며 되돌리기로 복구할 수 있습니다.')
            info.setWordWrap(True);layout.addWidget(info)
            preview=QPlainTextEdit();preview.setReadOnly(True);preview.setPlainText('\n'.join(missing))
            layout.addWidget(preview,1)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
            confirm=buttons.addButton(f'{len(missing)}개 목록에서 제거',QDialogButtonBox.ButtonRole.AcceptRole)
            confirm.setProperty('primary',True)
            confirm.clicked.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            fit_to_screen(dialog,640,420)
            if dialog.exec()==QDialog.DialogCode.Accepted:
                self.remove_library_paths(missing)
        job=self.run_discovery('원본 없는 항목 검사',scan,ready)
        self._missing_scan_job=job
        def finish():
            if self._missing_scan_job is job:self._missing_scan_job=None
        job.finished.connect(finish)

    def load(self,path):
        if hasattr(self,'main_tabs') and self.main_tabs.currentIndex()==2:self.main_tabs.setCurrentIndex(1)
        try:
            exists=Path(path).is_file()
        except OSError:
            exists=False
        if not exists:
            self.handle_missing_source(path)
            return False
        # Validate before replacing the current session.
        def read_source():
            stamp=file_stamp(path);info=inspect_image(path);im=load_image(path);source_hash=fingerprint(path)
            if file_stamp(path)!=stamp:raise ValueError('읽는 중 이미지가 변경되었습니다. 다시 열어주세요.')
            return stamp,info,im,source_hash
        try:
            if _lazy('high_precision')(path):
                result=self.session_operation(read_source,'고정밀 원본과 SDR 미리보기를 읽고 있습니다…')
                if result is None:return False
                stamp,info,im,source_hash=result
            else:stamp,info,im,source_hash=read_source()
        except FileNotFoundError:
            self.handle_missing_source(path)
            return False
        if not self.confirm_image_change():return False
        self.save_draft()
        prev_path=str(self.path) if self.path else None
        self.loading=True
        self.path=Path(path).resolve();self.info=info;self.original=im;self.current=im.copy()
        self.load_stamp=file_stamp(self.path)
        self.source_hash=source_hash
        self.store.remember_source(self.path,source_hash)
        self.rotation=0;self.box=None;self.crop_context=None;self.history=[];self.redo_history=[];self.showing_original=False;self.operations=[];self.scores=None;self.note_id=None;self.note_extra={};self.note_mode=False
        self._reset_image_vlm_state()
        self.exported_state=''
        self.checkpoint_state=''
        self.note_category.setCurrentText('')
        self.positive.setPlainText(info['positive']);self.negative.setPlainText(info['negative']);self.source.setText(info['source'])
        self.raw.setPlainText(json_text({'characters':info['characters'],'workflow_candidates':info['candidates'],'metadata':info['raw']}))
        summary_text=format_key_params_summary(info)
        self.params_summary.setText(summary_text);self.params_summary.setCursorPosition(0);self.params_summary.setToolTip(summary_text)
        self.generation_settings.setPlainText(json_text({'출처':info['settings_origin'],'설정':info['settings'],'XMP':info['xmp'],'안내':info['warnings']}))
        self.branch_choice.clear();self.branch_choice.addItem('ComfyUI 샘플러 선택 — 실제 출력 분기 자동 확정 안 함',None)
        for branch in info['branches']:
            self.branch_choice.addItem(f"노드 {branch['node']} · {branch['type']}",branch)
        self.branch_box.setVisible(bool(info['branches']))
        saved=self.store.asset(self.path)
        self.draft.setPlainText(saved[0] if saved else info['positive']);self.draft_negative.setPlainText(saved[1] if saved else info['negative']);self.memo.setPlainText(saved[2] if saved else '')
        self.note_title.setText(self.path.stem);self.loading=False
        self.select_document(0)
        restore_error=''
        if self.sessions.contains(self.path):
            restored=self.session_operation(lambda:self.sessions.load(self.path),'보관한 편집 작업을 읽고 있습니다…',quiet=True)
            if restored:
                self.current,state=restored;self.operations=state['operations'];self.crop_context=state.get('crop_context')
                self.rotation=state.get('rotation',0);self.box=state.get('box');self.exported_state=state.get('exported_state','')
                self.checkpoint_state=self.edit_state()
            else:restore_error='보관 작업 검증 실패: '+self.session_error
        if self.recovery.contains(self.path):
            recovered=self.session_operation(lambda:self.recovery.load(self.path),'자동 복구본을 확인하고 있습니다…',quiet=True)
            if recovered:
                self.current,state=recovered;self.operations=state['operations'];self.crop_context=state.get('crop_context')
                self.rotation=state.get('rotation',0);self.box=state.get('box');self.exported_state=state.get('exported_state','')
                self.recovery_saved[str(self.path)]=self.edit_state()
                self.source.setText('자동 복구본을 열었습니다. 확인 후 작업 보관 또는 내보내기하세요.')
            else:restore_error='자동 복구본 검증 실패: '+self.session_error
        self.viewer.display(self.current);self.set_box(self.box or (0,0,*self.current.size));self.render_tags()
        self.file_label.setText(f'{self.path.name}  ·  {im.width} × {im.height}');self.file_folder.setText(str(self.path.parent))
        self.statusBar().showMessage('메타데이터 읽기 완료 · 작업 프롬프트 자동 저장')
        if restore_error:self.source.setText(restore_error+' · 원본 이미지만 열었습니다.')
        self.refresh_saved_tags()
        self.refresh_saved_vlm()
        self.refresh_inspector_organize()
        self.update_view_state_badge()
        self.save_window_state()
        self.schedule_workspace_status()
        if hasattr(self,'library'):
            if getattr(self.library,'small',None):
                self.library.small.invalidate(str(self.path))
            if prev_path!=str(self.path):
                self.library.viewport().update()
        return True
    def show_branch(self):
        branch=self.branch_choice.currentData()
        self.branch_preview.setPlainText(json_text(branch) if branch else '')
    def use_branch(self):
        branch=self.branch_choice.currentData()
        if not branch:return
        # Unknown dynamic inputs must not silently replace a good work prompt.
        if branch['warnings'] or not (branch['positive'] or branch['negative']):
            self.error('이 분기에 동적/미지원 연결이 있습니다. 원문에서 텍스트를 확인해 복사하세요.');return
        replace_text(self.draft,'\n'.join(p['text'] for p in branch['positive']))
        replace_text(self.draft_negative,'\n'.join(p['text'] for p in branch['negative']))
        self.statusBar().showMessage('선택한 정적 텍스트를 작업 프롬프트로 복사했습니다. 원본 메타데이터는 유지됩니다.')
    def add_paths(self,paths,open_first=True,restore_hidden=True):
        self.index_cancelled=False
        accepted=[];to_reveal=[];seen_reveal=set();new_entries=[];seen_new=set();stamps={}
        for raw in paths:
            p=Path(raw)
            if p.suffix.lower() not in EXTENSIONS:continue
            try:
                resolved=p.resolve();st=resolved.stat()
            except (OSError,RuntimeError):continue
            if not stat.S_ISREG(st.st_mode):continue
            key=str(resolved)
            if key in self.removed_paths:
                if not restore_hidden:continue
                if key not in seen_reveal:seen_reveal.add(key);to_reveal.append(key)
            accepted.append(key);stamps[key]=f'{st.st_mtime_ns}:{st.st_size}'
            if key not in self.library_items and key not in seen_new:
                seen_new.add(key);new_entries.append((key,p.name))
        # DB 숨김 해제가 성공한 뒤에만 메모리 removed_paths에서 제거해 실패 시 DB·UI 불일치를 방지합니다.
        if to_reveal:
            self.store.reveal_paths(to_reveal)
            self.removed_paths.difference_update(to_reveal)
        if stamps:
            self.library.seed_mtime_meta(stamps.items())
        if new_entries:
            for item in self.library.add_paths(new_entries):
                self.library_items[item.path]=item;self.searchable[item.path]=item.title.casefold()
            if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
        for key,stamp in stamps.items():
            if getattr(self.library,'small',None):
                self.library.small.invalidate(key)
            if self.index_stamps.get(key)!=stamp:self.pending_index.add(key)
        self.start_index()
        if self.search.text() or self.library.filters or self.library.transient_paths is not None:
            self.search_changed(self.search.text())
        self.schedule_workspace_status()
        if accepted and open_first:self.safe(lambda:self.load(accepted[0]))

    def restore_library(self):
        references=self.store.indexed_references()
        for item in self.library.add_references(references):self.library_items[item.path]=item
        self.index_stamps.update(references)
        self.library.seed_mtime_meta(references,reset_full=True)
        if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
        self.library_status.setText(f'{self.library.count()}개 이미지 · 폴더 감시는 기본 꺼짐')
        if references:
            def changed():
                result=[]
                for path,stamp in references:
                    try:
                        if file_stamp(path)!=stamp:result.append(path)
                    except OSError:pass
                return result
            def refresh(paths):
                if not self.closing_requested:self.pending_index.update(path for path in paths if path not in self.removed_paths);self.start_index()
            self.task(changed,refresh)

    def start_index(self):
        if self.closed or self.closing_requested or self.data_reset_ready or self.data_switch_ready or getattr(self,'index_cancelled',False) or self.index_job or not self.pending_index:return
        paths=list(self.pending_index)[:64];self.pending_index.difference_update(paths)
        self.indexing=set(paths)
        job=IndexJob(paths,self.store.root);self.index_job=job;self.jobs.append(job)
        job.indexed.connect(self.index_ready)
        job.failed_item.connect(self.index_failed)
        def finished():
            self.jobs.remove(job);self.index_job=None;self.indexing.clear()
            watching=' · 감시 중' if self.watch_toggle.isChecked() else ''
            self.library_status.setText(f'{self.library.count()}개 이미지 · 색인 대기 {len(self.pending_index)}개{watching}')
            self.schedule_workspace_status()
            self.start_index()
        job.finished.connect(finished);job.start();self.schedule_workspace_status()

    def index_failed(self,path,error):
        if path in self.removed_paths:return
        self.statusBar().showMessage(f'읽기 실패: {Path(path).name} · {error}')
        if self.closing_requested or getattr(self,'index_cancelled',False):return
        try:key=(path,file_stamp(path))
        except OSError:return
        attempts=self.index_retries.get(key,0)
        if attempts<2:
            self.index_retries[key]=attempts+1
            def retry():
                if not self.closing_requested and not getattr(self,'index_cancelled',False):self.pending_index.add(path);self.start_index()
            QTimer.singleShot(2000,retry)

    def index_ready(self,record):
        path,stamp,searchable,blob=record
        if path in self.removed_paths:return
        item=self.library_items.get(path)
        if item is None:
            item=self.library.add_path(path,Path(path).name);self.library_items[path]=item
            if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
        self.index_stamps[path]=stamp
        self.library.update_sort_meta(path,stamp,searchable)
        self.library.update_item(item,blob=blob);self.update_library_search(path)
        if self.path and path==str(self.path) and stamp!=self.load_stamp:
            self.source.setText('원본 파일이 변경되었습니다. 목록에서 다시 열어 새 내용을 확인하세요.')
            self.scores=None;self._reset_image_vlm_state();self.render_tags()

    def open_folder_path(self,path):
        self.watch_toggle.setChecked(False);self.folder=str(Path(path).resolve())
        self.library_status.setText(self.folder);self.library_status.setToolTip(self.folder)
        # Directory listing itself runs off the UI thread.
        self.task(lambda:list(folder_snapshot(path)),lambda paths:self.add_paths(paths))

    def toggle_watch(self,on):
        if self.watch_job:
            self.watch_job.requestInterruption()
        if not on:return
        if not self.folder:
            self.watch_toggle.setChecked(False);self.statusBar().showMessage('먼저 감시할 이미지 폴더를 열어주세요.');return
        job=FolderWatch(self.folder);self.watch_job=job;self.jobs.append(job)
        job.discovered.connect(lambda paths:self.add_paths(paths,False,False) if self.watch_job is job and self.watch_toggle.isChecked() else None)
        job.failed.connect(lambda error:self.watch_error(job,error))
        def finished():
            self.jobs.remove(job)
            if self.watch_job is job:self.watch_job=None
        job.finished.connect(finished);job.start()
        self.library_status.setText('감시 중 · '+self.folder)

    def watch_error(self,job,error):
        if self.watch_job is job:
            self.watch_toggle.setChecked(False);self.library_status.setText('감시 중단: '+error)
    def open_file(self):
        paths,_=QFileDialog.getOpenFileNames(self,'이미지 열기','','Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.exr)');self.add_paths(paths)
    def open_folder(self):
        path=QFileDialog.getExistingDirectory(self,'이미지 폴더')
        if path:self.open_folder_path(path)
    def search_changed(self,text):
        if hasattr(self,'filter_chips'):self.apply_browser_filters()
    def update_library_search(self,path):
        if self.library.database:
            self.library.refresh_query();return
        item=self.library_items.get(str(path))
        if item is None:return
        extra=self.search_extra.get(str(path),{})
        tags=extra.get('tags','') if extra.get('stamp')==self.index_stamps.get(str(path)) else ''
        vlm_txt=extra.get('vlm','') if extra.get('vlm_stamp')==self.index_stamps.get(str(path)) else ''
        self.library.update_item(item,search='\n'.join((self.searchable.get(str(path),item.text()),extra.get('work',''),tags,vlm_txt)))
    def remove_library_selection(self):
        self.remove_library_paths([item.path for item in self.library.selectedItems()])
    def remove_library_paths(self,paths):
        paths={str(p) for p in paths if str(p) in self.library_items}
        if not paths:return
        self.removal_history.append(paths);self.removal_history=self.removal_history[-20:];self.restore_removed_button.setEnabled(True)
        self.store.hide_paths(paths);self.removed_paths.update(paths);self.pending_index.difference_update(paths)
        self.library.remove_paths(paths)
        for path in paths:
            self.library_items.pop(path,None);self.searchable.pop(path,None);self.index_stamps.pop(path,None)
        if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
        self.statusBar().showMessage(f'{len(paths)}개 항목을 목록에서 제거했습니다. 원본·작업 텍스트는 유지되며 이미지/폴더 열기로 다시 추가할 수 있습니다.')
        self.schedule_workspace_status()
    def undo_library_removal(self):
        if not self.removal_history:return
        paths=self.removal_history.pop();self.restore_removed_button.setEnabled(bool(self.removal_history))
        self.store.reveal_paths(paths);self.removed_paths.difference_update(paths)
        # Restore references without navigation or changing the current search.
        self.add_paths(sorted(paths),False)
        # 원본 파일이 일시적으로 없는(예: 외장 드라이브 분리·삭제) 항목도 저장된 색인 참조로 즉시 복원합니다.
        unresolved=[p for p in sorted(paths) if p not in self.library_items]
        restored_missing=0
        if unresolved:
            from .core import has_image_index_meta
            ref_entries=[];ref_stamps=[];restored_meta={}
            has_meta=has_image_index_meta(self.store.db)
            for offset in range(0,len(unresolved),400):
                chunk=unresolved[offset:offset+400]
                placeholders=','.join('?' for _ in chunk)
                if has_meta:
                    rows=self.store.db.execute(
                        f'SELECT i.path,i.stamp,i.searchable,m.mtime_ns,m.generated_date,m.pixels '
                        f'FROM image_index i LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                        f'WHERE i.path IN ({placeholders})',
                        chunk,
                    ).fetchall()
                    for p,stamp,searchable,mtime_ns,gen_date,pixels in rows:
                        if p in self.library_items:continue
                        ref_entries.append((p,Path(p).name));ref_stamps.append((p,stamp))
                        if mtime_ns is not None or gen_date or pixels:
                            restored_meta[p]=(mtime_ns if mtime_ns is not None else 0,gen_date or '',int(pixels or 0))
                        else:
                            restored_meta[p]=searchable
                else:
                    for p,stamp,searchable in self.store.db.execute(f'SELECT path,stamp,searchable FROM image_index WHERE path IN ({placeholders})',chunk):
                        if p in self.library_items:continue
                        ref_entries.append((p,Path(p).name));ref_stamps.append((p,stamp));restored_meta[p]=searchable
            if ref_entries:
                self.library.seed_mtime_meta(ref_stamps)
                for p,val in restored_meta.items():
                    if isinstance(val,tuple):self.library.sort_meta[p]=val
                    else:self.library.update_sort_meta(p,dict(ref_stamps).get(p,''),val)
                for item in self.library.add_paths(ref_entries):
                    self.library_items[item.path]=item;self.searchable[item.path]=item.title.casefold()
                for p,stamp in ref_stamps:self.index_stamps[p]=stamp
                if hasattr(self,'disk_browser'):self.disk_browser.refresh_library_membership()
                if self.library.proxy.sort_key in ('mtime_desc','mtime_asc','created_desc','created_asc','pixels_desc'):
                    self.library.proxy.invalidate()
                if self.search.text() or self.library.filters or self.library.transient_paths is not None:
                    self.search_changed(self.search.text())
                restored_missing=len(ref_entries)
        unrestorable=len(unresolved)-restored_missing
        self.statusBar().showMessage(f'목록 제거를 되돌렸습니다. 현재 검색은 유지됩니다.'+(f' 색인 기록이 없는 {unrestorable}개는 복원할 수 없습니다.' if unrestorable else ''))
    def _export_dir(self,fallback=None):
        state=self.store.state('window')
        if isinstance(state,dict) and isinstance(state.get('export_dir'),str) and state['export_dir'].strip():
            candidate=Path(state['export_dir'])
            if candidate.is_dir():return candidate
        return fallback if fallback is not None else (self.store.root/'exports')
    def _remember_export_dir(self,saved_path):
        try:folder=str(Path(saved_path).resolve().parent)
        except OSError:return
        state=self.store.state('window');state=state if isinstance(state,dict) else {}
        if state.get('export_dir')!=folder:self.store.state('window',{**state,'export_dir':folder})
    def copy_text(self,text):
        QApplication.clipboard().setText(text);self.statusBar().showMessage('텍스트를 복사했습니다.')
    def copy_image(self):
        if self.require_image():
            from PIL.ImageQt import ImageQt
            QApplication.clipboard().setImage(ImageQt(self.current).copy());self.statusBar().showMessage('작업 이미지 픽셀을 복사했습니다. 원본 메타데이터는 파일 복사를 사용하세요.')
    def copy_file(self):
        if self.path:
            mime=QMimeData();mime.setUrls([QUrl.fromLocalFile(str(self.path))]);QApplication.clipboard().setMimeData(mime);self.statusBar().showMessage('원본 파일을 복사했습니다.')
    def paste(self):
        mime=QApplication.clipboard().mimeData()
        if mime.hasUrls():self.add_paths([u.toLocalFile() for u in mime.urls()])
        elif mime.hasImage():
            path=unique_path(self.store.root/'clipboard',datetime.now().strftime('%Y%m%d-%H%M%S'))
            if QApplication.clipboard().image().save(str(path),'PNG'):self.add_paths([path])
        elif mime.hasText():self.draft.insertPlainText(mime.text());self.tabs.setCurrentIndex(1)
    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls():event.acceptProposedAction()
    def dropEvent(self,event):
        paths=[]
        for url in event.mimeData().urls():
            p=Path(url.toLocalFile())
            if p.is_dir():self.open_folder_path(p)
            else:paths.append(p)
        self.add_paths(paths);event.acceptProposedAction()
    def use_original(self):
        replace_text(self.draft,self.positive.toPlainText());replace_text(self.draft_negative,self.negative.toPlainText());self.tabs.setCurrentIndex(1)
    def convert(self):
        def work():
            converter=BMKPromptSyntaxConverter();mode=self.conversion.currentText()
            for editor in (self.draft,self.draft_negative):replace_text(editor,converter.convert(editor.toPlainText(),mode,1.5,False)[0])
        self.safe(work)
    def expand_work_wildcards(self):
        from .prompt_highlight import _utf16_offset_to_py
        doc_state={'path':self.path,'note_id':self.note_id,'note_mode':self.note_mode,'doc_index':self.document_index}
        def _same_doc():
            if self.note_mode!=doc_state['note_mode'] or self.document_index!=doc_state['doc_index']:
                return False
            if not self.note_mode:
                return self.path==doc_state['path']
            if doc_state['note_id'] is None and self.note_id is not None:
                doc_state['note_id']=self.note_id
            return self.note_id==doc_state['note_id']
        def _insert_wildcard(target_idx,wc_token):
            if not _same_doc():return None
            editor=self.draft if target_idx==0 else self.draft_negative
            cur=editor.toPlainText()
            cursor=editor.textCursor()
            py_start=_utf16_offset_to_py(cur,cursor.selectionStart())
            py_end=_utf16_offset_to_py(cur,cursor.selectionEnd())
            before=cur[:py_start];after=cur[py_end:]
            prefix='' if (not before or before.endswith((',',' ','\n','\t'))) else ', '
            suffix='' if (not after or after.startswith((',',' ','\n','\t'))) else ', '
            cursor.beginEditBlock()
            cursor.insertText(prefix+wc_token+suffix)
            cursor.endEditBlock()
            self.save_draft()
            if self.note_mode and doc_state['note_id'] is None and self.note_id is not None:
                doc_state['note_id']=self.note_id
            return editor.toPlainText()
        dialog=_lazy('WildcardDialog')(self.store.root/'wildcards',self.draft.toPlainText(),self.draft_negative.toPlainText(),self,on_insert=_insert_wildcard)
        if dialog.exec()==QDialog.DialogCode.Accepted and dialog.result is not None and _same_doc():
            editor=self.draft if dialog.target.currentIndex()==0 else self.draft_negative
            replace_text(editor,dialog.result);self.save_draft()
            self.statusBar().showMessage(f'와일드카드 {len(dialog.used)}개 적용 · 시드 {dialog.seed.value()} · Ctrl+Z로 되돌리기')
    def dedupe(self):
        # Restrict to literal comma-separated tags; don't rewrite nested weight groups.
        text=self.draft.toPlainText()
        if any(c in text for c in '(){}[]') or '::' in text:
            self.statusBar().showMessage('중복 정리는 가중치 문법이 없는 평문 태그에만 적용합니다.');return
        seen=set();lines=[]
        for line in text.splitlines():
            keep=[]
            for tag in line.split(','):
                key=tag.strip()
                if key and key not in seen:keep.append(key);seen.add(key)
            lines.append(', '.join(keep))
        replace_text(self.draft,'\n'.join(lines))
    def _local_settings_path(self):
        return Path(__file__).resolve().parent.parent / 'local-settings.json'

    def _initial_model_path(self):
        state = self.store.state('window')
        if isinstance(state, dict) and isinstance(state.get('model'), str):
            return state['model']
        # 개발·테스트·지정 데이터 폴더 프로필은 Windows 레지스트리와 local-settings.json에서 완전 격리합니다.
        if not self._legacy_settings:
            return ''
        default_model = ''
        local = self._local_settings_path()
        if local.is_file():
            try:
                data = json.loads(local.read_text(encoding='utf-8'))
                value = data.get('model_path', '') if isinstance(data, dict) else ''
                if isinstance(value, str):
                    default_model = value
            except (ValueError, OSError):
                pass
        if self.settings is None:
            self.settings = QSettings('BMK', 'AI-Studio')
        legacy = self.settings.value('model_path', default_model)
        resolved = str(legacy) if isinstance(legacy, str) else default_model
        if resolved:
            self._save_model_path(resolved)
        return resolved

    def _save_model_path(self, path):
        state = self.store.state('window')
        state = state if isinstance(state, dict) else {}
        self.store.state('window', {**state, 'model': path})

    def download_model(self):
        if self.tag_busy:self.statusBar().showMessage('현재 태깅이 끝난 뒤 모델을 변경하세요.');return
        dialog=_lazy('ModelDownloadDialog')(self.store.root/'models',self)
        if dialog.exec()==QDialog.DialogCode.Accepted and dialog.installed:
            self.model_path.setText(dialog.installed);self._save_model_path(dialog.installed)
    def choose_model(self):
        path=QFileDialog.getExistingDirectory(self,'WD v3 모델 폴더 선택',self.model_path.text())
        if path:self.model_path.setText(path);self._save_model_path(path)
    def run_tags(self):
        if not self.require_image() or self.tag_busy:return
        self.start_tags([str(self.path)])
    def run_selected_tags(self):
        paths=[i.data(Qt.ItemDataRole.UserRole) for i in self.library.selectedItems() if not i.isHidden()]
        if not paths:self.statusBar().showMessage('왼쪽 목록에서 Ctrl / Shift로 처리할 이미지를 선택하세요.');return
        self.start_tags(paths)
    def save_queue(self):
        self.store.state('tag_queue',{'active':self.queue_active,'pending':self.tag_queue})
        if self.queue_dialog:self.queue_dialog.refresh()
    def enqueue_selected(self):
        paths=[item.path for item in self.library.selectedItems() if not item.isHidden()]
        known=set(self.tag_queue+self.queue_active)
        for path in paths:
            if path not in known:self.tag_queue.append(path);known.add(path)
        self.save_queue();self.statusBar().showMessage(f'대기열 {len(self.tag_queue)}개 · 대기열 관리에서 실행하세요.')
    def open_queue(self):
        if self.queue_dialog is None:self.queue_dialog=_lazy('QueueDialog')(self)
        self.queue_dialog.refresh();self.queue_dialog.show();self.queue_dialog.raise_()
    def run_queue(self):
        if self.tag_busy or not self.tag_queue:return
        if not self.model_path.text().strip():self.error('먼저 모델 폴더를 선택하세요.');return
        self.queue_running=True;self.process_queue()
    def pause_queue(self):
        self.queue_running=False;self.save_queue()
    def process_queue(self):
        if self.closing_requested or not self.queue_running or self.tag_busy:return
        if not self.tag_queue:self.queue_running=False;self.save_queue();return
        if not self.model_path.text().strip():self.queue_running=False;self.save_queue();self.statusBar().showMessage('모델 경로가 없어 대기열을 정지했습니다.');return
        self.queue_active=self.tag_queue[:self.batch_size.value()];del self.tag_queue[:len(self.queue_active)];self.save_queue()
        self.start_tags(list(self.queue_active),queued=True)
    def start_tags(self,paths,queued=False):
        if self.tag_busy:return
        if self.queue_running and not queued:self.statusBar().showMessage('대기열을 일시 정지한 뒤 직접 태깅하세요.');return
        model=self.model_path.text().strip()
        if not model:self.error('WD v3 모델 폴더를 선택하세요.');return
        batch_cls=_lazy('BatchTagJob')
        self.tag_busy=True;self.tag_button.setEnabled(False);self.batch_button.setEnabled(False);self.cancel_button.setEnabled(True);self.tag_progress_row.show()
        self.tagger.precision=self.precision.currentData();self.precision.setEnabled(False)
        self.model_path.setEnabled(False);self.batch_size.setEnabled(False)
        self.tag_progress.setRange(0,max(1,len(paths)));self.tag_progress.setValue(0);self.job_log.clear()
        self.tag_status.setText(f'{len(paths)}개 이미지 · 모델 로딩 / 캐시 확인 중…')
        job=batch_cls(paths,model,self.tagger,self.store.root,self.batch_size.value(),pull_batches=queued);self.batch_job=job;self.jobs.append(job)
        processed=set()
        def _is_processed(path):
            if path in processed:return True
            try:return str(Path(path).resolve()) in processed
            except OSError:return False
        if queued:
            job.item_ready.connect(lambda payload:processed.add(payload['path']))
            job.item_failed.connect(lambda path,error:processed.add(path))
            def pull_next_batch(_done_paths,box):
                try:
                    remaining=[path for path in self.queue_active if not _is_processed(path)]
                    processed.clear()
                    if remaining:
                        self.tag_queue=remaining+[path for path in self.tag_queue if path not in remaining]
                    self.queue_active=[]
                    if (self.closing_requested or not self.queue_running or not self.tag_queue
                            or not self.model_path.text().strip() or job.isInterruptionRequested()):
                        if not self.tag_queue or not self.model_path.text().strip():
                            self.queue_running=False
                        self.save_queue()
                        box['paths']=[]
                    else:
                        self.queue_active=self.tag_queue[:self.batch_size.value()]
                        del self.tag_queue[:len(self.queue_active)]
                        self.save_queue()
                        box['paths']=list(self.queue_active)
                        box['model_dir']=self.model_path.text().strip()
                        box['precision']=self.precision.currentData()
                finally:
                    box['event'].set()
            job.batch_pull.connect(pull_next_batch)
        job.item_ready.connect(self.tags_ready)
        job.item_failed.connect(lambda path,error:self.job_log.appendPlainText(f'실패 · {Path(path).name}: {error}'))
        def on_progress(done,total):
            self.tag_progress.setMaximum(max(1,total));self.tag_progress.setValue(done)
        job.progress.connect(on_progress)
        job.summary.connect(self.tags_summary)
        def finished():
            self.jobs.remove(job);self.batch_job=None;self.tag_finished()
            if queued:
                remaining=[path for path in self.queue_active if not _is_processed(path)]
                self.tag_queue=remaining+[path for path in self.tag_queue if path not in remaining];self.queue_active=[]
                if job.stats.get('cancelled') or job.stats.get('fatal'):self.queue_running=False
                if not self.tag_queue:self.queue_running=False
                self.save_queue()
                if self.queue_running and self.tag_queue:QTimer.singleShot(0,self.process_queue)
            self.schedule_workspace_status()
        job.finished.connect(finished);job.start();self.schedule_workspace_status()
    def tags_ready(self,payload):
        self.job_log.appendPlainText(('캐시' if payload['cached'] else '완료')+' · '+Path(payload['path']).name)
        self.search_extra.setdefault(payload['path'],{}).update({'tags':searchable_tags(payload['result']),'stamp':payload['stamp']})
        self.update_library_search(payload['path'])
        if self.path and str(self.path)==payload['path']:
            try:
                if (payload['stamp']==self.load_stamp==file_stamp(self.path)
                        and payload['model_signature']==inference_signature(self.model_path.text(),self.precision.currentData())):
                    self.scores=payload['result'];self.render_tags()
            except OSError:pass
    def tags_summary(self,summary):
        self.last_batch_summary=summary
        label='취소됨' if summary['cancelled'] else ('작업 오류' if summary.get('fatal') else '완료')
        self.tag_status.setText(f"{label} · 저장 {summary['completed']} / {summary['total']} · 캐시 {summary['cached']} · 실패 {summary['failed']}")
    def cancel_tags(self):
        self.queue_running=False
        if self.batch_job:
            self.batch_job.cancel();self.cancel_button.setEnabled(False)
            self.tag_status.setText('취소 요청됨 · 현재 추론 배치가 끝나면 정지합니다. 완료 결과는 유지됩니다.')
    def refresh_saved_tags(self,*args):
        self.scores=None
        if self.path:
            try:
                stamp=file_stamp(self.path)
                if stamp==self.load_stamp:self.scores=self.store.saved_tags(self.path,inference_signature(self.model_path.text(),self.precision.currentData()),stamp)
            except OSError:pass
        self.render_tags()
    def export_tags(self):
        if not self.scores and not self.vlm_result:self.statusBar().showMessage('현재 이미지의 태깅 또는 VLM 결과가 없습니다.');return
        target=unique_path(self._export_dir(),self.path.stem+'_tags','.json')
        path,_=QFileDialog.getSaveFileName(self,'추정 태그 내보내기',str(target),'JSON (*.json)')
        if path:
            def work():
                combined_ai = self.ai_combined_tag_prompt_text() if hasattr(self, 'ai_combined_tag_prompt_text') else self.combined_tag_prompt_text()
                payload={'kind':'inferred_tags','source':str(self.path),'model':self.scores['model'] if self.scores else None,'threshold':self.threshold.value(),'character_threshold':self.char_threshold.value(),'selected_text':self.tag_text(),'combined_text':combined_ai,'prediction':self.scores}
                if self.vlm_result:
                    payload['vlm_enrichment']=self.vlm_result
                    payload['vlm_text']=self.vlm_only_text()
                Path(path).write_text(json_text(payload),encoding='utf-8')
                self._remember_export_dir(path)
            self.safe(work)
    def tag_finished(self):
        self.tag_busy=False;self.tag_button.setEnabled(True);self.batch_button.setEnabled(True)
        if not getattr(self,'vlm_busy',False):
            self.cancel_button.setEnabled(False);self.tag_progress_row.hide()
        self.precision.setEnabled(True)
        self.model_path.setEnabled(True);self.batch_size.setEnabled(True)
    def unload_tagger(self):
        if self.tag_busy:self.statusBar().showMessage('태깅이 끝난 뒤 해제할 수 있습니다.');return
        if hasattr(self.tagger,'unload'):
            self.tagger.unload()
        elif self.tagger.loaded:
            import torch
            self.tagger.model.to('cpu');del self.tagger.model;self.tagger.loaded=None
            if torch.cuda.is_available():torch.cuda.empty_cache()
        self.tag_status.setText('태깅 모델 메모리를 해제했습니다. 점수 캐시는 유지됩니다.')
    def save_window_state(self):
        self.save_browser_state()
        state=self.store.state('window');state=state if isinstance(state,dict) else {}
        self.store.state('window',{**state,'geometry':bytes(self.saveGeometry().toBase64()).decode('ascii'),'path':str(self.path) if self.path else None,'reference':self.reference.text(),
            'strength':self.strength.value(),'levels':self.levels.value(),'luminance':self.luminance.isChecked(),
            'feather':self.feather.value(),'ratio':self.ratio.currentText(),'model':self.model_path.text(),
            'threshold':self.threshold.value(),'char_threshold':self.char_threshold.value(),'exclude':self.exclude.text(),
            'batch_size':self.batch_size.value(),'precision':self.precision.currentData(),'tone_backend':self.tone_backend.currentData()})
    def restore_window_state(self):
        state=self.store.state('window')
        if not isinstance(state,dict):return
        geometry=state.get('geometry')
        if isinstance(geometry,str):
            try:self.restoreGeometry(base64.b64decode(geometry,validate=True))
            except (ValueError,TypeError):pass
        self.precision.setCurrentIndex(max(0,self.precision.findData(state.get('precision','fp32'))))
        self.tone_backend.setCurrentIndex(max(0,self.tone_backend.findData(state.get('tone_backend','cpu'))))
        has_tag_format=self.store.state('tag_format') is not None
        spin_pairs=[('strength',self.strength),('levels',self.levels),('feather',self.feather),('batch_size',self.batch_size)]
        if not has_tag_format:
            spin_pairs.extend([('threshold',self.threshold),('char_threshold',self.char_threshold)])
        for key,widget in spin_pairs:
            value=state.get(key)
            if isinstance(value,(int,float)):
                widget.setValue(int(value) if isinstance(widget,QSpinBox) else value)
        text_pairs=[('reference',self.reference),('model',self.model_path)]
        if not has_tag_format:
            text_pairs.append(('exclude',self.exclude))
        for key,widget in text_pairs:
            if isinstance(state.get(key),str):widget.setText(state[key])
        self.luminance.setChecked(state.get('luminance') is True)
        if isinstance(state.get('ratio'),str):self.ratio.setCurrentText(state['ratio'])
        path=state.get('path')
        if isinstance(path,str) and Path(path).is_file():
            try:self.load(path)
            except Exception as exc:self.source.setText('마지막 이미지 복원 실패: '+str(exc))
        elif isinstance(path,str):self.source.setText('마지막 원본 이미지가 없습니다. 보관 작업과 데이터는 유지됩니다: '+path)
        if hasattr(self,'update_header_status_pills'):self.update_header_status_pills()
    def confirm_image_change(self):
        if not self.image_dirty():return True
        box=QMessageBox(self);box.setWindowTitle('저장하지 않은 이미지 편집');box.setText('현재 이미지의 편집 결과를 내보내시겠어요?')
        save=box.addButton('내보내기',QMessageBox.ButtonRole.AcceptRole)
        keep=box.addButton('작업 보관',QMessageBox.ButtonRole.ActionRole)
        discard=box.addButton('편집 버리기',QMessageBox.ButtonRole.DestructiveRole)
        cancel=box.addButton('취소',QMessageBox.ButtonRole.RejectRole);box.setDefaultButton(save);box.setEscapeButton(cancel);box.exec()
        if box.clickedButton() is save:return self.export_image()
        if box.clickedButton() is keep:return self.save_edit_session()
        if box.clickedButton() is discard:self.discard_recovery(self.path);return True
        return False
    def finish_close(self,event):
        self.closed=True;self.closing_requested=True
        self.autosave.stop();self.recovery_timer.stop();self.workspace_timer.stop();self.stop_note_sync()
        if hasattr(self,'saved_note_timer'):self.saved_note_timer.stop()
        try:self.store.db.close()
        except Exception:pass
        if not self.data_switch_ready and not self.data_reset_ready and bool(self.appearance.get('clear_thumbnails_on_exit',False)):
            try:
                from .maintenance import clear_thumbnails
                clear_thumbnails(self.store.root,include_small=True,vacuum=True)
            except Exception:pass
        event.accept()
    def closeEvent(self,event):
        if self.closed:event.accept();return
        if self.data_switch_ready or self.data_reset_ready:
            self.finish_close(event);return
        if not self.closing_requested and not self.confirm_image_change():event.ignore();return
        self.save_main_workspace();self.disk_browser.set_active(False);self.disk_browser.save()
        if hasattr(self,'completion_timer'):self.completion_timer.stop()
        self.library.stop_search();self.flush_note_sync_on_close()
        if self.jobs:
            self.queue_running=False
            self.closing_requested=True;self.pending_index.clear();self.setEnabled(False)
            for job in list(self.jobs):job.requestInterruption()
            self.statusBar().showMessage('진행 중인 배치를 마무리하고 안전하게 종료합니다.')
            QTimer.singleShot(20,self.close);event.ignore();return
        self.workspace_timer.stop();self.save_draft();self.save_documents();self.save_window_state();self.finish_close(event)

def main():
    app=QApplication(sys.argv);configure_app(app)
    import argparse
    parser=argparse.ArgumentParser(description='BMK AI Studio')
    parser.add_argument('--user-directory',metavar='FOLDER',help='사용자 데이터 폴더 (환경변수/설정보다 우선)')
    parser.add_argument('images',nargs='*');options=parser.parse_args()
    data_location.session_directory=options.user_directory
    while True:
        try:
            root=data_location.check_directory(data_location.resolve_directory());lock=data_location.lock_directory(root);break
        except Exception as exc:
            if data_location.session_directory or os.environ.get('BMK_STUDIO_DATA','').strip():
                QMessageBox.critical(None,'사용자 데이터 폴더를 열 수 없습니다',str(exc));sys.exit(1)
            message=QMessageBox();message.setWindowTitle('사용자 데이터 폴더를 열 수 없습니다');message.setText(str(exc))
            choose=message.addButton('다른 사용자 폴더 선택',QMessageBox.ButtonRole.ActionRole);message.addButton('종료',QMessageBox.ButtonRole.RejectRole);message.exec()
            if message.clickedButton() is not choose:sys.exit(1)
            selected=QFileDialog.getExistingDirectory(None,'기존 사용자 데이터 또는 새 빈 폴더 선택')
            if not selected:sys.exit(1)
            try:
                target=data_location.validate_existing(selected);selection_lock=data_location.lock_directory(target)
                try:data_location.save_choice(target)
                finally:selection_lock.unlock()
            except Exception as error:QMessageBox.critical(None,'폴더 선택 실패',str(error))
    try:
        use_legacy=not (data_location.session_directory or os.environ.get('BMK_STUDIO_DATA','').strip())
        window=Studio(root,location_config=data_location.config_path(),legacy_settings=use_legacy);window.show()
        if options.images:window.add_paths(options.images)
        code=app.exec()
    finally:lock.unlock()
    sys.exit(code)

if __name__=='__main__':main()
