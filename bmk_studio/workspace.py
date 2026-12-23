"""Browsing, selection and personal organization UI; no source-file mutations."""
import json
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QPushButton,
    QLineEdit,QCheckBox,QInputDialog,QMenu,QListView,QDialog,QListWidget,QListWidgetItem,QPlainTextEdit,QDialogButtonBox)
from .organize import set_favorites,set_rating
from .section import Section
from .chips import ChipRow, flow
from .cards import caption_height
from .ui_helpers import fit_to_screen
from . import shell_actions

def filmstrip_height(view,thumb_size=96):
    """폰트 메트릭·DPI·가로 스크롤바 높이를 반영해 필름스트립 1줄 높이를 동적으로 계산합니다."""
    card_h=int(thumb_size)+16+caption_height(view.fontMetrics())
    bar_h=max(12,view.horizontalScrollBar().sizeHint().height())
    frame=view.frameWidth()*2+10
    return card_h+bar_h+frame

def line(*widgets):
    host=QWidget();layout=QHBoxLayout(host);layout.setContentsMargins(0,0,0,0)
    for widget in widgets:layout.addWidget(widget)
    return host

def action(text,callback):
    widget=QPushButton(text);widget.clicked.connect(callback);return widget

def bar(*items):
    """Toolbar row: widgets keep their natural width and stay vertically centered; None inserts a stretch; (widget, n) gives that widget stretch n."""
    host=QWidget();layout=QHBoxLayout(host);layout.setContentsMargins(0,0,0,0);layout.setSpacing(8)
    for item in items:
        if item is None:layout.addStretch(1)
        elif isinstance(item,tuple):layout.addWidget(item[0],item[1],Qt.AlignmentFlag.AlignVCenter)
        else:layout.addWidget(item,0,Qt.AlignmentFlag.AlignVCenter)
    return host

# Library panes: filters, cards, info panel. The info panel default leaves room for its tab titles.
SIDEBAR_WIDTH=256
PANES=(256,728,480)


class TrackedJobs(list):
    """백그라운드 작업 목록이 변경될 때마다 상태바 갱신을 자동 예약하는 list 서브클래스."""
    def __init__(self, on_change):
        super().__init__()
        self._on_change = on_change
    def append(self, item):
        super().append(item); self._on_change()
    def extend(self, items):
        super().extend(items); self._on_change()
    def insert(self, index, item):
        super().insert(index, item); self._on_change()
    def remove(self, item):
        super().remove(item); self._on_change()
    def pop(self, index=-1):
        result = super().pop(index); self._on_change(); return result
    def clear(self):
        super().clear(); self._on_change()
    def __delitem__(self, index):
        super().__delitem__(index); self._on_change()
    def __setitem__(self, index, value):
        super().__setitem__(index, value); self._on_change()

