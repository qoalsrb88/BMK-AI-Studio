"""노트 트리·문서 탭·자동저장·이력·가져오기·필드 편집 UI 믹스인."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QTreeWidgetItem,
    QVBoxLayout,
)

from . import shell_actions
from .appearance import icon, tokens
from .core import (
    NOTE_IMPORT_CONFIRM,
    Store,
    json_text,
    normalize_category,
    note_import_question,
    note_import_summary,
    note_json_files,
    validate_note,
)
from .ui_helpers import fit_to_screen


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
    if name == 'compile_loras':
        from .note_fields import compile_loras
        return compile_loras
    if name == 'NoteFieldsDialog':
        from .note_fields import NoteFieldsDialog
        return NoteFieldsDialog
    if name == 'RevisionDialog':
        from .dialogs import RevisionDialog
        return RevisionDialog
    raise AttributeError(name)


class NotesMixin:
    def refresh_notes(self, *args):
        scroll = self.notes.verticalScrollBar().value()
        selected = self.notes.currentItem()
        selected_id = selected.data(0, Qt.ItemDataRole.UserRole) if selected else self.note_id
        tree_state = self.store.state('note_tree')
        raw_collapsed = tree_state.get('collapsed') if isinstance(tree_state, dict) else None
        collapsed = {key for key in raw_collapsed if isinstance(key, str)} if isinstance(raw_collapsed, list) else set()
        raw_folders = tree_state.get('folders') if isinstance(tree_state, dict) else None
        empty_folders = (
            [category for category in dict.fromkeys(normalize_category(value) for value in raw_folders if isinstance(value, str)) if category]
            if isinstance(raw_folders, list)
            else []
        )
        query = self.note_search.text()
        archived_only = self.show_archived.isChecked()
        searching = bool(query)
        blocker = QSignalBlocker(self.notes)
        # Re-selecting the current note must not auto-scroll: Qt would re-expand its collapsed folders, also later on show.
        autoscroll = self.notes.hasAutoScroll()
        self.notes.setAutoScroll(False)
        self.notes.clear()
        folders = {}
        counts = {}
        folder_icon = icon('folder')
        note_icon = icon('note')

        def folder_for(category, count):
            parent = self.notes.invisibleRootItem()
            path = ''
            for part in (category.split('/') if category else ['미분류']):
                path = path + '/' + part
                if path not in folders:
                    folder = QTreeWidgetItem([part, ''])
                    folder.setIcon(0, folder_icon)
                    folder.setData(0, Qt.ItemDataRole.UserRole + 1, path)
                    parent.addChild(folder)
                    folders[path] = folder
                    folder.setExpanded(searching or path not in collapsed)
                counts[path] = counts.get(path, 0) + count
                parent = folders[path]
            return parent

        headers = self.store.note_headers(query, archived_only)
        for nid, title, category, archived in headers:
            parent = folder_for(category, 1)
            item = QTreeWidgetItem([title, ''])
            item.setIcon(0, note_icon)
            item.setData(0, Qt.ItemDataRole.UserRole, nid)
            parent.addChild(item)
            if nid == selected_id:
                self.notes.setCurrentItem(item)
        # Folders made from the menu hold no note yet; a search shows matching notes only.
        if not searching:
            for category in empty_folders:
                folder_for(category, 0)
        muted = QColor(tokens()['muted'])
        for path, folder in folders.items():
            folder.setText(1, str(counts.get(path, 0)))
            folder.setForeground(1, muted)
            folder.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Lay out the rebuilt tree first; otherwise the stale scroll range clamps the restored position.
        self.notes.doItemsLayout()
        self.notes.verticalScrollBar().setValue(scroll)
        self.notes.setAutoScroll(autoscroll)
        del blocker
        current = self.note_category.currentText()
        self.note_category.blockSignals(True)
        self.note_category.clear()
        categories = {r[2] for r in headers if r[2]} if (not searching and not archived_only) else set(self.store.note_categories())
        self.note_category.addItems([''] + sorted(categories | set(empty_folders)))
        self.note_category.setCurrentText(current)
        self.note_category.blockSignals(False)
        self.update_note_shortcuts()

    def collapsed_note_folders(self):
        state = self.store.state('note_tree')
        values = state.get('collapsed') if isinstance(state, dict) else None
        return {key for key in values if isinstance(key, str)} if isinstance(values, list) else set()

    def note_folders(self):
        """Categories made from the tree menu; they stay listed while no note is in them."""
        state = self.store.state('note_tree')
        values = state.get('folders') if isinstance(state, dict) else None
        if not isinstance(values, list):
            return []
        return [category for category in dict.fromkeys(normalize_category(value) for value in values if isinstance(value, str)) if category]

    def store_note_tree(self, collapsed=None, folders=None):
        collapsed = self.collapsed_note_folders() if collapsed is None else collapsed
        folders = self.note_folders() if folders is None else folders
        self.store.state('note_tree', {'collapsed': sorted(collapsed), **({'folders': sorted(folders)} if folders else {})})

    def save_note_tree(self, item):
        if self.note_search.text():
            return
        key = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if not key:
            return
        collapsed = self.collapsed_note_folders()
        if item.isExpanded():
            collapsed.discard(key)
        else:
            collapsed.add(key)
        self.store_note_tree(collapsed=collapsed)

    def note_folder_item(self, path):
        def visit(parent):
            for i in range(parent.childCount()):
                item = parent.child(i)
                if item.data(0, Qt.ItemDataRole.UserRole + 1) == path:
                    return item
                found = visit(item)
                if found:
                    return found
        return visit(self.notes.invisibleRootItem())

    def note_folder_used(self, category):
        """True while a listed note or another made folder sits in this category or below it."""
        below = category + '/'
        return any(record[3] == category or record[3].startswith(below) for record in self.store.note_entries()) or any(
            folder.startswith(below) for folder in self.note_folders()
        )

    def new_note_folder(self, parent=''):
        parent = normalize_category(parent)
        input_cls = _app_attr('QInputDialog', QInputDialog)
        name, ok = input_cls.getText(
            self,
            '하위 폴더 만들기' if parent else '새 폴더 만들기',
            f'"{parent}" 안에 만들 폴더 이름' if parent else '폴더 이름 (예: 캐릭터 또는 캐릭터/의상)',
        )
        category = normalize_category(parent + '/' + name) if ok else ''
        if not category or category == parent:
            return
        if category.split('/')[0] == '미분류':
            self.statusBar().showMessage('"미분류"는 폴더가 없는 노트를 모아 보여 주는 이름이라 최상위 폴더 이름으로 쓸 수 없습니다.')
            return
        made = category not in self.note_folders() and not self.note_folder_used(category)
        if made:
            self.store_note_tree(folders=self.note_folders() + [category])
        # The new folder is not a search result, so the search is cleared to show it.
        if self.note_search.text():
            self.note_search.clear()
        self.refresh_notes()
        item = self.note_folder_item('/' + category)
        if item:
            self.notes.setCurrentItem(item)
            self.notes.scrollToItem(item)
        waits = ' ComfyUI 노트 폴더에는 노트를 넣으면 생깁니다.' if self.note_sync_enabled() else ''
        self.statusBar().showMessage(f'"{category}" 폴더를 만들었습니다.' + waits if made else f'"{category}" 폴더는 이미 있습니다.')

    def remove_note_folder(self, category):
        if self.note_folder_used(category):
            return
        folders = [folder for folder in self.note_folders() if folder != category]
        parent = category.rpartition('/')[0]
        # The parent was shown only through this folder; it stays as an empty folder of its own.
        if parent and parent not in folders:
            folders.append(parent)
        self.store_note_tree(folders=folders)
        self.refresh_notes()
        self.statusBar().showMessage(f'빈 "{category}" 폴더를 목록에서 지웠습니다.')

    def expand_note_folders(self, expanded):
        def visit(parent):
            for i in range(parent.childCount()):
                item = parent.child(i)
                if item.data(0, Qt.ItemDataRole.UserRole):
                    continue
                item.setExpanded(expanded)
                visit(item)
        visit(self.notes.invisibleRootItem())

    def make_note_tree_menu(self, item):
        menu = _app_attr('QMenu', QMenu)(self.notes)
        nid = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if nid:
            record = self.store.note(nid)
            menu.addAction('열기', lambda: self.open_note_id(nid))
            menu.addAction(self.rename_note_action)
            menu.addAction('복제', lambda: self.duplicate_tree_note(nid))
            menu.addAction('보관함에서 복구' if record and record[4] else '보관함으로 옮기기', lambda: self.archive_tree_note(nid))
            menu.addSeparator()
            menu.addAction('버전 이력', lambda: self.tree_note_action(nid, self.note_history))
            menu.addAction('JSON 내보내기', lambda: self.tree_note_action(nid, self.export_note))
        else:
            if item:
                path = item.data(0, Qt.ItemDataRole.UserRole + 1)
                menu.addAction('이 폴더에 새 노트 만들기', lambda: self.new_folder_note(path))
                category = '' if path == '/미분류' else path.lstrip('/')
                if category:
                    menu.addAction('하위 폴더 만들기…', lambda: self.new_note_folder(category))
                    if category in self.note_folders() and not self.note_folder_used(category):
                        menu.addAction('빈 폴더 지우기', lambda: self.remove_note_folder(category))
                menu.addSeparator()
            else:
                menu.addAction(self.note_shortcuts['Ctrl+N'])
            menu.addAction('새 폴더 만들기…', lambda: self.new_note_folder())
            menu.addSeparator()
            menu.addAction('모두 펼치기', lambda: self.expand_note_folders(True))
            menu.addAction('모두 접기', lambda: self.expand_note_folders(False))
        return menu

    def note_tree_context_menu(self, pos):
        shell_actions.select_for_context(self.notes, self.notes.indexAt(pos))
        menu = self.make_note_tree_menu(self.notes.itemAt(pos))
        menu.exec(self.notes.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def rename_tree_note(self):
        item = self.notes.currentItem()
        nid = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not nid:
            return
        self.save_draft()
        record = self.store.note(nid)
        if not record:
            return
        input_cls = _app_attr('QInputDialog', QInputDialog)
        title, ok = input_cls.getText(self, '이름 바꾸기', '노트 이름', text=record[1])
        title = title.strip()
        if not ok or not title or title == record[1]:
            return
        if self.note_mode and self.note_id == nid:
            self.note_title.setText(title)
            self.save_draft()
        else:
            self.store.save_note(title, json.loads(record[2]), nid, record[3])
        for i in range(1, self.note_tabs.count()):
            # Renaming is an edit, so a previewed note keeps its tab like any other change.
            if self.note_tabs.tabData(i).get('id') == nid:
                self.note_tabs.setTabText(i, title)
                self.promote_preview(i)
        self.refresh_notes()
        self.note_sync_soon(nid)

    def duplicate_tree_note(self, nid):
        self.save_draft()
        record = self.store.note(nid)
        if not record:
            return
        duplicate = self.store.save_note(record[1] + ' 사본', json.loads(record[2]), None, record[3])
        self.refresh_notes()
        self.note_sync_soon(None)
        self.open_note_id(duplicate)

    def archive_tree_note(self, nid):
        self.save_draft()
        record = self.store.note(nid)
        if not record:
            return
        self.store.archive_note(nid, not record[4])
        self.refresh_notes()
        self.note_sync_soon(nid)
        self.statusBar().showMessage('노트를 복구했습니다.' if record[4] else '노트를 보관함으로 옮겼습니다. 내용과 이력은 유지됩니다.')

    def tree_note_action(self, nid, fn):
        self.open_note_id(nid)
        fn()

    def new_folder_note(self, path):
        self.new_note()
        self.note_category.setCurrentText('' if path == '/미분류' else (path or '').lstrip('/'))

    def save_draft(self):
        self.autosave.stop()
        if self.closed:
            return
        if self.path and not self.loading and not self.note_mode:
            self.store.save_asset(
                self.path,
                self.info,
                self.draft.toPlainText(),
                self.draft_negative.toPlainText(),
                self.memo.toPlainText(),
            )
            self.search_extra.setdefault(str(self.path), {})['work'] = '\n'.join(
                (self.draft.toPlainText(), self.draft_negative.toPlainText(), self.memo.toPlainText())
            )
            self.update_library_search(str(self.path))
        if self.note_mode and not self.loading:
            if (
                not self.note_id
                and not any(
                    (
                        self.note_title.text().strip(),
                        self.draft.toPlainText().strip(),
                        self.draft_negative.toPlainText().strip(),
                        self.memo.toPlainText().strip(),
                    )
                )
                and not (set(self.note_extra) - {'schema', 'source', 'prompt', 'negative', 'notes'})
            ):
                return
            state = self.note_state()
            title, body, category = state
            record = self.store.note(self.note_id) if self.note_id else None
            # Viewing must not rewrite a note: imported notes miss fields that note_body() fills in, so only
            # a change since the note was loaded counts as an edit (no new revision, timestamp or reordering).
            edited = not self.note_id or self.note_loaded != (self.note_id, state)
            if record is None or (edited and (record[1], json.loads(record[2]), record[3]) != state):
                self.note_id = self.store.save_note(title, body, self.note_id, category)
                self.note_loaded = (self.note_id, state)
                self.refresh_notes()
                self.promote_preview()
                self.note_sync_soon()
            if self.document_index > 0:
                self.note_tabs.setTabData(
                    self.document_index,
                    {**(self.note_tabs.tabData(self.document_index) or {}), 'id': self.note_id},
                )
                self.note_tabs.setTabText(self.document_index, title)
        if not self.loading:
            self.save_documents()
        self.schedule_workspace_status()

    @property
    def note_extra(self):
        return self._note_extra

    @note_extra.setter
    def note_extra(self, value):
        # Every note open, save, field edit, restore and sync reload replaces this dict, so the LoRA line follows it.
        self._note_extra = value
        self.show_note_loras()

    def show_note_loras(self):
        if not hasattr(self, 'lora_box'):
            return
        loras = self._note_extra.get('loras')
        text, off = _lazy_attr('compile_loras')(loras) if loras else ('', [])
        if self.lora_view.toPlainText() != text:
            self.lora_view.setPlainText(text)
        self.lora_off.setText('사용 안 함으로 제외: ' + ', '.join(off) if off else '')
        self.lora_off.setVisible(bool(off))
        self.lora_box.setVisible(bool(text or off))

    def note_body(self):
        body = {
            **self.note_extra,
            'schema': self.note_extra.get('schema', 1),
            'prompt': self.draft.toPlainText(),
            'negative': self.draft_negative.toPlainText(),
            'notes': self.memo.toPlainText(),
        }
        # Only image-mode saves record the open image; a loaded note without a source never borrows one.
        if 'source' in self.note_extra or not self.note_mode:
            body['source'] = self.note_extra.get('source', str(self.path) if self.path else None)
        return body

    def note_state(self):
        return (
            self.note_title.text().strip() or '제목 없는 노트',
            self.note_body(),
            normalize_category(self.note_category.currentText()),
        )

    def save_note(self):
        self.save_draft()
        title = self.note_title.text().strip() or '제목 없는 노트'
        body = self.note_body()
        # The saved body (with an image-mode source) becomes the loaded state, so the follow-up autosave keeps it.
        self.note_id = self.store.save_note(title, body, self.note_id, self.note_category.currentText())
        self.note_extra = dict(body)
        self.note_mode = True
        self.note_loaded = (self.note_id, self.note_state())
        self.refresh_notes()
        self.save_draft()
        self.note_sync_soon()
        self.statusBar().showMessage('노트와 버전 이력을 저장했습니다.')
        self.attach_note_tab(self.note_id, title)
        if hasattr(self, 'main_tabs') and not self.main_switching:
            self.main_tabs.setCurrentIndex(2)

    def select_document(self, index):
        self.note_tabs.blockSignals(True)
        self.note_tabs.setCurrentIndex(index)
        self.note_tabs.blockSignals(False)
        self.document_index = index
        if index > 0:
            # Last-use order for the optional tab limit.
            self.note_tab_clock += 1
            self.note_tabs.setTabData(index, {**(self.note_tabs.tabData(index) or {}), 'used': self.note_tab_clock})
        self.save_documents()

    def save_documents(self):
        if self.restoring_documents:
            return
        ids = [self.note_tabs.tabData(i).get('id') for i in range(1, self.note_tabs.count())]
        preview = self.preview_index()
        self.store.state(
            'documents',
            {
                'ids': [nid for nid in ids if nid],
                'preview': self.note_tabs.tabData(preview).get('id') if preview else None,
                'active': self.note_id if self.note_mode else None,
            },
        )
        self.update_note_shortcuts()

    def restore_documents(self):
        state = self.store.state('documents')
        if not isinstance(state, dict) or not isinstance(state.get('ids'), list):
            return
        for nid in state['ids']:
            if not isinstance(nid, str):
                continue
            record = self.store.note(nid)
            if record:
                self.attach_note_tab(nid, record[1], nid == state.get('preview'))
        self.select_document(0)
        if isinstance(state.get('active'), str) and self.store.note(state['active']):
            self.open_note_id(state['active'], preview=state['active'] == state.get('preview'))

    def attach_note_tab(self, nid, title, preview=False):
        for index in range(1, self.note_tabs.count()):
            if self.note_tabs.tabData(index).get('id') == nid and nid:
                # Opening an already previewed note normally keeps it.
                if not preview:
                    self.set_tab_preview(index, False)
                self.select_document(index)
                self.note_tabs.setTabText(index, title)
                return
        index = self.preview_index() if preview else None
        if index is not None:
            # One preview tab is reused, so clicking through the list does not pile up tabs.
            self.note_tabs.setTabData(index, {**self.note_tabs.tabData(index), 'id': nid})
            self.note_tabs.setTabText(index, title)
            self.select_document(index)
            return
        self.note_tabs.blockSignals(True)
        index = self.note_tabs.addTab(title)
        self.note_tabs.setTabData(index, {'id': nid})
        self.note_tabs.blockSignals(False)
        self.set_tab_preview(index, preview)
        self.select_document(index)
        self.enforce_note_tab_limit()

    def preview_index(self):
        return next((i for i in range(1, self.note_tabs.count()) if (self.note_tabs.tabData(i) or {}).get('preview')), None)

    def set_tab_preview(self, index, on):
        data = {**(self.note_tabs.tabData(index) or {})}
        if on:
            data['preview'] = True
        else:
            data.pop('preview', None)
        self.note_tabs.setTabData(index, data)
        self.note_tabs.setTabIcon(index, icon('eye') if on else QIcon())
        self.note_tabs.setTabToolTip(index, '미리보기 탭 · 편집하거나 탭을 더블클릭하면 고정됩니다.' if on else '')

    def promote_preview(self, index=None):
        index = self.document_index if index is None else index
        if index > 0 and (self.note_tabs.tabData(index) or {}).get('preview'):
            self.set_tab_preview(index, False)
            self.save_documents()

    def enforce_note_tab_limit(self):
        try:
            limit = max(0, int(self.appearance.get('note_tab_limit', 0))) if hasattr(self, 'appearance') else 0
        except (TypeError, ValueError):
            limit = 0
        extra = self.note_tabs.count() - 1 - limit
        if not limit or extra <= 0 or self.restoring_documents:
            return
        # Close the least recently used tabs other than the current one; Ctrl+Shift+T reopens them.
        current = self.note_tabs.currentIndex()
        oldest = sorted(
            (i for i in range(1, self.note_tabs.count()) if i != current),
            key=lambda i: (self.note_tabs.tabData(i) or {}).get('used', 0),
        )[:extra]
        self.close_documents(oldest)
        self.statusBar().showMessage(
            f'열린 노트 탭이 {limit}개를 넘어 오래 사용하지 않은 탭 {len(oldest)}개를 닫았습니다. Ctrl+Shift+T로 다시 열 수 있습니다.',
            6000,
        )

    def activate_document(self, index, save=True):
        if index < 0 or (save and index == self.document_index):
            return
        if save:
            self.save_draft()
        if index:
            data = self.note_tabs.tabData(index) or {}
            if data.get('id'):
                self.open_note_id(data['id'], save=False, preview=bool(data.get('preview')))
                return
            self.loading = True
            self.note_id = None
            self.note_extra = {'source': None}
            self.note_mode = True
            self.note_title.clear()
            self.note_category.setCurrentText('')
            self.draft.clear()
            self.draft_negative.clear()
            self.memo.clear()
            self.loading = False
            self.select_document(index)
            self.show_archive_action()
            return
        self.loading = True
        self.note_mode = False
        self.note_id = None
        self.note_extra = {}
        saved = self.store.asset(self.path) if self.path else None
        self.note_title.setText(self.path.stem if self.path else '')
        self.note_category.setCurrentText('')
        self.draft.setPlainText(saved[0] if saved else (self.info['positive'] if self.info else ''))
        self.draft_negative.setPlainText(saved[1] if saved else (self.info['negative'] if self.info else ''))
        self.memo.setPlainText(saved[2] if saved else '')
        self.loading = False
        self.select_document(0)

    def update_note_shortcuts(self):
        if not hasattr(self, 'note_shortcuts'):
            return
        for key in ('Ctrl+W', 'Ctrl+Tab', 'Ctrl+Shift+Tab'):
            self.note_shortcuts[key].setEnabled(self.main_tabs.currentIndex() == 2)
        self.note_shortcuts['Ctrl+Shift+T'].setEnabled(self.reopenable_note() is not None)

    def from_notes_tab(self, fn):
        # Other screens enter notes through the normal switch, which holds the image editor's undo history.
        if self.main_tabs.currentIndex() != 2:
            created = self.note_tabs.count() == 1
            self.main_tabs.setCurrentIndex(2)
            if created and fn == self.new_note:
                return
        fn()

    def cycle_note(self, step):
        count = self.note_tabs.count() - 1
        if count:
            self.note_tabs.setCurrentIndex(1 + (self.note_tabs.currentIndex() - 1 + step) % count)

    def reopenable_note(self):
        opened = {self.note_tabs.tabData(i).get('id') for i in range(1, self.note_tabs.count())}
        for nid in reversed(self.closed_note_ids):
            record = self.store.note(nid)
            if record and not record[4] and nid not in opened:
                return nid

    def reopen_note(self):
        nid = self.reopenable_note()
        if nid:
            self.closed_note_ids = self.closed_note_ids[:self.closed_note_ids.index(nid)]
            self.open_note_id(nid)
        self.update_note_shortcuts()

    def eventFilter(self, watched, event):
        # The note list gets its filter before the tab bar exists, so both lookups tolerate a missing widget.
        if watched is getattr(self, 'note_tabs', None) and event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.MiddleButton:
            self.close_document(self.note_tabs.tabAt(event.position().toPoint()))
            return True
        if watched is getattr(self, 'notes', None) and event.type() == QEvent.Type.KeyPress and event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # The tree moves after this filter returns; Enter keeps the note through itemActivated.
            before = self.notes.currentItem()
            QTimer.singleShot(0, lambda: self.after_tree_key(before))
        return super().eventFilter(watched, event)

    def after_tree_key(self, before):
        if self.notes.currentItem() is not before:
            self.note_preview_timer.start()

    def preview_tree_current(self):
        item = self.notes.currentItem()
        nid = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if nid and nid != self.note_id and not self.closing_requested:
            self.open_note_id(nid, preview=True)

    def note_tab_moved(self, source, target):
        order = list(range(self.note_tabs.count()))
        order.insert(target, order.pop(source))
        image = next(i for i in range(self.note_tabs.count()) if (self.note_tabs.tabData(i) or {}).get('image'))
        if image:
            with QSignalBlocker(self.note_tabs):
                self.note_tabs.moveTab(image, 0)
            order.insert(0, order.pop(image))
        self.remap_note_contexts({old: new for new, old in enumerate(order)})
        self.document_index = self.note_tabs.currentIndex()
        self.save_documents()

    def make_note_tab_menu(self, index):
        menu = _app_attr('QMenu', QMenu)(self.note_tabs)
        if index > 0:
            for label, indices in (
                ('이 탭 닫기', [index]),
                ('오른쪽 탭 모두 닫기', list(range(index + 1, self.note_tabs.count()))),
                ('왼쪽 탭 모두 닫기', list(range(1, index))),
                ('나머지 탭 모두 닫기', [i for i in range(1, self.note_tabs.count()) if i != index]),
            ):
                action = menu.addAction(label)
                action.setEnabled(bool(indices))
                action.triggered.connect(lambda checked=False, targets=indices: self.close_documents(targets))
        else:
            menu.addAction(self.note_shortcuts['Ctrl+N'])
            menu.addAction(self.note_shortcuts['Ctrl+Shift+T'])
        action = menu.addAction('모든 탭 닫기', lambda: self.close_documents(list(range(1, self.note_tabs.count()))))
        action.setEnabled(self.note_tabs.count() > 1)
        if index > 0:
            menu.addSeparator()
            menu.addAction(self.note_shortcuts['Ctrl+Shift+T'])
        self.update_note_shortcuts()
        return menu

    def note_tab_context_menu(self, pos):
        index = self.note_tabs.tabAt(pos)
        if index == 0:
            return
        menu = self.make_note_tab_menu(index)
        menu.exec(self.note_tabs.mapToGlobal(pos))
        menu.deleteLater()

    def close_documents(self, indices):
        for target in sorted(indices, reverse=True):
            self.close_document(target)

    def close_document(self, index):
        if not 0 < index < self.note_tabs.count():
            return
        self.save_draft()
        nid = self.note_tabs.tabData(index).get('id')
        if nid:
            self.closed_note_ids = [old for old in self.closed_note_ids if old != nid][-9:] + [nid]
        self.remap_note_contexts({old: old - (old > index) for old in range(self.note_tabs.count()) if old != index})
        active = self.document_index
        self.note_tabs.blockSignals(True)
        self.note_tabs.removeTab(index)
        self.note_tabs.blockSignals(False)
        if active == index:
            self.note_mode = False
            self.document_index = 0
            self.activate_document(0, save=False)
        else:
            self.select_document(active - 1 if index < active else active)
        if hasattr(self, 'main_tabs') and self.main_tabs.currentIndex() == 2 and not self.note_mode:
            if self.note_tabs.count() > 1:
                self.activate_document(min(index, self.note_tabs.count() - 1))
            else:
                self.new_note()
        self.update_note_shortcuts()

    def open_note(self, item, *args):
        # A single click previews; double-click or Enter (itemActivated) keeps the note in its own tab.
        nid = item.data(0, Qt.ItemDataRole.UserRole)
        if nid:
            self.open_note_id(nid, preview=True)

    def keep_note(self, item, *args):
        nid = item.data(0, Qt.ItemDataRole.UserRole)
        if nid:
            self.open_note_id(nid)

    def open_note_id(self, nid, save=True, preview=False):
        if save:
            self.save_draft()
        self.loading = True
        record = self.store.note(nid)
        if not record:
            self.loading = False
            return
        self.note_id = record[0]
        doc = json.loads(record[2])
        self.note_mode = True
        self.note_extra = doc.copy()
        self.note_title.setText(record[1])
        self.note_category.setCurrentText(record[3])
        self.draft.setPlainText(doc.get('prompt', ''))
        self.draft_negative.setPlainText(doc.get('negative', ''))
        self.memo.setPlainText(doc.get('notes', ''))
        self.note_loaded = (self.note_id, self.note_state())
        self.show_archive_action(record)
        self.loading = False
        self.tabs.setCurrentIndex(1)
        self.attach_note_tab(nid, record[1], preview)
        if hasattr(self, 'main_tabs') and not self.main_switching:
            self.main_tabs.setCurrentIndex(2)

    def new_note(self):
        self.save_draft()
        self.loading = True
        self.note_id = None
        self.note_extra = {'source': None}
        self.note_mode = True
        self.note_title.clear()
        self.draft.clear()
        self.draft_negative.clear()
        self.memo.clear()
        self.note_category.setCurrentText('')
        self.attach_note_tab(None, '새 노트')
        self.show_archive_action()
        self.loading = False
        self.tabs.setCurrentIndex(1)
        self.note_title.setFocus()
        if hasattr(self, 'main_tabs') and not self.main_switching:
            self.main_tabs.setCurrentIndex(2)

    def note_history(self):
        self.save_draft()
        if not self.note_id:
            self.statusBar().showMessage('먼저 노트를 저장하거나 목록에서 선택하세요.')
            return
        dialog = _lazy_attr('RevisionDialog')(self.store.revisions(self.note_id), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.revision_id is not None:
            self.restore_note_version(dialog.revision_id)

    def restore_note_version(self, revision_id):
        self.save_draft()
        nid = self.note_id
        self.store.restore_revision(nid, revision_id)
        # Avoid saving the obsolete editor over the restored record on navigation.
        self.open_note_id(nid, save=False)
        self.refresh_notes()
        self.note_sync_soon(nid)
        self.statusBar().showMessage('선택 버전을 새 이력으로 복원했습니다.')

    def show_archive_action(self, record=None):
        """The archive button names what a click does to the open note: move it to the archive, or bring it back."""
        archived = bool(record and record[4])
        self.note_archive_button.setText('복구' if archived else '보관')
        self.note_archive_button.setToolTip('보관함에서 복구' if archived else '보관함으로 옮기기 · 내용과 이력은 유지됩니다')

    def archive_current_note(self):
        self.save_draft()
        if not self.note_id:
            self.statusBar().showMessage('먼저 노트를 선택하세요.')
            return
        record = self.store.note(self.note_id)
        self.store.archive_note(self.note_id, not record[4])
        self.refresh_notes()
        self.note_sync_soon()
        self.show_archive_action(self.store.note(self.note_id))
        self.statusBar().showMessage('노트를 복구했습니다.' if record[4] else '노트를 보관함으로 옮겼습니다. 내용과 이력은 유지됩니다.')

    def import_notes(self):
        paths, _ = _app_attr('QFileDialog', QFileDialog).getOpenFileNames(self, 'BMK 노트 JSON 가져오기', '', 'JSON (*.json)')
        if paths:
            self.import_note_paths(paths)

    def import_note_folder(self):
        folder = _app_attr('QFileDialog', QFileDialog).getExistingDirectory(self, '노트 JSON 폴더 (하위 폴더 포함)')
        if folder:
            self.import_note_paths(None, folder)

    def import_note_paths(self, paths, folder=None):
        # Read and classify first (no writes), confirm large imports, then create only new notes.
        root = self.store.root

        def scan():
            store = Store(root)
            try:
                return store.plan_note_import(paths if paths is not None else note_json_files(folder), folder)
            finally:
                store.db.close()

        def planned(plan):
            if len(plan['import']) >= NOTE_IMPORT_CONFIRM and not self.confirm_note_import(plan):
                self.statusBar().showMessage(f"노트 가져오기를 취소했습니다. 가져온 노트가 없습니다 (확인한 JSON {plan['scanned']:,}개).")
                return

            def work():
                store = Store(root)
                try:
                    return store.apply_note_import(plan)
                finally:
                    store.db.close()

            self.statusBar().showMessage(f"노트 {len(plan['import']):,}개를 가져오는 중…")
            self.task(work, done)

        def done(report):
            self.refresh_notes()
            self.note_sync_soon(None)
            status, message, details = note_import_summary(report)
            self.statusBar().showMessage(status)
            if report['skipped'] or report['failed']:
                self.show_note_import_report(message, details)

        self.statusBar().showMessage('노트 JSON 파일을 확인하는 중…')
        self.task(scan, planned)

    def confirm_note_import(self, plan):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle('많은 노트 가져오기 확인')
        box.setText(f"노트 {len(plan['import']):,}개를 새로 가져옵니다. 폴더와 개수를 확인하세요.")
        box.setInformativeText(note_import_question(plan))
        run = box.addButton('가져오기', QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton('취소', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is run

    def show_note_import_report(self, message, details):
        dialog = QDialog(self)
        dialog.setWindowTitle('노트 가져오기 결과')
        layout = QVBoxLayout(dialog)
        label = QLabel(message)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)
        if details:
            layout.addWidget(QLabel('파일 목록 (사유별 최대 50개)'))
            listing = QPlainTextEdit(details)
            listing.setReadOnly(True)
            listing.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            listing.setMinimumSize(480, 180)
            layout.addWidget(listing, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('확인')
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        fit_to_screen(dialog, 720, 480)
        dialog.exec()

    def edit_note_fields(self):
        if not self.note_mode:
            self.statusBar().showMessage('추가 필드는 노트를 열거나 새 노트를 만든 뒤 편집하세요.')
            return
        dialog = _lazy_attr('NoteFieldsDialog')(self.note_body(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.note_extra = dialog.result
            self.save_draft()
            self.statusBar().showMessage('BMK 추가 필드를 저장했습니다. 미지원 키는 유지됩니다.')

    def edit_note_json(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('전체 노트 JSON · 미지원 필드도 보존')
        fit_to_screen(dialog, 720, 650)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit(json_text(self.note_body()))
        layout.addWidget(editor)
        layout.addWidget(QLabel('prompt / negative / notes는 문자열입니다. LoRA·params·ui 등 다른 필드는 JSON으로 보관합니다.'))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('적용')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')

        def apply():
            try:
                doc = validate_note(json.loads(editor.toPlainText()))
            except Exception as exc:
                QMessageBox.warning(dialog, 'JSON 확인', str(exc))
                return
            self.note_extra = doc.copy()
            self.draft.setPlainText(doc.get('prompt', ''))
            self.draft_negative.setPlainText(doc.get('negative', ''))
            self.memo.setPlainText(doc.get('notes', ''))
            self.save_draft()
            dialog.accept()

        buttons.accepted.connect(apply)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def export_note(self):
        target = self._export_dir(self.store.root) / 'note.json'
        path, _ = _app_attr('QFileDialog', QFileDialog).getSaveFileName(self, '노트 내보내기', str(target), 'JSON (*.json)')
        if path:
            def work():
                Path(path).write_text(
                    json_text({**self.note_body(), '_studio_category': normalize_category(self.note_category.currentText())}),
                    encoding='utf-8',
                )
                self._remember_export_dir(path)

            self.safe(work)
