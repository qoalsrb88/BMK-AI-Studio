"""Virtual item view with bounded, demand-decoded thumbnail cache."""
from collections import OrderedDict
from PySide6.QtCore import Qt,QAbstractListModel,QModelIndex,QSize,QSortFilterProxyModel,Signal,QItemSelectionModel,QTimer
from PySide6.QtGui import QPixmap,QIcon,QDrag
from PySide6.QtWidgets import QListView,QPushButton,QStyledItemDelegate,QStyleOptionViewItem
from .library_disk import ThumbnailPages,SearchJob
from .hints import paint_hint
from .cards import paint_card,caption_height

ROLE=Qt.ItemDataRole
RATING_ROLE=ROLE.UserRole+2
TITLE_ROLE=ROLE.UserRole+3

class LibraryCardDelegate(QStyledItemDelegate):
    """Thumbnail card: rounded hover/selection, two-line name, favourite badge, accent ring on the open image."""
    def paint(self,painter,option,index):
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index);icon=QIcon(opt.icon);title=index.data(TITLE_ROLE) or opt.text
        view=self.parent();path=index.data(ROLE.UserRole);rating=index.data(RATING_ROLE)
        badge=None if rating is None else '★'+(str(rating) if rating else '')
        current=bool(view.owner is not None and getattr(view.owner,'path',None) and str(view.owner.path)==path)
        pinned=bool(view.owner is not None and getattr(view.owner,'compare_path',None)==path)
        paint_card(painter,opt,option.rect,lambda p,area:icon.paint(p,area,Qt.AlignmentFlag.AlignCenter),title,badge,current,'A' if pinned else None)

class LibraryItem:
    def __init__(self,view,title,path):
        self.view=view;self.title=title;self.path=path;self.search=title.casefold();self.blob=b'';self.position=-1
    def text(self):return self.title
    def data(self,role):return self.path if role==ROLE.UserRole else self.title
    def icon(self):return self.view.records.thumbnail(self)
    def isHidden(self):return not self.view.proxy.mapFromSource(self.view.records.index(self.position)).isValid()
    def setSelected(self,on):
        index=self.view.proxy.mapFromSource(self.view.records.index(self.position))
        if index.isValid():self.view.selectionModel().select(index,QItemSelectionModel.SelectionFlag.Select if on else QItemSelectionModel.SelectionFlag.Deselect)

class LibraryModel(QAbstractListModel):
    def __init__(self,parent):
        super().__init__(parent);self.rows=[];self.icons=OrderedDict();self.decode_count=0
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.rows)
    def data(self,index,role=ROLE.DisplayRole):
        if not index.isValid() or not 0<=index.row()<len(self.rows):return None
        item=self.rows[index.row()]
        if role==ROLE.DisplayRole:
            # Accessible/text form keeps the star prefix; the card delegate draws TITLE_ROLE plus a badge instead.
            rating=self.parent().favorite_ratings.get(item.path)
            return ('★'+(str(rating) if rating else '')+' ' if rating is not None else '')+item.title
        if role==TITLE_ROLE:return item.title
        if role==RATING_ROLE:return self.parent().favorite_ratings.get(item.path)
        if role in (ROLE.UserRole,ROLE.ToolTipRole):return item.path
        if role==ROLE.DecorationRole:return self.thumbnail(item)
        if role==ROLE.SizeHintRole:
            view=self.parent();size=view.iconSize().height()
            return QSize(size+24,size+16+caption_height(view.fontMetrics())) if view.viewMode()==QListView.ViewMode.IconMode else QSize(150,size+14)
        if role==ROLE.UserRole+1:return item.search
    def thumbnail(self,item):
        if item.path in self.icons:
            self.icons.move_to_end(item.path);return self.icons[item.path]
        view=self.parent();blob=view.large.get(item.path) if view.large and view.iconSize().width()>160 else None
        if not blob:blob=view.pages.get(item.path) if view.pages else item.blob
        if not blob and view.small:blob=view.small.get(item.path)
        if not blob:return QIcon()
        pix=QPixmap();pix.loadFromData(blob);icon=QIcon(pix)
        self.icons[item.path]=icon;self.decode_count+=1
        if len(self.icons)>(64 if view.iconSize().width()>160 else 256):self.icons.popitem(last=False)
        return icon
    def append(self,item):
        index=len(self.rows);self.beginInsertRows(QModelIndex(),index,index)
        item.position=index;self.rows.append(item);self.endInsertRows()
    def append_many(self,items):
        if not items:return
        start=len(self.rows);self.beginInsertRows(QModelIndex(),start,start+len(items)-1)
        for offset,item in enumerate(items):item.position=start+offset
        self.rows.extend(items);self.endInsertRows()
    def set_transient_scope(self,paths,ordered=False):
        """유사/의미 검색 결과를 갤러리 필터로 적용하고, 필요 시 유사도 순서를 유지합니다."""
        ordered_list=list(dict.fromkeys(paths))
        self.transient_paths=set(ordered_list)
        self.transient_order={p:idx for idx,p in enumerate(ordered_list)} if ordered else None
        self.proxy.beginFilterChange();self.proxy.endFilterChange()
        if self.transient_order is not None:
            if self.proxy.sortColumn()==0:
                self.proxy.invalidate()
            else:
                self.proxy.sort(0,Qt.SortOrder.AscendingOrder)
        else:
            self.proxy.set_sort_key(self.proxy.sort_key)

    def clear_transient_scope(self):
        self.transient_paths=None
        self.transient_order=None
        self.proxy.beginFilterChange();self.proxy.endFilterChange()
        self.proxy.set_sort_key(self.proxy.sort_key)

    def remove_paths(self,paths):
        self.beginResetModel();self.rows=[item for item in self.rows if item.path not in paths]
        for i,item in enumerate(self.rows):item.position=i
        for path in paths:self.icons.pop(path,None)
        self.endResetModel()

