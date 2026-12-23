"""Read-only disk browsing, isolated from library membership and edit sessions."""
import os,io,hashlib,time
from pathlib import Path
from collections import OrderedDict
from PySide6.QtCore import Qt,QAbstractListModel,QModelIndex,QSize,QSortFilterProxyModel,QTimer,QItemSelection,QItemSelectionModel,QStringListModel,Signal
from PySide6.QtGui import QPixmap,QIcon,QColor,QAction,QKeySequence
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLineEdit,QComboBox,QLabel,QListView,QAbstractItemView,QSplitter,QPlainTextEdit,QFileDialog,QSlider,QTabWidget,QStyle,QMenu,QCompleter,QPushButton)
from .core import EXTENSIONS,load_image,inspect_image,json_text,file_stamp
from .metadata import format_key_params_summary
from .workspace import line,action,bar
from .appearance import CANVAS,caption,ElidedLabel,decorate,ghost
from .ui.widgets import CardFrame
from .prompt_highlight import PromptEdit
from .cards import caption_height
from .explorer_navigation import ExplorerView,NavigationPane
from . import shell_actions


def breadcrumb_segments(folder):
    """폴더 경로를 클릭 가능한 (표시 이름, 전체 경로) 세그먼트 목록으로 분해합니다."""
    if not folder:
        return []
    p=Path(folder)
    parts=p.parts
    if not parts:
        return []
    segments=[]
    acc=Path(parts[0])
    segments.append((parts[0],str(acc)))
    for part in parts[1:]:
        acc=acc/part
        segments.append((part,str(acc)))
    return segments


def _is_remote_path(path):
    """UNC 네트워크 경로 또는 매핑된 원격 드라이브(DRIVE_REMOTE)인지 판별합니다."""
    if not path:
        return False
    if path.startswith(('\\\\','//')):
        return True
    if os.name=='nt':
        drive,_=os.path.splitdrive(path)
        if drive and len(drive)==2 and drive[1]==':':
            try:
                import ctypes
                return ctypes.windll.kernel32.GetDriveTypeW(drive+'\\')==4
            except Exception:
                return False
    return False


def folder_completions(prefix,limit=None,cancelled=None):
    """주소창 입력 접두사에 일치하는 하위 폴더 경로 목록을 반환합니다(UNC·원격 드라이브 제외)."""
    text=(prefix or '').strip().strip('"')
    if not text or _is_remote_path(text):
        return []
    expanded=os.path.expandvars(os.path.expanduser(text))
    if _is_remote_path(expanded):
        return []
    if len(expanded)==2 and expanded[1]==':':
        parent=expanded+'\\'
        needle=''
    elif expanded.endswith(('\\','/')):
        parent=expanded
        needle=''
    else:
        parent=os.path.dirname(expanded)
        needle=os.path.basename(expanded).casefold()
    if not parent or _is_remote_path(parent):
        return []
    matches=[]
    checked=0
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                checked+=1
                if cancelled and (checked&0x7F)==0 and cancelled():
                    return None
                if needle and not entry.name.casefold().startswith(needle):
                    continue
                try:
                    if not entry.is_dir():
                        continue
                except OSError:
                    continue
                matches.append(entry.path)
    except OSError:
        return []
    matches.sort(key=lambda p:p.casefold())
    return matches[:limit] if limit is not None else matches


class BreadcrumbBar(QWidget):
    """현재 폴더의 각 상위 경로를 클릭해 즉시 이동할 수 있는 클릭형 브레드크럼 바."""
    navigateRequested=Signal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setProperty('keepGrid',True)
        self._layout=QHBoxLayout(self)
        self._layout.setContentsMargins(2,0,2,0)
        self._layout.setSpacing(2)
        self._buttons=[]
        self._path=''
        self.hide()

    def set_path(self,folder):
        self._path=folder or ''
        while self._layout.count():
            item=self._layout.takeAt(0)
            w=item.widget()
            if w is not None:
                w.deleteLater()
        self._buttons.clear()
        segments=breadcrumb_segments(self._path)
        if not segments:
            self.hide()
            return
        # 경로가 깊으면 앞(드라이브/루트) + … + 최근 4단만 표시해 최소 창·150% DPI 잘림을 방지합니다.
        display=segments if len(segments)<=6 else [segments[0],('…',None),*segments[-4:]]
        for idx,(label,full_path) in enumerate(display):
            if idx>0:
                sep=QLabel('/')
                sep.setProperty('role','muted')
                self._layout.addWidget(sep,0,Qt.AlignmentFlag.AlignVCenter)
            if full_path is None:
                dots=QLabel('…')
                dots.setProperty('role','muted')
                dots.setToolTip(self._path)
                self._layout.addWidget(dots,0,Qt.AlignmentFlag.AlignVCenter)
                continue
            shown=label if len(label)<=24 else label[:21]+'…'
            btn=QPushButton(shown)
            is_last=(idx==len(display)-1)
            btn.setProperty('breadcrumb','current' if is_last else 'true')
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(full_path)
            btn.setProperty('full_path',full_path)
            btn.clicked.connect(lambda _checked=False,target=full_path:self.navigateRequested.emit(target))
            self._layout.addWidget(btn,0,Qt.AlignmentFlag.AlignVCenter)
            self._buttons.append(btn)
        self._layout.addStretch(1)
        self.show()