class WorkspaceMixin:
    def viewer_menu(self,parent):
        menu=QMenu(parent)
        for label,callback in [
            ('원본 보기',self.show_original),
            ('작업본 보기',self.show_current),
            ('전후 비교',self.compare_images),
            ('편집 초기화 (원본으로)',self.reset_edits),
            ('빠른 내보내기 (Ctrl+Shift+E)',self.quick_export_image),
            ('내보내기 형식 / 품질 설정…',self.export_options_dialog),
            ('이미지 복사',self.copy_image),
            ('원본 파일 복사',self.copy_file),
            ('편집 작업 보관',self.save_edit_session),
            ('보관한 편집 작업 열기',self.open_edit_sessions),
        ]:menu.addAction(label,callback)
        return menu

    def pin_compare(self):
        if not self.path:
            self.pin_button.setChecked(bool(getattr(self,'compare_path',None)))
            return
        target=str(self.path)
        if getattr(self,'compare_path',None)==target:
            self.compare_path=None
            self.pin_button.setText('A 고정');self.pin_button.setChecked(False);self.pin_button.setToolTip('현재 이미지를 비교 기준 A로 고정')
            self.compare_button.setToolTip('A 고정 이미지와 비교하거나 2장 선택 시 즉시 비교')
            self.library.viewport().update()
            self.statusBar().showMessage('A 고정을 해제했습니다.',4000);return
        self.compare_path=target;self.pin_button.setText('A 고정됨');self.pin_button.setChecked(True);self.pin_button.setToolTip('A 고정됨: '+target+' (다시 누르면 해제)')
        self.compare_button.setText('A/B 비교');self.compare_button.setToolTip('A: '+target)
        self.library.viewport().update()
        self.statusBar().showMessage('A 고정: '+self.path.name+' · 다른 이미지를 선택하고 A/B 비교를 누르세요.',5000)

    def compare_selection(self):
        selected=self.selection_paths()
        if len(selected)==2 and selected[0]!=selected[1]:
            first,second=selected[0],selected[1];mode='selection'
        else:
            first=getattr(self,'compare_path',None);second=str(self.path) if self.path else None;mode='pinned'
        if not first or not second or first==second:
            self.statusBar().showMessage('이미지 2장을 다중 선택하거나 A를 고정한 뒤 다른 이미지 B를 선택하세요.');return
        missing=[p for p in (first,second) if not Path(p).is_file()]
        if missing:
            names=', '.join(Path(p).name for p in missing)
            self.error(f'원본 파일을 찾을 수 없어 비교할 수 없습니다: {names}\n목록에서 제거하거나 이동한 원본을 재연결하세요.');return
        from .core import inspect_image,load_image,file_stamp
        from .compare_browser import BrowserCompareDialog
        token=getattr(self,'_compare_gen',0)+1;self._compare_gen=token
        def read():
            result=[]
            for path in (first,second):
                stamp=file_stamp(path);info=inspect_image(path);image=load_image(path);image.thumbnail((2048,2048))
                if file_stamp(path)!=stamp:raise ValueError('비교 이미지를 읽는 중 파일이 변경되었습니다.')
                result.append((path,info,image))
            return result
        def show(result):
            if self.closing_requested or getattr(self,'_compare_gen',0)!=token:return
            if mode=='pinned' and (str(self.path)!=second or getattr(self,'compare_path',None)!=first):return
            if mode=='selection' and self.selection_paths()!=[first,second]:return
            BrowserCompareDialog(*result,self).exec()
        self.task(read,show)

    def apply_library_sort(self,*args):
        if not hasattr(self,'library') or not hasattr(self,'sort_order'):return
        key=self.sort_order.currentData() or 'added'
        self.library.proxy.set_sort_key(key)
        self.library.ensure_sort_meta(key)

    def refresh_inspector_organize(self):
        if not hasattr(self,'inspector_fav_btn'):return
        path_str=str(self.path) if self.path else ''
        has_image=bool(path_str)
        self.inspector_fav_btn.setEnabled(has_image)
        for btn in self.inspector_star_buttons:btn.setEnabled(has_image)
        if not has_image:
            self.inspector_fav_btn.setChecked(False);self.inspector_fav_btn.setText('☆ 즐겨찾기')
            for i,btn in enumerate(self.inspector_star_buttons,1):btn.setText('☆');btn.setChecked(False)
            self.inspector_collections.set_chips([])
            return
        rating=self.library.favorite_ratings.get(path_str)
        is_fav=rating is not None
        self.inspector_fav_btn.setChecked(is_fav)
        self.inspector_fav_btn.setText('★ 즐겨찾기' if is_fav else '☆ 즐겨찾기')
        for i,btn in enumerate(self.inspector_star_buttons,1):
            filled=is_fav and rating>=i
            btn.setText('★' if filled else '☆');btn.setChecked(bool(is_fav and rating==i))
        names=[r[0] for r in self.store.db.execute('SELECT name FROM collection_items WHERE path=? ORDER BY name',(path_str,))]
        self.inspector_collections.set_chips([(name,lambda n=name:self.remove_current_collection(n)) for name in names])

    def toggle_current_favorite(self):
        if not self.path:return
        path_str=str(self.path);on=path_str not in self.library.favorite_ratings
        set_favorites(self.store.db,[path_str],on);self.refresh_favorite_badges();self.library.refresh_query();self.update_workspace_status()
        self.statusBar().showMessage('즐겨찾기에 추가했습니다.' if on else '즐겨찾기를 해제했습니다.',4000)

    def rate_current_image(self,stars):
        if not self.path:return
        path_str=str(self.path);current=self.library.favorite_ratings.get(path_str)
        target=0 if current==stars else stars
        set_rating(self.store.db,[path_str],target);self.refresh_favorite_badges();self.library.refresh_query();self.update_workspace_status()
        self.statusBar().showMessage('별점을 해제했습니다.' if target==0 else f'★{target} 별점을 적용했습니다.',4000)

    def remove_current_collection(self,name):
        if not self.path:return
        path_str=str(self.path)
        with self.store.db:
            self.store.db.execute('DELETE FROM collection_items WHERE name=? AND path=?',(name,path_str))
        self.library.refresh_query();self.refresh_inspector_organize()
        self.statusBar().showMessage(f'"{name}" 컬렉션에서 해제했습니다.',4000)

    def add_section(self,layout,key,title,expanded=True):
        """Collapsible group; its open/closed state is remembered per key in the appearance settings."""
        section=Section(key,title,expanded);self.sections[key]=section;section.toggled.connect(self.remember_section);layout.addWidget(section);return section

    def remember_section(self,key,expanded):
        if not hasattr(self,'appearance'):return
        state=dict(self.appearance.get('sections') or {})
        if state.get(key)==expanded:return
        state[key]=expanded;self.appearance['sections']=state;self.store.state('appearance',self.appearance)

    def build_browser_controls(self,layout):
        self.sections={}
        self.scope=QComboBox()
        for label,key in [('전체 이미지 정보','all'),('파일명','filename'),('원본 프롬프트','positive'),('원본 네거티브','negative'),('작업 텍스트','work'),('추정 태그','tags'),('VLM 보강','vlm')]:self.scope.addItem(label,key)
        self.filter_panel=QWidget();form=QVBoxLayout(self.filter_panel);form.setContentsMargins(0,0,0,0)
        self.source_filter=QLineEdit();self.source_filter.setPlaceholderText('출처에 포함된 말 (예: ComfyUI)')
        self.models_filter=QLineEdit();self.models_filter.setPlaceholderText('기록된 모델·LoRA 이름');self.models_filter.setToolTip('ComfyUI 그래프에 기록된 후보도 포함합니다. 실제 실행 분기를 확정하지 않습니다.')
        self.pixels_filter=QComboBox()
        for label,value in [('모든 해상도',0),('1 MP 이상',1000000),('4 MP 이상',4000000),('16 MP 이상',16000000)]:self.pixels_filter.addItem(label,value)
        self.days_filter=QComboBox()
        for label,value in [('파일 수정일 전체',0),('파일 수정일 최근 7일',7),('파일 수정일 최근 30일',30)]:self.days_filter.addItem(label,value)
        self.aspect_filter=QComboBox()
        for label,key in [('모든 종횡비',''),('세로','portrait'),('가로','landscape'),('정사각','square'),('크기 정보 없음','unknown')]:self.aspect_filter.addItem(label,key)
        self.tagged_filter=QComboBox()
        for label,key in [('태깅 여부 전체',''),('태깅 완료','yes'),('미태깅','no')]:self.tagged_filter.addItem(label,key)
        self.favorite_filter=QCheckBox('즐겨찾기만')
        self.rating_filter=QComboBox();self.rating_filter.addItem('개인 별점 전체',0)
        for n in range(1,6):self.rating_filter.addItem(f'★ {n} 이상',n)
        for widget in (self.source_filter,self.models_filter,self.aspect_filter,self.pixels_filter,self.days_filter,self.tagged_filter,self.favorite_filter,self.rating_filter):form.addWidget(widget)
        self.filter_panel.hide();toggle=action('상세 필터',lambda:self.filter_panel.setVisible(not self.filter_panel.isVisible()))
        # 1클릭 빠른 필터 필 (상세 필터와 양방향 동기화)
        self._quick_fav_pill=QPushButton('★ 즐겨찾기');self._quick_fav_pill.setCheckable(True);self._quick_fav_pill.setProperty('pillToggle','amber')
        self._quick_fav_pill.setCursor(Qt.CursorShape.PointingHandCursor);self._quick_fav_pill.setToolTip('즐겨찾기 이미지만 보기')
        self._quick_tagged_pill=QPushButton('태깅됨');self._quick_tagged_pill.setCheckable(True);self._quick_tagged_pill.setProperty('pillToggle','true')
        self._quick_tagged_pill.setCursor(Qt.CursorShape.PointingHandCursor);self._quick_tagged_pill.setToolTip('태깅 완료 이미지만 보기')
        self._quick_portrait_pill=QPushButton('세로');self._quick_portrait_pill.setCheckable(True);self._quick_portrait_pill.setProperty('pillToggle','true')
        self._quick_portrait_pill.setCursor(Qt.CursorShape.PointingHandCursor);self._quick_portrait_pill.setToolTip('세로 비율 이미지만 보기')
        self._quick_landscape_pill=QPushButton('가로');self._quick_landscape_pill.setCheckable(True);self._quick_landscape_pill.setProperty('pillToggle','true')
        self._quick_landscape_pill.setCursor(Qt.CursorShape.PointingHandCursor);self._quick_landscape_pill.setToolTip('가로 비율 이미지만 보기')
        self._quick_fav_pill.clicked.connect(lambda checked:self.favorite_filter.setChecked(checked))
        self._quick_tagged_pill.clicked.connect(lambda checked:self.tagged_filter.setCurrentIndex(max(0,self.tagged_filter.findData('yes' if checked else ''))))
        self._quick_portrait_pill.clicked.connect(lambda checked:self.aspect_filter.setCurrentIndex(max(0,self.aspect_filter.findData('portrait' if checked else ''))))
        self._quick_landscape_pill.clicked.connect(lambda checked:self.aspect_filter.setCurrentIndex(max(0,self.aspect_filter.findData('landscape' if checked else ''))))
        self.quick_filter_row=flow(self._quick_fav_pill,self._quick_tagged_pill,self._quick_portrait_pill,self._quick_landscape_pill)
        # Active conditions show as removable chips under the search field.
        self.filter_chips=ChipRow('전체 이미지')
        self.add_section(layout,'search','검색').add(self.search,self.scope,self.quick_filter_row,self.filter_chips,line(toggle,action('모두 해제',self.clear_browser_filters)),self.filter_panel)
        self.collection_filter=QComboBox();self.refresh_collections()
        self.add_section(layout,'collections','컬렉션').add(self.collection_filter,line(action('컬렉션 만들기',self.new_collection),action('관리',self.collection_menu)))
        self.saved_search=QComboBox();self.saved_search.addItem('저장된 검색 선택',None);self.refresh_saved_searches()
        self.add_section(layout,'saved','저장된 검색').add(self.saved_search,line(action('검색 저장',self.save_search),action('검색 삭제',self.delete_search)))
        self.scope.currentIndexChanged.connect(self.apply_browser_filters)
        self.source_filter.textChanged.connect(self.apply_browser_filters)
        self.models_filter.textChanged.connect(self.apply_browser_filters)
        for combo in (self.aspect_filter,self.pixels_filter,self.days_filter,self.tagged_filter,self.rating_filter,self.collection_filter):combo.currentIndexChanged.connect(self.apply_browser_filters)
        self.favorite_filter.toggled.connect(self.apply_browser_filters)
        self.saved_search.activated.connect(self.restore_search)
        self.build_discovery_controls(layout)

    def browser_filters(self):
        values={'scope':self.scope.currentData(),'source':self.source_filter.text().strip(),'aspect':self.aspect_filter.currentData(),
                'models':self.models_filter.text().strip(),'pixels':self.pixels_filter.currentData(),'days':self.days_filter.currentData(),
                'tagged':self.tagged_filter.currentData(),'favorite':self.favorite_filter.isChecked(),'rating':self.rating_filter.currentData(),'collection':self.collection_filter.currentData()}
        return {key:value for key,value in {**values,**self.date_filters}.items() if value and value!='all'}

    def apply_browser_filters(self,*args):
        if not hasattr(self,'library'):return
        self.library.filters=self.browser_filters();self.library.set_query(self.search.text())
        chips=[]
        if self.search.text().strip():chips.append(('검색: '+self.search.text(),self.search.clear))
        if self.scope.currentData()!='all':chips.append((self.scope.currentText(),lambda:self.scope.setCurrentIndex(0)))
        if self.source_filter.text().strip():chips.append(('출처: '+self.source_filter.text().strip(),self.source_filter.clear))
        if self.models_filter.text().strip():chips.append(('모델·LoRA 후보: '+self.models_filter.text().strip(),self.models_filter.clear))
        for widget in (self.aspect_filter,self.pixels_filter,self.days_filter,self.tagged_filter,self.rating_filter,self.collection_filter):
            if widget.currentData():chips.append((widget.currentText(),lambda combo=widget:combo.setCurrentIndex(0)))
        if self.favorite_filter.isChecked():chips.append(('즐겨찾기',lambda:self.favorite_filter.setChecked(False)))
        if self.date_filters:chips.append((('생성일' if self.date_filters.get('date_kind')=='generated' else '수정일')+' '+('미상' if self.date_filters.get('date_unknown') else self.date_filters.get('date_from','')+' ~ '+self.date_filters.get('date_to','')),self.clear_date_filter))
        if self.library.transient_paths is not None:chips.append((f'발견 결과 {len(self.library.transient_paths)}개 안에서 검색',self.clear_transient_scope))
        self.filter_chips.set_chips(chips)
        if hasattr(self,'_quick_fav_pill'):
            self._quick_fav_pill.setChecked(self.favorite_filter.isChecked())
            self._quick_tagged_pill.setChecked(self.tagged_filter.currentData()=='yes')
            self._quick_portrait_pill.setChecked(self.aspect_filter.currentData()=='portrait')
            self._quick_landscape_pill.setChecked(self.aspect_filter.currentData()=='landscape')

    def clear_date_filter(self):
        self.date_filters={};self.apply_browser_filters()

    def clear_transient_scope(self):
        self.library.clear_transient_scope();self.apply_browser_filters()

    def clear_browser_filters(self):
        self.date_filters={};self.library.clear_transient_scope()
        self.source_filter.clear();self.models_filter.clear();self.search.clear();self.favorite_filter.setChecked(False);self.saved_search.setCurrentIndex(0)
        for widget in (self.scope,self.aspect_filter,self.pixels_filter,self.days_filter,self.tagged_filter,self.rating_filter,self.collection_filter):widget.setCurrentIndex(0)
        self.apply_browser_filters()

    def refresh_collections(self):
        selected=self.collection_filter.currentData();self.collection_filter.blockSignals(True);self.collection_filter.clear();self.collection_filter.addItem('모든 컬렉션',None)
        for name, in self.store.db.execute('SELECT name FROM collections ORDER BY name'):self.collection_filter.addItem(name,name)
        self.collection_filter.setCurrentIndex(max(0,self.collection_filter.findData(selected)));self.collection_filter.blockSignals(False)
        if hasattr(self,'collection_drop'):
            self.collection_drop.clear();self.collection_drop.addItems([name for name, in self.store.db.execute('SELECT name FROM collections ORDER BY name')])
            self.collection_drop.setVisible(self.collection_drop.count()>0)
        self.refresh_inspector_organize()

    def new_collection(self):
        name,ok=QInputDialog.getText(self,'컬렉션 만들기','이름 (원본 파일 위치는 유지됩니다)')
        if ok and name.strip():
            with self.store.db:self.store.db.execute('INSERT OR IGNORE INTO collections VALUES(?)',(name.strip(),))
            self.refresh_collections();self.statusBar().showMessage('컬렉션 생성 완료 · 이미지 선택 후 추가하거나 드롭 영역으로 드래그하세요.',5000)

    def collection_menu(self):
        name=self.collection_filter.currentData()
        menu=QMenu(self)
        if name:
            menu.addAction('선택 이미지를 이 컬렉션에서 빼기',lambda:self.assign_collection(name,False))
            menu.addAction('컬렉션 이름 변경',lambda:self.rename_collection(name))
            menu.addAction('컬렉션 삭제 · 원본 유지',lambda:self.delete_collection(name))
        if self.store.state('last_deleted_collection'):menu.addAction('마지막 컬렉션 삭제 복원',self.undo_deleted_collection)
        if not menu.actions():self.statusBar().showMessage('관리할 컬렉션을 먼저 선택하세요.');return
        menu.exec(self.cursor().pos())

    def rename_collection(self,old):
        name,ok=QInputDialog.getText(self,'컬렉션 이름 변경','이름',text=old)
        if not ok or not name.strip() or name.strip()==old:return
        name=name.strip()
        if self.store.db.execute('SELECT 1 FROM collections WHERE name=?',(name,)).fetchone():self.error('이미 같은 이름의 컬렉션이 있습니다.');return
        with self.store.db:
            self.store.db.execute('UPDATE collections SET name=? WHERE name=?',(name,old));self.store.db.execute('UPDATE collection_items SET name=? WHERE name=?',(name,old))
        searches=self.store.state('saved_searches') or {}
        for value in searches.values():
            if value.get('filters',{}).get('collection')==old:value['filters']['collection']=name
        self.store.state('saved_searches',searches);self.refresh_collections();self.collection_filter.setCurrentIndex(self.collection_filter.findData(name))

    def selection_paths(self):return [item.path for item in self.library.selectedItems()]

    def selection_menu(self):
        menu=self.build_selection_menu()
        if menu is None:return
        try:menu.exec(self.cursor().pos())
        finally:menu.deleteLater()

    def build_selection_menu(self,context_path=None):
        paths=self.selection_paths()
        if not paths:return
        if context_path is None:
            current=self.library.currentIndex().data(Qt.ItemDataRole.UserRole)
            context_path=current if current in paths else paths[0]
        menu=QMenu(self)
        menu.addAction('즐겨찾기 추가',lambda:self.mark_favorite(True));menu.addAction('즐겨찾기 해제 (별점도 해제)',lambda:self.mark_favorite(False))
        ratings=menu.addMenu('개인 별점 · 모델 rating과 별개')
        for n in range(6):ratings.addAction('별점 해제' if n==0 else '★'*n,lambda checked=False,value=n:self.rate_selection(value))
        collections=menu.addMenu('컬렉션에 추가')
        for name, in self.store.db.execute('SELECT name FROM collections ORDER BY name'):collections.addAction(name,lambda checked=False,value=name:self.assign_collection(value,True))
        if not collections.actions():collections.addAction('왼쪽에서 컬렉션을 먼저 만드세요').setEnabled(False)
        menu.addSeparator();menu.addAction('태깅 대기열에 추가',self.enqueue_selected)
        remove=menu.addAction('목록에서 제거 · 원본 유지',self.remove_library_selection);remove.setShortcut(QKeySequence('Del'));remove.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        menu.addSeparator();exists=Path(context_path).is_file()
        menu.addAction('기본 앱으로 열기',lambda:self.open_library_external(paths[0],shell_actions.open_default)).setEnabled(len(paths)==1 and Path(paths[0]).is_file())
        menu.addAction('탐색기에서 위치 열기',lambda:self.open_library_external(context_path,shell_actions.reveal_in_explorer)).setEnabled(exists)
        menu.addAction('파일 탐색 탭에서 이 폴더 열기',lambda:self.open_library_folder(context_path)).setEnabled(exists)
        menu.addAction('경로 복사',lambda:self.copy_library_paths(paths));menu.addAction('파일명 복사',lambda:self.copy_library_paths(paths,True))
        return menu

    def build_library_background_menu(self):
        menu=QMenu(self);select=menu.addAction('모두 선택',self.library.selectAll);select.setShortcut(QKeySequence('Ctrl+A'));select.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        select.setEnabled(self.library.proxy.rowCount()>0)
        menu.addAction('목록 제거 되돌리기',self.undo_library_removal).setEnabled(bool(self.removal_history))
        menu.addAction('원본 없는 항목 정리…',self.clean_missing_library_items).setEnabled(self.library.count()>0)
        return menu

    def library_context_menu(self,position):
        index=self.library.indexAt(position)
        if index.isValid():
            shell_actions.select_for_context(self.library,index);menu=self.build_selection_menu(index.data(Qt.ItemDataRole.UserRole))
        else:menu=self.build_library_background_menu()
        if menu is None:return
        try:menu.exec(self.library.viewport().mapToGlobal(position))
        finally:menu.deleteLater()

    def open_library_external(self,path,callback):
        if not callback(path):self.statusBar().showMessage('파일을 찾을 수 없습니다: '+Path(path).name,5000)

    def open_library_folder(self,path):
        if not Path(path).is_file():self.statusBar().showMessage('파일을 찾을 수 없습니다: '+Path(path).name,5000);return
        self.main_tabs.setCurrentIndex(0);self.disk_browser.navigate(str(Path(path).parent))

    def copy_library_paths(self,paths,names=False):
        count=shell_actions.copy_paths(paths,names=names);self.statusBar().showMessage(f'{"파일명" if names else "경로"} {count}개를 복사했습니다.',4000)

    def mark_favorite(self,on):
        paths=self.selection_paths()
        if not paths:return
        set_favorites(self.store.db,paths,on);self.refresh_favorite_badges();self.library.refresh_query();self.update_workspace_status()
        self.statusBar().showMessage(f'{len(paths)}개 즐겨찾기 '+('추가' if on else '해제'),4000)

    def toggle_selection_favorite(self):
        paths=self.selection_paths()
        if not paths:return
        self.mark_favorite(not all(path in self.library.favorite_ratings for path in paths))

    def rate_selection(self,n):
        paths=self.selection_paths()
        if not paths:return
        set_rating(self.store.db,paths,n);self.refresh_favorite_badges();self.library.refresh_query();self.update_workspace_status()
        self.statusBar().showMessage(f'{len(paths)}개 별점 해제' if n==0 else f'{len(paths)}개 ★{n} 적용',4000)

    def refresh_favorite_badges(self):
        self.library.favorite_ratings=dict(self.store.db.execute('SELECT path,rating FROM favorites'))
        if self.library.count():self.library.records.dataChanged.emit(self.library.records.index(0),self.library.records.index(self.library.count()-1),[Qt.ItemDataRole.DisplayRole])
        if self.library.proxy.sort_key=='rating_desc':self.library.proxy.invalidate()
        self.refresh_inspector_organize()

    def assign_collection(self,name,on):
        paths=self.selection_paths()
        with self.store.db:
            sql='INSERT OR IGNORE INTO collection_items VALUES(?,?)' if on else 'DELETE FROM collection_items WHERE name=? AND path=?'
            self.store.db.executemany(sql,[(name,path) for path in paths])
        self.library.refresh_query();self.refresh_inspector_organize();self.statusBar().showMessage(f'{len(paths)}개 · {name} '+('추가' if on else '소속 해제'),4000)

    def refresh_saved_searches(self):
        self.saved_search.clear();self.saved_search.addItem('저장된 검색 선택',None)
        for name in sorted(self.store.state('saved_searches') or {}):self.saved_search.addItem(name,name)

    def save_search(self):
        name,ok=QInputDialog.getText(self,'검색 저장','새 검색 이름')
        if not ok or not name.strip():return
        values=self.store.state('saved_searches') or {};name=name.strip()
        if name in values:self.error('같은 이름이 있습니다. 다른 이름으로 저장하세요.');return
        values[name]={'query':self.search.text(),'filters':self.browser_filters()};self.store.state('saved_searches',values);self.refresh_saved_searches()

    def delete_search(self):
        name=self.saved_search.currentData();values=self.store.state('saved_searches') or {}
        if name in values:values.pop(name);self.store.state('saved_searches',values);self.refresh_saved_searches()

    def restore_search(self,*args):
        value=(self.store.state('saved_searches') or {}).get(self.saved_search.currentData())
        if not value:return
        self.set_browser_state(value)

    def set_browser_state(self,value):
        filters=value.get('filters',{});self.search.setText(value.get('query',''));self.source_filter.setText(filters.get('source',''));self.models_filter.setText(filters.get('models',''));self.favorite_filter.setChecked(bool(filters.get('favorite')))
        self.date_filters={key:filters[key] for key in ('date_kind','date_from','date_to','date_unknown') if key in filters}
        name=filters.get('collection')
        if name and self.collection_filter.findData(name)<0:self.collection_filter.addItem('[없는 컬렉션] '+name,name)
        for key,widget in [('scope',self.scope),('aspect',self.aspect_filter),('pixels',self.pixels_filter),('days',self.days_filter),('tagged',self.tagged_filter),('rating',self.rating_filter),('collection',self.collection_filter)]:widget.setCurrentIndex(max(0,widget.findData(filters.get(key))))
        self.apply_browser_filters()

    def _capture_pane_sizes(self,mode):
        raw=self.main_splitter.sizes()
        prev=self.workspace_sizes.get(mode) if isinstance(getattr(self,'workspace_sizes',None),dict) else None
        fallback=prev if isinstance(prev,list) and len(prev)==3 and all(isinstance(n,int) and n>0 for n in prev) else list(getattr(self,'_last_pane_widths',PANES))
        if not isinstance(raw,list) or len(raw)!=3:
            return list(fallback)
        merged=[]
        for idx,val in enumerate(raw):
            if val>0:
                merged.append(val)
                if hasattr(self,'_last_pane_widths') and len(self._last_pane_widths)==3:
                    self._last_pane_widths[idx]=val
            else:
                merged.append(fallback[idx] if fallback[idx]>0 else PANES[idx])
        return merged

    def _validated_pane_sizes(self,mode):
        saved=self.workspace_sizes.get(mode) if isinstance(getattr(self,'workspace_sizes',None),dict) else None
        if isinstance(saved,list) and len(saved)==3 and all(isinstance(n,int) and n>0 for n in saved):
            return list(saved)
        return list(PANES)

    def switch_workspace(self,*args):
        if not hasattr(self,'workspace_mode'):return
        old=getattr(self,'active_workspace',None)
        if old:
            self.workspace_positions[old]=[self.library.horizontalScrollBar().value(),self.library.verticalScrollBar().value()]
            self.workspace_sizes[old]=self._capture_pane_sizes(old)
        mode=self.workspace_mode.currentData();self.active_workspace=mode;browsing=mode=='browse'
        self.main_splitter.setVisible(mode!='disk');self.disk_browser.setVisible(mode=='disk');self.disk_browser.set_active(mode=='disk')
        self.workspace_to_main(mode)
        if hasattr(self,'floating_batch_bar'):
            sel_cnt=len(self.library.selectionModel().selectedIndexes()) if hasattr(self,'library') else 0
            self.floating_batch_bar.sync_selection(sel_cnt,visible_mode=(mode=='browse'))
        if mode=='disk':
            self.library.large.pause()
            if self.library.small:self.library.small.pause()
            return
        if self.library.small and self.library.small.paused and not self.library.stopped:self.library.small.resume()
        self.preview_panel.setVisible(not browsing)
        for widget in (self.thumbnail_label,self.thumbnail_slider):widget.setVisible(browsing)  # the filmstrip has one fixed size
        self.library.setViewMode(QListView.ViewMode.IconMode);self.library.setMovement(QListView.Movement.Static)
        self.library.setFlow(QListView.Flow.LeftToRight);self.library.setWrapping(browsing);self.library.setResizeMode(QListView.ResizeMode.Adjust)
        size=self.thumbnail_slider.value() if browsing else 96
        strip_h=filmstrip_height(self.library,size)
        self.library.setMinimumHeight(110 if browsing else strip_h);self.library.setMaximumHeight(16777215 if browsing else strip_h+10)
        self.library.set_thumbnail_size(size);self.library.setWordWrap(False)
        self.main_splitter.setSizes(self._validated_pane_sizes(mode))
        def restore():
            x,y=self.workspace_positions.get(mode,[0,0]);self.library.horizontalScrollBar().setValue(x);self.library.verticalScrollBar().setValue(y)
            if mode=='work' and not getattr(self,'workspace_has_fit',False):self.viewer.fit();self.workspace_has_fit=True
        QTimer.singleShot(0,restore)

    def initialize_workspace(self):
        self.library.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.library.customContextMenuRequested.connect(self.library_context_menu)
        self.library.removeSelectionRequested.connect(self.remove_library_selection)
        state=self.store.state('browser_workspace') or {};self.workspace_positions=state.get('positions',{});self.workspace_sizes=state.get('sizes',{})
        self.refresh_favorite_badges()
        saved_sort=state.get('sort')
        if isinstance(saved_sort,str) and hasattr(self,'sort_order'):
            sidx=self.sort_order.findData(saved_sort)
            if sidx>=0:self.sort_order.setCurrentIndex(sidx)
        self.set_browser_state(state);self.note_search.setText(state.get('note_query',''))
        self.workspace_mode.setCurrentIndex(max(0,self.workspace_mode.findData(state.get('mode','browse'))));self.switch_workspace()
        self.workspace_timer=QTimer(self);self.workspace_timer.setSingleShot(True);self.workspace_timer.setInterval(50);self.workspace_timer.timeout.connect(self.update_workspace_status)
        self.library.selectionModel().selectionChanged.connect(self.update_workspace_status)
        self.library.searching.connect(self.update_workspace_status)
        for sig in (self.library.records.rowsInserted,self.library.records.rowsRemoved,self.library.records.modelReset,
                    self.library.proxy.rowsInserted,self.library.proxy.rowsRemoved,self.library.proxy.modelReset,self.library.proxy.layoutChanged):
            sig.connect(self.schedule_workspace_status)
        self.watch_toggle.toggled.connect(self.schedule_workspace_status)
        self.update_workspace_status()

    def schedule_workspace_status(self,*args,delay=50):
        if self.closed or self.closing_requested or not hasattr(self,'workspace_timer'):return
        if not self.workspace_timer.isActive() or self.workspace_timer.interval()>delay:
            self.workspace_timer.start(delay)

    def save_browser_state(self):
        if not hasattr(self,'active_workspace'):return
        mode=self.active_workspace;self.workspace_positions[mode]=[self.library.horizontalScrollBar().value(),self.library.verticalScrollBar().value()];self.workspace_sizes[mode]=self._capture_pane_sizes(mode)
        self.disk_browser.save();self.save_main_workspace()
        sort_key=self.sort_order.currentData() if hasattr(self,'sort_order') else 'added'
        self.store.state('browser_workspace',{'query':self.search.text(),'filters':self.browser_filters(),'note_query':self.note_search.text(),'mode':mode,'sort':sort_key,'positions':self.workspace_positions,'sizes':self.workspace_sizes})

    def update_workspace_status(self,*args):
        if self.closed or self.closing_requested:return
        selected_count=len(self.library.selectionModel().selectedIndexes())
        sel_text=f'선택 {selected_count}개'
        if self.selection_label.text()!=sel_text:self.selection_label.setText(sel_text)
        has_sel=selected_count>0
        if self.selection_actions.isEnabled()!=has_sel:self.selection_actions.setEnabled(has_sel)
        if hasattr(self,'compare_button'):
            if selected_count==2:
                self.compare_button.setToolTip('선택한 2개 이미지를 즉시 A/B 비교')
            elif getattr(self,'compare_path',None):
                self.compare_button.setToolTip('A: '+str(self.compare_path))
            else:
                self.compare_button.setToolTip('2장 다중 선택 즉시 비교 또는 A 고정 후 비교')
        if hasattr(self,'floating_batch_bar'):
            self.floating_batch_bar.sync_selection(selected_count,visible_mode=(getattr(self,'active_workspace',None)=='browse'))
        count_text=f'{self.library.proxy.rowCount()} / {self.library.count()}개'+(' · 검색 중' if self.library.search_pending else '')
        if self.browser_count.text()!=count_text:self.browser_count.setText(count_text)
        autosave_active=self.autosave.isActive()
        text='텍스트 저장 대기' if autosave_active else '텍스트 저장됨'
        if self.path:
            path_str=str(self.path)
            if self.operations or path_str in self.recovery_saved:
                state=self.edit_state()
                text+=' · '+('이미지 미내보내기' if self.operations and state!=self.exported_state else '이미지 변경 없음 / 내보내기 완료')
                if self.checkpoint_state==state and self.operations:text+=' · 편집 보관됨'
                if self.recovery_saved.get(path_str)==state:text+=' · 현재 편집 복구본 저장됨'
            else:
                text+=' · 이미지 변경 없음 / 내보내기 완료'
            fav=self.library.favorite_ratings.get(path_str)
            if fav is not None:text+=' · 즐겨찾기'+(' ★'+str(fav) if fav else '')
        if self.save_status.text()!=text:self.save_status.setText(text)
        jobs=[]
        if self.index_job or self.pending_index:jobs.append(f'색인 대기 {len(self.pending_index)}')
        if self.tag_busy or self.queue_running:jobs.append('태깅 진행 중')
        if self.library.search_pending:jobs.append('검색 중')
        if self.watch_toggle.isChecked():jobs.append('폴더 감시 중')
        if self.jobs:jobs.append(f'백그라운드 작업 {len(self.jobs)}개')
        jobs_text=' · '.join(jobs) or '작업 대기'
        if self.jobs_status.text()!=jobs_text:self.jobs_status.setText(jobs_text)
        # 활성 작업·자동 저장 대기가 있을 때만 저빈도 갱신을 이어가고 유휴 시 타이머를 정지합니다.
        if autosave_active or self.jobs or self.index_job or self.pending_index or self.tag_busy or self.queue_running or self.library.search_pending:
            if hasattr(self,'workspace_timer') and not self.workspace_timer.isActive():
                self.workspace_timer.start(500)

    def prompt_snippets(self):
        dialog=QDialog(self);dialog.setWindowTitle('프롬프트 조각 · 기존 노트에서 가져오기');fit_to_screen(dialog,650,600);layout=QVBoxLayout(dialog)
        search=QLineEdit();search.setPlaceholderText('노트 검색');layout.addWidget(search);items=QListWidget();layout.addWidget(items)
        preview=QPlainTextEdit();preview.setReadOnly(True);layout.addWidget(preview)
        pins=set(self.store.state('pinned_notes') or [])
        def populate():
            items.clear();preview.clear()
            records=self.store.note_entries(search.text())
            for nid,title,body,category,*rest in sorted(records,key=lambda r:(r[0] not in pins,r[1])):
                item=QListWidgetItem(('★ ' if nid in pins else '')+title+(' · '+category if category else ''));item.setData(Qt.ItemDataRole.UserRole,nid);items.addItem(item)
        def selected():
            item=items.currentItem();record=self.store.note(item.data(Qt.ItemDataRole.UserRole)) if item else None
            return json.loads(record[2]).get('prompt','') if record else ''
        def pin():
            item=items.currentItem()
            if not item:return
            nid=item.data(Qt.ItemDataRole.UserRole);pins.remove(nid) if nid in pins else pins.add(nid);self.store.state('pinned_notes',sorted(pins));populate()
        def use(replace=False):
            text=selected()
            if not text:return
            from .ui_helpers import replace_text
            existing=self.draft.toPlainText();replace_text(self.draft,text if replace else existing+('\n' if existing else '')+text);dialog.accept()
        pin_button=action('고정',pin)
        def show_pin():
            # The button names what a click does to the selected note.
            item=items.currentItem();pin_button.setEnabled(bool(item));pin_button.setText('고정 해제' if item and item.data(Qt.ItemDataRole.UserRole) in pins else '고정')
        search.textChanged.connect(populate);items.currentItemChanged.connect(lambda *args:(preview.setPlainText(selected()),show_pin()));populate();show_pin()
        layout.addWidget(line(pin_button,action('현재 프롬프트에 추가',use),action('현재 프롬프트 교체',lambda:use(True))))
        layout.addWidget(QLabel('현재 열린 작업/노트에 적용 · 원문 문법 유지 · Ctrl+Z로 되돌리기'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons);dialog.exec()