def _parse_mtime_ns(stamp):
    if isinstance(stamp, str) and ':' in stamp:
        try:
            return int(stamp.split(':', 1)[0])
        except ValueError:
            return 0
    return 0


def _parse_sort_meta(stamp, searchable):
    """image_index의 stamp·searchable에서 JSON 1회 파싱으로 (mtime_ns, generated_date, pixels)를 추출합니다."""
    mtime_ns = _parse_mtime_ns(stamp)
    from .discovery import generated_date
    from .organize import field, metadata_record
    record = metadata_record(searchable)
    generated = generated_date(record) or ''
    pixels = int(field(record, 'pixels') or 0)
    return (mtime_ns, generated, pixels)


class SearchProxy(QSortFilterProxyModel):
    def __init__(self,parent):
        super().__init__(parent);self.words=[];self.accepted=None;self.sort_key='added'
    def set_sort_key(self,key):
        self.sort_key=key or 'added'
        view=self.parent()
        if view is not None:
            view.transient_order=None
        if self.sort_key=='added':
            self.sort(-1)
            return
        if self.sortColumn()==0:
            self.invalidate()
        else:
            self.sort(0,Qt.SortOrder.AscendingOrder)
    def lessThan(self,left,right):
        rows=self.sourceModel().rows
        a=rows[left.row()];b=rows[right.row()]
        view=self.parent()
        order=getattr(view,'transient_order',None)
        if order is not None:
            ra=order.get(a.path);rb=order.get(b.path)
            if ra!=rb:
                if ra is None:return False
                if rb is None:return True
                return ra<rb
        key=self.sort_key
        ta=a.title.casefold();tb=b.title.casefold()
        if key=='name_asc':
            return ta<tb
        if key=='name_desc':
            return ta>tb
        if key=='rating_desc':
            ra=view.favorite_ratings.get(a.path);rb=view.favorite_ratings.get(b.path)
            ka=(0 if ra is not None else 1,-(ra or 0),ta)
            kb=(0 if rb is not None else 1,-(rb or 0),tb)
            return ka<kb
        ma=view.sort_meta.get(a.path,(0,'',0));mb=view.sort_meta.get(b.path,(0,'',0))
        if key=='mtime_desc':
            ka=(0 if ma[0]>0 else 1,-ma[0],ta);kb=(0 if mb[0]>0 else 1,-mb[0],tb)
            return ka<kb
        if key=='mtime_asc':
            ka=(0 if ma[0]>0 else 1,ma[0],ta);kb=(0 if mb[0]>0 else 1,mb[0],tb)
            return ka<kb
        if key=='created_desc':
            if bool(ma[1])!=bool(mb[1]):return bool(ma[1])
            if ma[1]!=mb[1]:return ma[1]>mb[1]
            return ta<tb
        if key=='created_asc':
            if bool(ma[1])!=bool(mb[1]):return bool(ma[1])
            if ma[1]!=mb[1]:return ma[1]<mb[1]
            return ta<tb
        if key=='pixels_desc':
            ka=(0 if ma[2]>0 else 1,-ma[2],ta);kb=(0 if mb[2]>0 else 1,-mb[2],tb)
            return ka<kb
        return ta<tb
    def filterAcceptsRow(self,row,parent):
        if self.parent().transient_paths is not None and self.sourceModel().rows[row].path not in self.parent().transient_paths:return False
        if not self.words:return True
        if self.accepted is not None:return self.sourceModel().rows[row].path in self.accepted
        text=self.sourceModel().rows[row].search
        return all(word in text for word in self.words)