def scan_folder(folder,cancelled=lambda:False):
    rows=[];skipped=0
    with os.scandir(folder) as entries:
        for entry in entries:
            if cancelled():return None
            try:
                directory=entry.is_dir()
                if not directory and Path(entry.name).suffix.lower() not in EXTENSIONS:continue
                stat=entry.stat();rows.append((entry.path,entry.name,directory,stat.st_size,stat.st_mtime_ns))
            except OSError:skipped+=1
    return rows,skipped


CACHE_BUDGET=256*1024**2
CACHE_TARGET=240*1024**2


def _cache_target(path,stamp,cache):
    key=hashlib.sha256((path+str(stamp)).encode()).hexdigest()
    return cache/(key+'.png')


def thumbnail(path,stamp,cache):
    target=_cache_target(path,stamp,cache)
    if target.exists():return target.read_bytes()
    image=load_image(path);image.thumbnail((320,320));buf=io.BytesIO();image.save(buf,format='PNG')
    if file_stamp(path)!=stamp:return None
    blob=buf.getvalue();cache.mkdir(parents=True,exist_ok=True);target.write_bytes(blob);return blob


def prune_thumbnail_cache(cache,budget=None,target=None):
    """파생 썸네일 캐시만 256 MiB 이내로 정리하고 (삭제 수, 남은 총 바이트)를 반환합니다."""
    if budget is None:budget=CACHE_BUDGET
    if target is None:target=CACHE_TARGET
    if not cache.exists():return 0,0
    entries=[];total=0
    try:
        with os.scandir(cache) as scan:
            for entry in scan:
                if not entry.name.endswith('.png'):continue
                try:
                    st=entry.stat()
                    entries.append((st.st_mtime_ns,st.st_size,entry.path))
                    total+=st.st_size
                except OSError:continue
    except OSError:return 0,0
    if total<=budget:return 0,total
    entries.sort(key=lambda item:item[0])
    removed=0
    for _,size,path in entries:
        if total<=target:break
        try:os.unlink(path);total-=size;removed+=1
        except OSError:continue
    return removed,total


def _sorted_disk_rows(rows,kind):
    folders=[];files=[]
    for row in rows:
        (folders if row[2] else files).append((row,row[1].casefold()))
    if kind==0:
        folders.sort(key=lambda item:item[1]);files.sort(key=lambda item:item[1])
    elif kind==1:
        folders.sort(key=lambda item:item[1],reverse=True);files.sort(key=lambda item:item[1],reverse=True)
    elif kind==2:
        folders.sort(key=lambda item:(item[0][4],item[1]));files.sort(key=lambda item:(item[0][4],item[1]))
    elif kind==3:
        folders.sort(key=lambda item:(-item[0][4],item[1]));files.sort(key=lambda item:(-item[0][4],item[1]))
    elif kind==4:
        folders.sort(key=lambda item:(item[0][3],item[1]));files.sort(key=lambda item:(item[0][3],item[1]))
    else:
        folders.sort(key=lambda item:(-item[0][3],item[1]));files.sort(key=lambda item:(-item[0][3],item[1]))
    combined=folders+files
    return [item[0] for item in combined],[item[1] for item in combined]


class DiskModel(QAbstractListModel):
    def __init__(self,panel):super().__init__(panel);self.panel=panel;self.rows=[];self.folded=[];self.positions={};self.sort_kind=None
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.rows)
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        row=self.rows[index.row()]
        if role==Qt.ItemDataRole.SizeHintRole:return self.panel.view.gridSize()
        if role==Qt.ItemDataRole.DisplayRole:return row[1]
        if role==Qt.ItemDataRole.ToolTipRole:return row[0]
        if role==Qt.ItemDataRole.UserRole:return row
        if role==Qt.ItemDataRole.DecorationRole:return None if row[2] else self.panel.icon(row)
    def replace(self,rows,sort_kind=None):
        self.beginResetModel()
        if sort_kind is None:
            self.rows=list(rows);self.folded=[row[1].casefold() for row in self.rows];self.sort_kind=None
        else:
            self.rows,self.folded=_sorted_disk_rows(rows,sort_kind);self.sort_kind=sort_kind
        self.positions={row[0]:i for i,row in enumerate(self.rows)};self.endResetModel()
    def sort_rows(self,kind):
        if not self.rows:self.sort_kind=kind;return
        if self.sort_kind==kind:return
        self.layoutAboutToBeChanged.emit()
        persistent=self.persistentIndexList()
        old_paths=[self.rows[idx.row()][0] for idx in persistent] if persistent else []
        self.rows,self.folded=_sorted_disk_rows(self.rows,kind);self.sort_kind=kind
        self.positions={row[0]:i for i,row in enumerate(self.rows)}
        if persistent:
            new_indices=[self.index(self.positions[p],idx.column()) if p in self.positions else QModelIndex() for p,idx in zip(old_paths,persistent)]
            self.changePersistentIndexList(persistent,new_indices)
        self.layoutChanged.emit()


class DiskProxy(QSortFilterProxyModel):
    def __init__(self,panel):super().__init__(panel);self.panel=panel;self.words=[];self.sort_kind=0
    def sync(self):
        self.words=self.panel.search.text().casefold().split()
        self.sort_kind=self.panel.sort.currentIndex()
    def filterAcceptsRow(self,n,parent):
        if not self.words:return True
        model=self.sourceModel()
        name=model.folded[n] if n<len(model.folded) else model.rows[n][1].casefold()
        return all(w in name for w in self.words)
    def lessThan(self,a,b):
        model=self.sourceModel();ia=a.row();ib=b.row()
        x=model.rows[ia];y=model.rows[ib]
        if x[2]!=y[2]:return x[2] # Folders always first, including descending file order.
        kind=self.sort_kind
        if kind<2:
            vx=model.folded[ia] if ia<len(model.folded) else x[1].casefold()
            vy=model.folded[ib] if ib<len(model.folded) else y[1].casefold()
        else:
            key=4 if kind<4 else 3
            vx=x[key];vy=y[key]
        if vx==vy:
            fx=model.folded[ia] if ia<len(model.folded) else x[1].casefold()
            fy=model.folded[ib] if ib<len(model.folded) else y[1].casefold()
            return fx<fy
        return vx>vy if kind%2 else vx<vy