class LibraryView(QListView):
    itemClicked=Signal(object)
    removeRequested=Signal(str)
    removeSelectionRequested=Signal()
    searching=Signal(bool)
    def __init__(self,database=None,owner=None):
        super().__init__();self.records=LibraryModel(self);self.proxy=SearchProxy(self)
        self.database=database;self.owner=owner;self.pages=ThumbnailPages(database) if database else None
        self.query='';self.generation=0;self.search_job=None;self.search_jobs=[];self.stopped=False
        self.filters={}
        self.transient_paths=None
        self.transient_order=None
        from .large_thumbnails import LargeThumbnails
        from .small_thumbnails import SmallThumbnails
        self.large=LargeThumbnails(self) if database else None
        self.small=SmallThumbnails(self) if database else None
        self.setDragEnabled(True)
        self.favorite_ratings={};self.sort_meta={};self.wheel_remainder=0
        self._sort_meta_full=False;self._sort_meta_loading=False;self._sort_meta_gen=0;self._sort_meta_job=None;self._sort_meta_live=set()
        self._sort_meta_timer=QTimer(self);self._sort_meta_timer.setSingleShot(True);self._sort_meta_timer.setInterval(200);self._sort_meta_timer.timeout.connect(self._flush_sort_meta)
        self.search_timer=QTimer(self);self.search_timer.setSingleShot(True);self.search_timer.setInterval(100);self.search_timer.timeout.connect(self.start_search)
        self.proxy.setSourceModel(self.records);self.proxy.setFilterRole(ROLE.UserRole+1);self.setModel(self.proxy)
        self.setUniformItemSizes(True);self.setLayoutMode(QListView.LayoutMode.Batched);self.setBatchSize(200);self.setItemDelegate(LibraryCardDelegate(self))
        self.clicked.connect(lambda index:self.itemClicked.emit(self.records.rows[self.proxy.mapToSource(index).row()]))
        self.setMouseTracking(True)
        self.remove_button=QPushButton('×',self.viewport());self.remove_button.setFixedSize(26,26)
        self.remove_button.setAccessibleName('이 이미지를 목록에서 제거')
        self.remove_button.setToolTip('목록에서만 제거 · 원본 파일은 유지됩니다')
        self.remove_button.setStyleSheet(
            'QPushButton { padding:0; font-size:17px; font-weight:700; background:rgba(15,23,42,0.82); color:#f8fafc; '
            'border:1px solid rgba(148,163,184,0.45); border-radius:13px; } '
            'QPushButton:hover { background:#dc2626; border-color:#f87171; }'
        )
        self.remove_button.hide();self.hover_path=None
        self.remove_button.clicked.connect(self.remove_hovered)
        self.verticalScrollBar().valueChanged.connect(self.hide_remove)
        self.horizontalScrollBar().valueChanged.connect(self.hide_remove)
        self.proxy.modelReset.connect(self.hide_remove)
        self.proxy.layoutChanged.connect(self.hide_remove)
    def hide_remove(self,*args):
        self.remove_button.hide();self.hover_path=None
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.proxy.rowCount():return
        if self.search_pending:text='검색 중…'
        elif self.count()==0:text='라이브러리가 비어 있습니다.\n이미지나 폴더를 이 창에 드롭하거나 상단의 이미지 추가 / 폴더 추가를 누르세요.'
        else:text='조건에 맞는 이미지가 없습니다.\n검색어나 필터를 확인하거나 모두 해제를 누르세요.'
        paint_hint(self,text)
    def startDrag(self,actions):
        import json
        from PySide6.QtCore import QMimeData
        from .collection_drop import MIME
        paths=[item.path for item in self.selectedItems()]
        if not paths:return
        mime=QMimeData();mime.setData(MIME,json.dumps(paths).encode());drag=QDrag(self);drag.setMimeData(mime);drag.exec(Qt.DropAction.CopyAction)
    def mouseMoveEvent(self,event):
        super().mouseMoveEvent(event)
        index=self.indexAt(event.position().toPoint())
        if not index.isValid():self.hide_remove();return
        self.hover_path=index.data(ROLE.UserRole)
        rect=self.visualRect(index)
        self.remove_button.move(rect.right()-29,rect.top()+3);self.remove_button.show();self.remove_button.raise_()
    def leaveEvent(self,event):
        self.hide_remove();super().leaveEvent(event)
    def resizeEvent(self,event):
        self.hide_remove();super().resizeEvent(event)
        bar=getattr(self,'floating_batch_bar',None)
        if bar is not None and bar.isVisible():
            bar.reposition()
    def wheelEvent(self,event):
        # Ctrl+wheel resizes gallery thumbnails like the file browser; the large-preview strip keeps its fixed size.
        if event.modifiers()&Qt.KeyboardModifier.ControlModifier and self.owner and getattr(self.owner,'active_workspace',None)=='browse':
            self.wheel_remainder+=event.angleDelta().y() or event.pixelDelta().y()
            steps=int(self.wheel_remainder/120)
            if steps:
                anchor=self.indexAt(event.position().toPoint())
                self.wheel_remainder-=steps*120;slider=self.owner.thumbnail_slider;slider.setValue(slider.value()+steps*16)
                if anchor.isValid():self.scrollTo(anchor)
            event.accept();return
        super().wheelEvent(event)
    def keyPressEvent(self,event):
        # The keypad Del arrives with KeypadModifier; only user-held modifiers disable removal.
        mods=event.modifiers()&~Qt.KeyboardModifier.KeypadModifier
        if self.hasFocus() and mods==Qt.KeyboardModifier.NoModifier:
            if event.key()==Qt.Key.Key_Space and self.owner and hasattr(self.owner,'toggle_quick_look'):
                self.owner.toggle_quick_look();event.accept();return
            if event.key()==Qt.Key.Key_Delete:
                self.removeSelectionRequested.emit();event.accept();return
            if self.owner and Qt.Key.Key_0<=event.key()<=Qt.Key.Key_5 and self.selectionModel().hasSelection():
                self.owner.rate_selection(event.key()-Qt.Key.Key_0);event.accept();return
            if self.owner and event.modifiers()==Qt.KeyboardModifier.NoModifier and event.key()==Qt.Key.Key_F and self.selectionModel().hasSelection():
                self.owner.toggle_selection_favorite();event.accept();return
        super().keyPressEvent(event)
        if event.modifiers()==Qt.KeyboardModifier.NoModifier and event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right,Qt.Key.Key_Up,Qt.Key.Key_Down,Qt.Key.Key_Return):
            index=self.currentIndex()
            if index.isValid():
                item=self.records.rows[self.proxy.mapToSource(index).row()]
                if not self.owner or str(self.owner.path)!=item.path:self.itemClicked.emit(item)
    def remove_hovered(self):
        path=self.hover_path;self.hide_remove()
        if path:self.removeRequested.emit(path)
    def add_path(self,path,title):
        item=LibraryItem(self,title,path);self.records.append(item);return item
    def add_paths(self,entries):
        items=[LibraryItem(self,title,path) for path,title in entries]
        self.records.append_many(items);return items
    def add_references(self,references):
        self.records.beginResetModel()
        from pathlib import Path
        items=[]
        for path,stamp in references:
            item=LibraryItem(self,Path(path).name,path);item.position=len(self.records.rows);self.records.rows.append(item);items.append(item)
        self.records.endResetModel();return items
    def set_thumbnail_size(self,size):
        size=max(40,min(512,int(size)));self.hide_remove()
        if (self.iconSize().width()>160)!=(size>160):self.records.icons.clear()
        self.setIconSize(QSize(size,size))
        if size>160 and self.large and self.large.paused and not self.stopped:self.large.resume()
        elif size<=160 and self.large:self.large.pause()
        if self.records.rows:self.records.dataChanged.emit(self.records.index(0),self.records.index(len(self.records.rows)-1),[ROLE.SizeHintRole])
        self.doItemsLayout()
    def count(self):return len(self.records.rows)
    def item(self,index):return self.records.rows[index]
    def selectedItems(self):return [self.records.rows[self.proxy.mapToSource(i).row()] for i in self.selectionModel().selectedIndexes()]
    def update_item(self,item,search=None,blob=None):
        roles=[]
        if self.database:
            if blob is not None:self.pages.clear();self.records.icons.pop(item.path,None);roles.append(ROLE.DecorationRole)
            if blob is not None and self.large:self.large.invalidate(item.path)
            if blob is not None and self.small:self.small.invalidate(item.path)
        else:
            if search is not None:item.search=search.casefold();roles.append(ROLE.UserRole+1)
            if blob is not None:item.blob=blob;self.records.icons.pop(item.path,None);roles.append(ROLE.DecorationRole)
        index=self.records.index(item.position);self.records.dataChanged.emit(index,index,roles)
    def set_query(self,query):
        self.hide_remove()
        self.query=query
        if self.database:
            self.generation+=1;self.search_timer.stop()
            if self.search_job:self.search_job.requestInterruption()
            words=query.casefold().split() or ([''] if self.filters else [])
            if not words:
                self.proxy.beginFilterChange();self.proxy.words=[];self.proxy.accepted=None;self.proxy.endFilterChange()
                self.searching.emit(False);return
            # 기존 카드가 표시 중이면 새 DB 결과가 도착할 때까지 유지해 입력 중 0개 깜빡임을 방지합니다.
            if self.proxy.rowCount()==0:
                self.proxy.beginFilterChange();self.proxy.words=words;self.proxy.accepted=set();self.proxy.endFilterChange()
            if not self.stopped:self.search_timer.start();self.searching.emit(True);self.viewport().update()
            else:self.searching.emit(False)
            return
        self.proxy.beginFilterChange();self.proxy.words=query.casefold().split();self.proxy.endFilterChange()
    def refresh_query(self):
        if self.query.strip() or self.filters:self.set_query(self.query)
    @property
    def search_pending(self):
        # A stopped worker may still have queued result/finished signals on the UI thread.
        return self.search_timer.isActive() or bool(self.search_jobs)
    def start_search(self):
        if self.stopped or not (self.query.strip() or self.filters):return
        references=[(item.path,item.title) for item in self.records.rows]
        job=SearchJob(self.database,references,self.query,self.generation,self,filters=self.filters);self.search_job=job;self.search_jobs.append(job)
        if self.owner:self.owner.jobs.append(job)
        def result(payload):
            generation,matches=payload
            if generation!=self.generation:return
            words=self.query.casefold().split() or ([''] if self.filters else [])
            self.proxy.beginFilterChange();self.proxy.words=words;self.proxy.accepted=matches if words else None;self.proxy.endFilterChange();self.searching.emit(False)
        def failed(error):
            if job.generation==self.generation and self.owner:self.owner.statusBar().showMessage('목록 검색 실패: '+error)
        def finish():
            self.search_jobs.remove(job)
            if self.owner:self.owner.jobs.remove(job)
            if self.search_job is job:self.search_job=None
        job.result.connect(result);job.failed.connect(failed);job.finished.connect(finish);job.start()
    def stop_search(self):
        self.stopped=True;self.generation+=1;self.search_timer.stop();self.searching.emit(False)
        self._sort_meta_timer.stop();self._sort_meta_gen+=1;self._sort_meta_loading=False
        if self._sort_meta_job:self._sort_meta_job.requestInterruption()
        if self.large:self.large.pause()
        if self.small:self.small.pause()
        for job in self.search_jobs:job.requestInterruption()
    def resume_search(self):
        self.stopped=False;self.set_query(self.query)
        if self.large:self.large.resume()
        if self.small:self.small.resume()
    def clear_thumbnail_caches(self):
        if self.pages:self.pages.clear()
        self.records.icons.clear()
        if self.large:self.large.cache.clear();self.large.pending.clear();self.large.failed.clear()
        if self.small:self.small.clear()
        self.viewport().update()
    def set_transient_scope(self,paths,ordered=False):
        """유사/의미 검색 결과를 갤러리 필터로 적용하고, 필요 시 유사도 순서를 유지합니다."""
        ordered_list=list(dict.fromkeys(paths))
        self.transient_paths=set(ordered_list)
        self.transient_order={p:idx for idx,p in enumerate(ordered_list)} if ordered else None
        self.proxy.beginFilterChange();self.proxy.endFilterChange()
        if self.transient_order is not None:
            if self.proxy.sortColumn()==0:
                self.proxy.invalidate()
            else:
                self.proxy.sort(0,Qt.SortOrder.AscendingOrder)
        else:
            self.proxy.set_sort_key(self.proxy.sort_key)

    def clear_transient_scope(self):
        self.transient_paths=None
        self.transient_order=None
        self.proxy.beginFilterChange();self.proxy.endFilterChange()
        self.proxy.set_sort_key(self.proxy.sort_key)

    def remove_paths(self,paths):
        drop=set(paths)
        for p in drop:self.sort_meta.pop(p,None)
        self.records.remove_paths(drop)
    def seed_mtime_meta(self,references,reset_full=False):
        """기동 시 추가 DB 조회·JSON 파싱 없이 stamp만으로 mtime_ns를 채웁니다."""
        if reset_full:
            self._sort_meta_full=False
        for path,stamp in references:
            mtime=_parse_mtime_ns(stamp)
            prev=self.sort_meta.get(path)
            self.sort_meta[path]=(mtime,prev[1],prev[2]) if prev else (mtime,'',0)
    def ensure_sort_meta(self,key=None):
        """생성일·해상도 정렬이 처음 필요할 때만 백그라운드 워커에서 image_index를 1회 적재합니다."""
        active=key or self.proxy.sort_key
        if active not in ('created_desc','created_asc','pixels_desc'):return
        if self._sort_meta_full or self._sort_meta_loading or not self.database or self.stopped:return
        self._sort_meta_gen+=1;gen=self._sort_meta_gen
        self._sort_meta_loading=True;self._sort_meta_live=set()
        database=self.database
        def read(job):
            from contextlib import closing
            from .core import connect_db, has_image_index_meta
            loaded={}
            with closing(connect_db(database,wal=False)) as db:
                db.execute('BEGIN')
                try:
                    if has_image_index_meta(db):
                        for path,mtime_ns,gen_date,pixels in db.execute(
                            'SELECT m.path,m.mtime_ns,m.generated_date,m.pixels '
                            'FROM image_index i '
                            'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'WHERE i.path NOT IN (SELECT path FROM library_hidden)'
                        ):
                            if job.isInterruptionRequested():return None
                            loaded[path]=(mtime_ns if mtime_ns is not None else 0,gen_date or '',int(pixels or 0))
                        for path,stamp,searchable in db.execute(
                            'SELECT i.path,i.stamp,i.searchable '
                            'FROM image_index i '
                            'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'WHERE m.path IS NULL AND i.path NOT IN (SELECT path FROM library_hidden)'
                        ):
                            if job.isInterruptionRequested():return None
                            loaded[path]=_parse_sort_meta(stamp,searchable)
                    else:
                        for path,stamp,searchable in db.execute(
                            'SELECT path,stamp,searchable FROM image_index WHERE path NOT IN (SELECT path FROM library_hidden)'
                        ):
                            if job.isInterruptionRequested():return None
                            loaded[path]=_parse_sort_meta(stamp,searchable)
                finally:
                    if db.in_transaction:db.rollback()
            return loaded
        def ready(loaded):
            if gen!=self._sort_meta_gen or self.stopped or loaded is None:return
            live=self._sort_meta_live
            for path,value in loaded.items():
                if path not in live:
                    self.sort_meta[path]=value
            self._sort_meta_full=True
            if self.proxy.sort_key in ('created_desc','created_asc','pixels_desc'):
                self.proxy.invalidate()
        if self.owner and hasattr(self.owner,'run_discovery'):
            job=self.owner.run_discovery('정렬 정보 준비',read,ready)
            self._sort_meta_job=job
            def finish():
                if self._sort_meta_job is job:
                    self._sort_meta_job=None
                    self._sort_meta_loading=False
            job.finished.connect(finish)
        else:
            self._sort_meta_loading=False
    def _flush_sort_meta(self):
        if self.stopped:return
        if self.proxy.sort_key in ('mtime_desc','mtime_asc','created_desc','created_asc','pixels_desc'):
            self.proxy.invalidate()
    def update_sort_meta(self,path,stamp,searchable):
        key=str(path)
        self.sort_meta[key]=_parse_sort_meta(stamp,searchable)
        if self._sort_meta_loading:
            self._sort_meta_live.add(key)
        if self.proxy.sort_key in ('mtime_desc','mtime_asc','created_desc','created_asc','pixels_desc') and not self.stopped:
            self._sort_meta_timer.start()