class DiskBrowser(QWidget):
    def __init__(self,owner,viewer_class):
        super().__init__();self.owner=owner;self.folder='';self.history=[];self.history_at=-1;self.history_views={};self.generation=0;self.preview_generation=0;self.active=False
        self.scan_job=None;self.thumb_job=None;self.preview_job=None;self.address_complete_job=None;self.address_complete_gen=0;self.pending=OrderedDict();self.icons=OrderedDict();self.preview_path=None
        self._cache_bytes=None;self._last_skipped=0;self._library_norm_paths=set();self._library_match_cache={}
        self.cache=owner.store.root/'folder-thumbnails';self.state=owner.store.state('disk_browser') or {}
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.address=QLineEdit();self.address.setPlaceholderText('폴더 주소 입력 후 Enter · 예: H:\\Images');self.address.setAccessibleName('폴더 탐색 주소')
        self.back=action('',lambda:self.travel(-1));self.forward=action('',lambda:self.travel(1));self.up=action('',lambda:self.navigate(str(Path(self.folder).parent)) if self.folder else None);self.refresh=action('',lambda:self.navigate(self.folder,refresh=True))
        for item,name,tip in ((self.back,'arrow-left','뒤로 · Alt+←'),(self.forward,'arrow-right','앞으로 · Alt+→'),(self.up,'arrow-up','상위 폴더 · Alt+↑'),(self.refresh,'refresh','새로고침 · F5')):
            decorate(item,name);ghost(item);item.setFixedSize(32,32);item.setToolTip(tip);item.setAccessibleName(tip.split(' · ')[0])
        # Enter in the address field navigates, so the row needs no separate go button.
        layout.addWidget(bar(self.back,self.forward,self.up,self.refresh,(self.address,1),action('폴더 선택',self.choose)))
        self.breadcrumbs=BreadcrumbBar(self)
        self.breadcrumbs.navigateRequested.connect(self.navigate)
        layout.addWidget(self.breadcrumbs)
        self.address_model=QStringListModel(self)
        self.address_completer=QCompleter(self.address_model,self)
        self.address_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.address_completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.address.setCompleter(self.address_completer)
        self.address_complete_timer=QTimer(self);self.address_complete_timer.setSingleShot(True);self.address_complete_timer.setInterval(120)
        self.address_complete_timer.timeout.connect(self.update_address_completions)
        self.address.textEdited.connect(self._on_address_edited)
        self.address_completer.activated.connect(self.navigate)
        self.favorites=QComboBox();self.favorites.setMinimumContentsLength(12);self.favorites.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.favorites.setMaximumWidth(240);self.refresh_favorites();self.favorites.activated.connect(lambda i:self.navigate(self.favorites.itemData(i)) if i else None)
        self.search=QLineEdit();self.search.setPlaceholderText('현재 폴더의 이름 검색 · 하위 폴더 제외');self.sort=QComboBox();self.sort.addItems(['이름 ↑','이름 ↓','수정일 ↑','수정일 ↓','크기 ↑','크기 ↓'])
        try:saved_sort=int(self.state.get('sort',0))
        except (TypeError,ValueError):saved_sort=0
        self.sort.setCurrentIndex(saved_sort if 0<=saved_sort<self.sort.count() else 0)
        self.add=action('선택 이미지를 라이브러리에 추가',self.add_selected);self.add.setProperty('primary',True);self.add.setEnabled(False)
        # A star beside the favourites list; it stays pressed while the open folder is one of them (sync_favorite).
        self.favorite_button=action('',lambda:(self.toggle_favorite(),self.sync_favorite()));decorate(self.favorite_button,'star');ghost(self.favorite_button)
        self.favorite_button.setFixedSize(32,32);self.favorite_button.setCheckable(True);self.favorite_button.setAccessibleName('현재 폴더 즐겨찾기')
        layout.addWidget(bar(self.favorites,self.favorite_button,(self.search,1),self.sort,self.add))
        self.split=QSplitter();layout.addWidget(self.split,1)
        self.view=ExplorerView(self);self.view.setViewMode(QListView.ViewMode.IconMode);self.view.setMovement(QListView.Movement.Static);self.view.setResizeMode(QListView.ResizeMode.Adjust);self.view.setUniformItemSizes(True);self.view.setLayoutMode(QListView.LayoutMode.Batched);self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.model=DiskModel(self);self.proxy=DiskProxy(self);self.proxy.setSourceModel(self.model);self.view.setModel(self.proxy);self.navigation=NavigationPane(self);self.split.addWidget(self.navigation);self.split.addWidget(self.view)
        side=QWidget();right=QVBoxLayout(side);right.setContentsMargins(0,0,0,0);self.side_layout=right
        self.right_split=QSplitter(Qt.Orientation.Vertical)
        top_pane=CardFrame(variant='default',margins=(8,8,8,8),spacing=6);top_pane.setSizePolicy(top_pane.sizePolicy().horizontalPolicy(),self.sizePolicy().verticalPolicy());top_l=top_pane.body_layout
        self.label=ElidedLabel('원본 미리보기','field',lines=2);top_l.addWidget(self.label)  # name and size, then the path shortened in the middle
        self.viewer=viewer_class();self.viewer.placeholder='이미지를 선택하면 원본을 여기에서 미리 봅니다.';self.viewer.display(None);top_l.addWidget(self.viewer,1);top_l.addWidget(line(action('화면 맞춤',self.viewer.fit),action('100%',self.viewer.actual_size)))
        bottom_pane=CardFrame(variant='default',margins=(8,8,8,8),spacing=6);bottom_pane.setSizePolicy(bottom_pane.sizePolicy().horizontalPolicy(),self.sizePolicy().verticalPolicy());bot_l=bottom_pane.body_layout
        self.meta_summary=ElidedLabel('',role='muted')
        self.meta_copy_button=ghost(action('요약 복사',lambda:self.owner.copy_text(self.meta_summary.full)))
        self.meta_copy_button.setEnabled(False)
        self.meta_summary_row=bar((self.meta_summary,1),self.meta_copy_button)
        self.meta_summary_row.hide()
        bot_l.addWidget(self.meta_summary_row)
        self.info_tabs=QTabWidget();bot_l.addWidget(self.info_tabs,1)
        self.positive=PromptEdit();self.negative=PromptEdit();self.metadata=QPlainTextEdit()
        for title,editor in [('프롬프트',self.positive),('네거티브',self.negative),('전체 정보',self.metadata)]:
            editor.setReadOnly(True);editor.setProperty('well',True);editor.setPlaceholderText('원본에 기록된 '+title+'가 없습니다.');page=QWidget();form=QVBoxLayout(page);form.setContentsMargins(0,6,0,0);form.addWidget(owner.prompt_header(title,editor));form.addWidget(editor);self.info_tabs.addTab(page,title)
        self.right_split.addWidget(top_pane);self.right_split.addWidget(bottom_pane)
        rsizes=self.state.get('right_split',[420,280])
        if not isinstance(rsizes,list) or len(rsizes)!=2:rsizes=[420,280]
        self.right_split.setSizes(rsizes)
        right.addWidget(self.right_split,1)
        self.split.addWidget(side);sizes=self.state.get('split',[220,660,400])
        if not isinstance(sizes,list) or len(sizes)!=3:sizes=[220,660,400]
        self.split.setSizes(sizes)
        self.size=QSlider(Qt.Orientation.Horizontal);self.size.setRange(64,320);self.size.setValue(self.state.get('size',160));self.size.setAccessibleName('폴더 썸네일 크기')
        self.status=caption('주소를 입력하거나 폴더를 선택하세요. 원본과 라이브러리는 자동 변경되지 않습니다.');self.status.setWordWrap(True);self.size.setFixedWidth(140);self.size.setToolTip('썸네일 크기 · Ctrl+휠');layout.addWidget(bar((self.status,1),caption('썸네일'),self.size))
        self.address.returnPressed.connect(lambda:self.navigate(self.address.text()));self.search.textChanged.connect(self.search_changed);self.sort.currentIndexChanged.connect(self.sort_changed);self.size.valueChanged.connect(self.resize_icons);self.resize_icons()
        self.view.doubleClicked.connect(self.double_click_item);self.view.selectionModel().currentChanged.connect(self.selection_changed);self.view.selectionModel().selectionChanged.connect(self.selection_count)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(40);self.timer.timeout.connect(self.start_thumbnails)
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(120);self.preview_timer.timeout.connect(self.start_preview)
        self.refresh_action=QAction('새로고침',self);self.select_all_action=QAction('모두 선택',self);self.copy_paths_action=QAction('경로 복사',self)
        # Ctrl+A belongs to the thumbnails only, so read-only preview text keeps its own select-all.
        for item,sequence,callback,scope in [(self.refresh_action,'F5',lambda:self.open_folder(self.folder,refresh=True),self),(self.select_all_action,'Ctrl+A',self.view.selectAll,self.view),(self.copy_paths_action,'Ctrl+Shift+C',self.copy_selection,self)]:
            item.setShortcut(QKeySequence(sequence));item.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);item.triggered.connect(callback);scope.addAction(item)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.view.customContextMenuRequested.connect(self.show_context_menu)
        self.refresh_library_membership()
        self.proxy.sync();self.update_navigation();self.selection_count()
    def refresh_library_membership(self):
        items=getattr(self.owner,'library_items',None) or {}
        self._library_norm_paths={os.path.normcase(os.path.normpath(p)) for p in items}
        self._library_match_cache={}
        if hasattr(self,'view'):self.view.viewport().update()
    def is_in_library(self,path):
        if not path or not self._library_norm_paths:return False
        norm=os.path.normcase(os.path.normpath(path))
        if norm in self._library_norm_paths:return True
        cached=self._library_match_cache.get(norm)
        if cached is not None:return cached
        try:resolved=os.path.normcase(str(Path(path).resolve()))
        except OSError:resolved=norm
        matched=resolved in self._library_norm_paths
        self._library_match_cache[norm]=matched
        return matched
    def _update_status_text(self):
        if not self.folder:return
        total=len(self.model.rows);shown=self.proxy.rowCount()
        if self.search.text().strip():
            self.status.setText(f'필터 결과 {shown} / {total}개 항목 · 접근 불가 {self._last_skipped}개 · 현재 폴더만 표시')
        else:
            self.status.setText(f'{total}개 항목 · 접근 불가 {self._last_skipped}개 · 현재 폴더만 표시')
    def _capture_current_view(self):
        scroll=self.view.verticalScrollBar().value()
        cur=self.view.currentIndex()
        cur_row=self.proxy.data(cur,Qt.ItemDataRole.UserRole) if cur.isValid() else None
        cur_path=cur_row[0] if cur_row else None
        sel_paths=[row[0] for row in self.selected_rows() if row]
        return (scroll,cur_path,sel_paths)
    def _restore_history_view(self,saved,token):
        if not saved or token!=self.generation or not self.active:return
        if len(saved)==3:scroll,cur_path,sel_paths=saved
        else:scroll,cur_path=saved;sel_paths=[cur_path] if cur_path else []
        # Batched 모드에서는 첫 배치(100개) 이후 스크롤 범위가 아직 계산되지 않으므로 복원 시에만 SinglePass로 레이아웃합니다.
        prev_mode=self.view.layoutMode()
        if prev_mode!=QListView.LayoutMode.SinglePass:
            self.view.setLayoutMode(QListView.LayoutMode.SinglePass)
        try:
            sel_model=self.view.selectionModel()
            rows=[]
            for p in sel_paths:
                pos=self.model.positions.get(p)
                if pos is None:continue
                pidx=self.proxy.mapFromSource(self.model.index(pos,0))
                if pidx.isValid():rows.append(pidx.row())
            selection=QItemSelection()
            if rows:
                rows.sort()
                start=prev=rows[0]
                for r in rows[1:]:
                    if r==prev+1:
                        prev=r
                    else:
                        selection.select(self.proxy.index(start,0),self.proxy.index(prev,0))
                        start=prev=r
                selection.select(self.proxy.index(start,0),self.proxy.index(prev,0))
            sel_model.select(selection,QItemSelectionModel.SelectionFlag.ClearAndSelect)
            if cur_path and cur_path in self.model.positions:
                pidx=self.proxy.mapFromSource(self.model.index(self.model.positions[cur_path],0))
                if pidx.isValid():
                    sel_model.setCurrentIndex(pidx,QItemSelectionModel.SelectionFlag.NoUpdate)
            self.view.doItemsLayout()
            vbar=self.view.verticalScrollBar()
            vbar.setValue(min(max(0,scroll),vbar.maximum()))
        finally:
            if prev_mode!=QListView.LayoutMode.SinglePass:
                self.view.setLayoutMode(prev_mode)
        self.selection_count()
    def _restore_history_scroll(self,scroll,token):
        if token!=self.generation or not self.active or scroll<0:return
        vbar=self.view.verticalScrollBar()
        target=min(scroll,vbar.maximum())
        if vbar.value()==target and vbar.maximum()>=scroll:return
        prev_mode=self.view.layoutMode()
        if prev_mode!=QListView.LayoutMode.SinglePass:
            self.view.setLayoutMode(QListView.LayoutMode.SinglePass)
        try:
            self.view.doItemsLayout()
            vbar.setValue(min(scroll,vbar.maximum()))
        finally:
            if prev_mode!=QListView.LayoutMode.SinglePass:
                self.view.setLayoutMode(prev_mode)
    def _on_address_edited(self,_text):
        # 주소가 바뀌는 즉시 이전 경로에서 계산된 후보와 팝업을 무효화합니다.
        self.address_complete_gen+=1
        if self.address_complete_job:self.address_complete_job.requestInterruption()
        self.address_model.setStringList([])
        popup=self.address_completer.popup()
        if popup is not None:popup.hide()
        self.address_complete_timer.start()

    def update_address_completions(self):
        if not self.active:return
        text=self.address.text()
        self.address_complete_gen+=1;token=self.address_complete_gen
        if self.address_complete_job:self.address_complete_job.requestInterruption()
        if not text.strip():
            self.address_model.setStringList([]);return
        def compute(job):
            return folder_completions(text,cancelled=job.isInterruptionRequested)
        def ready(paths):
            if token!=self.address_complete_gen or not self.active or paths is None:return
            if self.address.text()!=text:return
            self.address_model.setStringList(paths)
            if paths and self.address.hasFocus():
                self.address_completer.complete()
        job=self.owner.run_discovery('폴더 자동완성',compute,ready)
        self.address_complete_job=job
        job.finished.connect(lambda:setattr(self,'address_complete_job',None) if self.address_complete_job is job else None)

    def set_active(self,on):
        self.active=on
        if on:
            self.viewer.set_interpolation(self.owner.viewer.interpolation);self.viewer.overscroll=self.owner.viewer.overscroll;self.viewer.setBackgroundBrush(self.owner.viewer.backgroundBrush())
            if not self.folder and self.state.get('folder'):self.navigate(self.state['folder'])
            elif self.folder and not self.model.rows:self.navigate(self.folder,refresh=True)
            elif self.preview_path and self.viewer.pixmap_item is None:self.preview_timer.start()
            if self.pending and not self.thumb_job and not self.timer.isActive():self.timer.start()
        else:
            self.timer.stop();self.preview_timer.stop();self.address_complete_timer.stop();self.pending.clear();self.generation+=1;self.preview_generation+=1;self.address_complete_gen+=1
            for job in (self.scan_job,self.thumb_job,self.preview_job,self.address_complete_job):
                if job:job.requestInterruption()
    def save(self):
        self.state.update(folder=self.folder or self.state.get('folder',''),size=self.size.value(),sort=self.sort.currentIndex(),split=self.split.sizes(),right_split=self.right_split.sizes());self.owner.store.state('disk_browser',self.state)
    def choose(self):
        folder=QFileDialog.getExistingDirectory(self,'폴더 탐색',self.folder)
        if folder:self.navigate(folder)
    def navigate(self,value,refresh=False,history_at=None):
        if not value or not self.active:return
        if self.history_at>=0 and self.folder:
            self.history_views[self.history_at]=self._capture_current_view()
        folder=os.path.abspath(os.path.expandvars(os.path.expanduser(value.strip().strip('"'))))
        self.generation+=1;token=self.generation;self.preview_generation+=1;self.pending.clear();self.preview_timer.stop()
        if self.scan_job:self.scan_job.requestInterruption()
        self.status.setText('폴더 읽는 중… '+folder)
        def read(job):
            try:return scan_folder(folder,job.isInterruptionRequested),None
            except OSError as exc:return None,str(exc)
        def ready(result):
            if token!=self.generation or not self.active:return
            value,error=result
            if error:self.status.setText('폴더를 열 수 없습니다: '+error);self.address.setText(self.folder);return
            if value is None:self.status.setText('폴더 읽기가 취소되었습니다. 새로고침으로 다시 읽을 수 있습니다.');return
            rows,skipped=value;self._last_skipped=skipped;self.folder=folder;self._library_match_cache.clear();self.address.setText(folder);self.breadcrumbs.set_path(folder);self.icons.clear();self.model.replace(rows,self.sort.currentIndex());self.search.clear();self.filter_changed();self.viewer.display(None);self.metadata.clear();self.positive.clear();self.negative.clear();self.meta_summary.setText('');self.meta_copy_button.setEnabled(False);self.meta_summary_row.hide();self.preview_path=None;self.label.setText('원본 미리보기')
            if history_at is not None:
                self.history_at=history_at
                saved=self.history_views.get(history_at)
                if saved:
                    self._restore_history_view(saved,token)
                    QTimer.singleShot(0,lambda sc=saved[0],t=token:self._restore_history_scroll(sc,t))
            elif not refresh and (self.history_at<0 or self.history[self.history_at]!=folder):
                self.history=self.history[:self.history_at+1]+[folder];self.history_at=len(self.history)-1
                self.history_views={k:v for k,v in self.history_views.items() if k<self.history_at}
            self.update_navigation();self.navigation.sync();self.save();self._update_status_text();self.selection_count()
        job=self.owner.run_discovery('폴더 탐색',read,ready);self.scan_job=job
        job.finished.connect(lambda:setattr(self,'scan_job',None) if self.scan_job is job else None)
    def travel(self,step):
        n=self.history_at+step
        if 0<=n<len(self.history):self.navigate(self.history[n],history_at=n)
    def sync_favorite(self):
        saved=self.favorite_entry(self.folder) is not None;self.favorite_button.setChecked(saved)
        self.favorite_button.setToolTip('즐겨찾는 경로에서 빼기' if saved else '현재 폴더를 즐겨찾는 경로에 넣기')
    def update_navigation(self):self.sync_favorite();self.back.setEnabled(self.history_at>0);self.forward.setEnabled(self.history_at+1<len(self.history));self.refresh_action.setEnabled(bool(self.folder))
    def refresh_favorites(self):
        if hasattr(self,'navigation'):self.navigation.refresh_quick()
        self.favorites.clear();self.favorites.addItem('즐겨찾는 경로',None)
        for path in self.state.get('favorites',[]):self.favorites.addItem(path,path)
    def favorite_entry(self,path):
        key=os.path.normcase(os.path.normpath(path)) if path else None
        return next((p for p in self.state.get('favorites',[]) if os.path.normcase(os.path.normpath(p))==key),None) if key else None
    def toggle_favorite(self,path=None):
        if path is None:path=self.folder
        if not path:return False
        path=str(Path(path));paths=list(self.state.get('favorites',[]));stored=self.favorite_entry(path)
        # Removal must still work after a drive or folder disappears; only new entries need to exist.
        if stored is not None:paths.remove(stored)
        elif self.paths_exist([path]):paths.append(path)
        else:return False
        self.state['favorites']=paths;self.refresh_favorites();self.sync_favorite();self.save();return True
    def report_missing(self,path):self.owner.statusBar().showMessage('경로를 찾을 수 없습니다: '+(Path(path).name or str(Path(path))))
    def paths_exist(self,paths):
        for path in paths:
            if not Path(path).exists():self.report_missing(path);return False
        return True
    def open_folder(self,path,refresh=False):
        if not path or not self.paths_exist([path]):return False
        if refresh:self.navigate(path,refresh=True)
        else:self.navigate(path)
        return True
    def shell_open(self,path,default=False):
        if not path:return False
        result=shell_actions.open_default(path) if default else shell_actions.reveal_in_explorer(path)
        if not result:self.report_missing(path)
        return result
    def copy_references(self,paths,names=False):
        if not self.paths_exist(paths):return False
        count=shell_actions.copy_paths(paths,names=names)
        if count:self.owner.statusBar().showMessage(f'{"파일명" if names else "경로"} {count}개를 복사했습니다.')
        return count
    def selected_rows(self):return [self.proxy.data(i,Qt.ItemDataRole.UserRole) for i in self.view.selectedIndexes()]
    def copy_selection(self,names=False):
        paths=[row[0] for row in self.selected_rows()]
        if not paths and self.folder:paths=[self.folder]
        return self.copy_references(paths,names)
    def save_selected_prompt(self):
        rows=self.selected_rows()
        if len(rows)!=1 or rows[0][2] or not self.paths_exist([rows[0][0]]):return False
        if self.preview_path!=rows[0][0]:self.selection_changed(self.view.selectedIndexes()[0])
        self.owner.save_image_to_note(True);return True
    def build_folder_menu(self,path,copy_action=None):
        path=str(Path(path)) if path else '';menu=QMenu(self);available=bool(path)
        menu.addAction('열기',lambda:self.open_folder(path)).setEnabled(available)
        label='즐겨찾는 경로에서 제거' if self.favorite_entry(path) is not None else '즐겨찾는 경로에 추가'
        menu.addAction(label,lambda:self.toggle_favorite(path)).setEnabled(available);menu.addSeparator()
        menu.addAction('탐색기에서 열기',lambda:self.shell_open(path)).setEnabled(available)
        # Tree and quick-place menus copy the clicked folder, so they do not advertise the panel's Ctrl+Shift+C.
        if copy_action:menu.addAction(copy_action)
        else:menu.addAction('경로 복사',lambda:self.copy_references([path])).setEnabled(available)
        return menu
    def build_context_menu(self,index):
        if index.isValid():
            shell_actions.select_for_context(self.view,index);self.view.selectionModel().setCurrentIndex(index,QItemSelectionModel.SelectionFlag.NoUpdate)
        else:self.view.selectionModel().clear()
        row=self.proxy.data(index,Qt.ItemDataRole.UserRole);rows=self.selected_rows();self.copy_paths_action.setEnabled(bool(rows or self.folder))
        if row and row[2]:return self.build_folder_menu(row[0],self.copy_paths_action)
        menu=QMenu(self)
        if row:
            menu.addAction('라이브러리에 추가',self.add_selected).setEnabled(bool(self.selected_paths()))
            menu.addAction('프롬프트를 노트에 저장…',self.save_selected_prompt).setEnabled(len(rows)==1 and not rows[0][2]);menu.addSeparator()
            menu.addAction('기본 앱으로 열기',lambda:self.shell_open(row[0],True)).setEnabled(len(rows)==1)
            menu.addAction('탐색기에서 위치 열기',lambda:self.shell_open(row[0]));menu.addAction(self.copy_paths_action)
            menu.addAction('파일명 복사',lambda:self.copy_selection(True))
        else:
            menu.addAction(self.refresh_action);menu.addAction(self.select_all_action);menu.addSeparator()
            path=self.folder;menu.addAction('탐색기에서 열기',lambda:self.shell_open(path)).setEnabled(bool(path));menu.addAction(self.copy_paths_action)
            label='즐겨찾는 경로에서 제거' if self.favorite_entry(path) is not None else '즐겨찾는 경로에 추가'
            menu.addAction(label,lambda:self.toggle_favorite(path)).setEnabled(bool(path))
        return menu
    def show_context_menu(self,pos):
        menu=self.build_context_menu(self.view.indexAt(pos))
        try:menu.exec(self.view.viewport().mapToGlobal(pos))
        finally:menu.deleteLater()
    def search_changed(self,*args):
        self.proxy.words=self.search.text().casefold().split()
        self.proxy.beginFilterChange();self.proxy.endFilterChange();self._update_status_text();self.selection_count()
    def sort_changed(self,*args):
        kind=self.sort.currentIndex();self.proxy.sort_kind=kind
        self.model.sort_rows(kind);self.save();self.selection_count()
    def filter_changed(self,*args):
        self.proxy.sync();self.model.sort_rows(self.proxy.sort_kind)
        self.proxy.beginFilterChange();self.proxy.endFilterChange();self._update_status_text();self.selection_count()
    def resize_icons(self,*args):
        anchor=self.view.currentIndex()
        if not anchor.isValid():anchor=self.view.indexAt(self.view.viewport().rect().topLeft())
        n=self.size.value();self.view.setIconSize(QSize(n,n));self.view.setGridSize(QSize(n+36,n+16+caption_height(self.view.fontMetrics())));self.view.doItemsLayout()
        if anchor.isValid():self.view.scrollTo(anchor)
    def selected_paths(self):return [self.proxy.data(i,Qt.ItemDataRole.UserRole)[0] for i in self.view.selectedIndexes() if not self.proxy.data(i,Qt.ItemDataRole.UserRole)[2]]
    def selection_count(self,*args):
        self.add.setEnabled(bool(self.selected_paths()))
        if hasattr(self,'copy_paths_action'):self.copy_paths_action.setEnabled(bool(self.view.selectedIndexes() or self.folder))
    def add_selected(self):
        paths=self.selected_paths()
        if not paths or not self.paths_exist(paths):return False
        self.owner.add_paths(paths,open_first=False);self.status.setText(f'{len(paths)}개 이미지를 라이브러리에 추가했습니다. 원본 위치는 유지됩니다.');return True
    def activate(self,index):
        row=self.proxy.data(index,Qt.ItemDataRole.UserRole)
        if row and row[2]:return self.open_folder(row[0])
        return False
    def double_click_item(self,index):
        row=self.proxy.data(index,Qt.ItemDataRole.UserRole)
        if not row:return False
        if row[2]:return self.open_folder(row[0])
        return self.open_in_workspace(row[0])
    def open_in_workspace(self,path):
        """이미지 더블클릭 시 이미지를 먼저 연 뒤 성공한 경우에만 라이브러리 등록(미등록 시)과 작업 화면 전환을 수행합니다."""
        if not path or not self.paths_exist([path]):return False
        resolved=str(Path(path).resolve())
        was_hidden=resolved in getattr(self.owner,'removed_paths',set())
        loaded=self.owner.safe(lambda:self.owner.load(path))
        if loaded is not True:return False
        if not self.is_in_library(path):
            self.owner.add_paths([path],open_first=False)
            if was_hidden:
                self.owner.statusBar().showMessage('이전에 목록에서 제거했던 이미지를 라이브러리에 다시 표시하고 열었습니다.',5000)
        self.owner.workspace_mode.setCurrentIndex(1)
        return True
    def selection_changed(self,index,*args):
        self.preview_generation+=1;self.preview_timer.stop();self.preview_path=None;self.viewer.display(None);self.metadata.clear();self.positive.clear();self.negative.clear();self.meta_summary.setText('');self.meta_copy_button.setEnabled(False);self.meta_summary_row.hide()
        if not index.isValid():return
        row=self.proxy.data(index,Qt.ItemDataRole.UserRole);self.label.setText(row[0])
        if not row[2]:self.preview_path=row[0];self.preview_timer.start()
    def start_preview(self):
        if not self.active or not self.preview_path or self.owner.closing_requested:return
        if self.preview_job:self.preview_timer.start();return
        path=self.preview_path;token=self.preview_generation
        def read(job):
            try:
                stamp=file_stamp(path);info=inspect_image(path);image=load_image(path)
                if file_stamp(path)!=stamp:raise ValueError('읽는 중 파일이 변경되었습니다.')
                return image,info,None
            except Exception as exc:return None,None,str(exc)
        def ready(result):
            if not self.active or token!=self.preview_generation:return
            image,info,error=result
            if error:self.label.setText(path+'\n읽기 실패: '+error);return
            self.viewer.display(image);self.metadata.setPlainText(json_text(info));self.positive.setPlainText(info.get('positive',''));self.negative.setPlainText(info.get('negative',''));self.label.setText(f'{Path(path).name} · {image.width} × {image.height}\n{path}')
            summary=format_key_params_summary(info)
            self.meta_summary.setText(summary);self.meta_summary.setToolTip(summary);self.meta_copy_button.setEnabled(bool(summary));self.meta_summary_row.setVisible(bool(summary))
        job=self.owner.run_discovery('폴더 이미지 미리보기',read,ready);self.preview_job=job
        job.finished.connect(lambda:setattr(self,'preview_job',None) if self.preview_job is job else None)
    def icon(self,row):
        path=row[0]
        if path in self.icons:self.icons.move_to_end(path);return self.icons[path]
        if self.active:
            if path in self.pending:self.pending.move_to_end(path)
            else:
                self.pending[path]=None
                while len(self.pending)>128:self.pending.popitem(last=False)
            if not self.thumb_job and not self.timer.isActive():self.timer.start()
        return QIcon()
    def start_thumbnails(self):
        if not self.active or self.owner.closing_requested or self.thumb_job or not self.pending:return
        # 최근 뷰포트가 요청한 항목(LIFO)부터 처리해 빠른 스크롤 시 현재 화면 반응성을 높입니다.
        paths=[self.pending.popitem(last=True)[0] for _ in range(min(8,len(self.pending)))];token=self.generation;cache=self.cache
        known_bytes=self._cache_bytes
        def read(job):
            results=[];wrote_bytes=0
            for path in paths:
                if job.isInterruptionRequested():break
                try:
                    stamp=file_stamp(path)
                    target=_cache_target(path,stamp,cache)
                    existed=target.exists()
                    blob=thumbnail(path,stamp,cache)
                    if not existed and blob and target.exists():
                        try:wrote_bytes+=target.stat().st_size
                        except OSError:wrote_bytes+=len(blob)
                except Exception:blob=None
                results.append((path,blob))
            updated_bytes=known_bytes
            if wrote_bytes:
                if known_bytes is None or known_bytes+wrote_bytes>CACHE_BUDGET:
                    _,updated_bytes=prune_thumbnail_cache(cache)
                else:
                    updated_bytes=known_bytes+wrote_bytes
            return results,updated_bytes
        def ready(payload):
            results,updated_bytes=payload
            if updated_bytes is not None:self._cache_bytes=updated_bytes
            if token!=self.generation or not self.active:return
            for path,blob in results:
                pix=QPixmap()
                if blob:pix.loadFromData(blob)
                self.icons[path]=QIcon(pix);self.pending.pop(path,None)
                position=self.model.positions.get(path)
                if position is not None:
                    index=self.model.index(position,0);self.model.dataChanged.emit(index,index,[Qt.ItemDataRole.DecorationRole])
            while len(self.icons)>128:self.icons.popitem(last=False)
            self.view.viewport().update()
        job=self.owner.run_discovery('폴더 썸네일',read,ready);self.thumb_job=job
        def finish():
            if self.thumb_job is job:self.thumb_job=None
            if self.active and self.pending and not self.owner.closing_requested and not self.timer.isActive():self.timer.start()
        job.finished.connect(finish)
