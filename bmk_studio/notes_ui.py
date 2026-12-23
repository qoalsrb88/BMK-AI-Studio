"""노트 트리·문서 탭·자동저장·이력·가져오기·필드 편집·본문 찾기/바꾸기 UI 믹스인."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import shell_actions
from .appearance import caption, ghost, icon, tokens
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
from .note_sync import safe_name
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


def find_text_matches(text, needle, case_sensitive=False):
    """텍스트에서 겹치지 않는 모든 일치 구간 (start, end) 목록을 반환합니다."""
    if not needle:
        return []
    hay = text if case_sensitive else text.casefold()
    sub = needle if case_sensitive else needle.casefold()
    if not sub:
        return []
    matches = []
    pos = 0
    step = len(sub)
    while True:
        found = hay.find(sub, pos)
        if found < 0:
            break
        matches.append((found, found + step))
        pos = found + step
    return matches


def _document_matches(editor, needle, case_sensitive=False):
    """QTextDocument.find()를 사용해 UTF-16/유니코드 길이 변화(이모지·ß 등)에도 정확한 커서 범위를 반환합니다."""
    if not needle:
        return []
    doc = editor.document()
    flags = QTextDocument.FindFlag.FindCaseSensitively if case_sensitive else QTextDocument.FindFlag(0)
    matches = []
    cursor = QTextCursor(doc)
    cursor.setPosition(0)
    while True:
        found = doc.find(needle, cursor, flags)
        if found.isNull() or not found.hasSelection():
            break
        start, end = found.selectionStart(), found.selectionEnd()
        matches.append((start, end))
        if end <= cursor.position():
            break
        cursor = QTextCursor(doc)
        cursor.setPosition(end)
    return matches


class NoteTreeWidget(QTreeWidget):
    """다중 선택과 드래그앤드롭 폴더 이동을 지원하는 노트 트리 위젯."""

    notesDropped = Signal(list, str)
    folderDropped = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    @staticmethod
    def _item_category(item):
        if item is None:
            return ''
        path = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if path:
            return '' if path == '/미분류' else path.lstrip('/')
        parent = item.parent()
        if parent is not None:
            ppath = parent.data(0, Qt.ItemDataRole.UserRole + 1)
            if ppath:
                return '' if ppath == '/미분류' else ppath.lstrip('/')
        return ''

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()
        target_item = self.itemAt(pos)
        if target_item is None:
            event.ignore()
            return
        target_category = self._item_category(target_item)
        selected = self.selectedItems()
        note_ids = [it.data(0, Qt.ItemDataRole.UserRole) for it in selected if it.data(0, Qt.ItemDataRole.UserRole)]
        if note_ids:
            event.ignore()
            self.notesDropped.emit(note_ids, target_category)
            return
        folders = [
            it.data(0, Qt.ItemDataRole.UserRole + 1)
            for it in selected
            if it.data(0, Qt.ItemDataRole.UserRole + 1)
        ]
        if len(folders) == 1:
            src = '' if folders[0] == '/미분류' else folders[0].lstrip('/')
            if src:
                event.ignore()
                self.folderDropped.emit(src, target_category)
                return
        event.ignore()


class NoteFindReplaceBar(QFrame):
    """노트·작업 프롬프트 본문 인라인 찾기/바꾸기 바 (Undo 1블록 보존)."""

    def __init__(self, editors, on_status=None, parent=None):
        super().__init__(parent)
        self.editors = list(editors)
        self.target = self.editors[0] if self.editors else None
        self._on_status = on_status
        self._last_batch_undo = []
        self._replacing_batch = False
        self.setProperty('card', 'accent')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(5)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(4)
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText('본문에서 찾기… (Enter: 다음 · Shift+Enter: 이전 · Esc: 닫기)')
        self.find_input.setAccessibleName('본문 찾기')
        self.count_label = caption('')
        self.count_label.setMinimumWidth(52)
        self.prev_button = QPushButton('이전')
        self.next_button = QPushButton('다음')
        self.case_check = QCheckBox('Aa')
        self.case_check.setToolTip('대/소문자 구분')
        self.all_fields_check = QCheckBox('3칸')
        self.all_fields_check.setToolTip('프롬프트·네거티브·메모 전체 검색/바꾸기')
        self.toggle_replace_btn = QPushButton('바꾸기')
        self.toggle_replace_btn.setCheckable(True)
        self.close_button = QPushButton('×')
        ghost(self.close_button)
        self.close_button.setToolTip('찾기 닫기 (Esc)')
        self.close_button.setAccessibleName('찾기 닫기')
        for w in (
            self.prev_button,
            self.next_button,
            self.case_check,
            self.all_fields_check,
            self.toggle_replace_btn,
            self.close_button,
        ):
            w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        row1.addWidget(self.find_input, 1)
        row1.addWidget(self.count_label)
        row1.addWidget(self.prev_button)
        row1.addWidget(self.next_button)
        row1.addWidget(self.case_check)
        row1.addWidget(self.all_fields_check)
        row1.addWidget(self.toggle_replace_btn)
        row1.addWidget(self.close_button)
        outer.addLayout(row1)

        self.replace_row = QWidget()
        row2 = QHBoxLayout(self.replace_row)
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText('바꿀 텍스트…')
        self.replace_input.setAccessibleName('바꿀 텍스트')
        self.find_input.installEventFilter(self)
        self.replace_input.installEventFilter(self)
        self.replace_button = QPushButton('바꾸기')
        self.replace_all_button = QPushButton('모두 바꾸기')
        row2.addWidget(self.replace_input, 1)
        row2.addWidget(self.replace_button)
        row2.addWidget(self.replace_all_button)
        outer.addWidget(self.replace_row)
        self.replace_row.hide()
        self.hide()

        self.find_input.textChanged.connect(lambda *_: self.update_matches())
        self.case_check.toggled.connect(lambda *_: self.update_matches())
        self.all_fields_check.toggled.connect(lambda *_: self.update_matches())
        self.prev_button.clicked.connect(lambda: self.find_next(-1))
        self.next_button.clicked.connect(lambda: self.find_next(1))
        self.toggle_replace_btn.toggled.connect(self.replace_row.setVisible)
        self.replace_button.clicked.connect(self.replace_one)
        self.replace_all_button.clicked.connect(self.replace_all)
        self.close_button.clicked.connect(self.close_bar)
        for ed in self.editors:
            ed.textChanged.connect(self._on_editor_text_changed)
            ed.installEventFilter(self)

    def _on_editor_text_changed(self):
        if not self._replacing_batch:
            self._last_batch_undo.clear()
        if self.isVisible() and self.find_input.text():
            self.update_matches()

    def has_pending_batch_undo(self):
        if not self._last_batch_undo:
            return False
        return all(
            ed.document() is doc and doc.availableUndoSteps() == steps and doc.isUndoAvailable()
            for ed, doc, steps in self._last_batch_undo
        )

    def undo_last_replace(self):
        """직전 '모두 바꾸기'로 수정된 모든 칸을 한 번에 되돌립니다."""
        if not self.has_pending_batch_undo():
            self._last_batch_undo.clear()
            return False
        entries = list(self._last_batch_undo)
        self._last_batch_undo.clear()
        self._replacing_batch = True
        try:
            for ed, _, _ in entries:
                ed.undo()
        finally:
            self._replacing_batch = False
        if self.isVisible():
            self.update_matches()
        if self._on_status:
            self._on_status(f'모두 바꾸기({len(entries)}개 영역)를 되돌렸습니다.')
        return True

    def active_editors(self):
        if self.all_fields_check.isChecked():
            return list(self.editors)
        return [self.target] if self.target in self.editors else (self.editors[:1] if self.editors else [])

    def open_bar(self, target_editor=None, show_replace=False):
        if target_editor in self.editors:
            self.target = target_editor
        elif self.target not in self.editors and self.editors:
            self.target = self.editors[0]
        if self.target is not None:
            selected = self.target.textCursor().selectedText().replace('\u2029', '\n')
            if selected and '\n' not in selected:
                self.find_input.setText(selected)
        self.toggle_replace_btn.setChecked(bool(show_replace))
        self.replace_row.setVisible(bool(show_replace))
        self.show()
        self.find_input.setFocus()
        self.find_input.selectAll()
        self.update_matches()

    def close_bar(self):
        self.clear_highlights()
        self.hide()
        if self.target is not None:
            self.target.setFocus()

    def clear_highlights(self):
        for ed in self.editors:
            ed.setExtraSelections([])

    def eventFilter(self, watched, event):
        if watched in self.editors and self.has_pending_batch_undo():
            if event.type() == QEvent.Type.ShortcutOverride and event.matches(QKeySequence.StandardKey.Undo):
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress and event.matches(QKeySequence.StandardKey.Undo):
                self.undo_last_replace()
                return True
        if watched in (getattr(self, 'find_input', None), getattr(self, 'replace_input', None)) and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.close_bar()
                return True
            if watched is self.find_input and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                step = -1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
                self.find_next(step)
                return True
            if watched is self.replace_input and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.replace_one()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(event)

    def update_matches(self):
        needle = self.find_input.text()
        case_sensitive = self.case_check.isChecked()
        if not needle:
            self.clear_highlights()
            self.count_label.setText('')
            return 0
        dark = QColor(tokens()['surface']).lightness() < 128
        hit_bg = QColor('#6b5314') if dark else QColor('#fde68a')
        cur_bg = QColor('#b45309') if dark else QColor('#f59e0b')
        active_set = set(self.active_editors())
        total = 0
        current_index = 0
        for ed in self.editors:
            if ed not in active_set:
                ed.setExtraSelections([])
                continue
            matches = _document_matches(ed, needle, case_sensitive)
            cur = ed.textCursor()
            sel_range = (cur.selectionStart(), cur.selectionEnd()) if cur.hasSelection() else None
            selections = []
            for start, end in matches:
                total += 1
                is_current = ed is self.target and sel_range == (start, end)
                if is_current:
                    current_index = total
                extra = QTextEdit.ExtraSelection()
                extra.format.setBackground(cur_bg if is_current else hit_bg)
                cursor = ed.textCursor()
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                extra.cursor = cursor
                selections.append(extra)
            ed.setExtraSelections(selections)
        if total == 0:
            self.count_label.setText('일치 없음')
        elif current_index:
            self.count_label.setText(f'{current_index} / {total}')
        else:
            self.count_label.setText(f'{total}건')
        return total

    def _select_range(self, editor, start, end):
        self.target = editor
        cursor = editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.ensureCursorVisible()
        self.update_matches()

    def find_next(self, step=1):
        needle = self.find_input.text()
        if not needle:
            return False
        case_sensitive = self.case_check.isChecked()
        editors = self.active_editors()
        if not editors:
            return False
        if self.target not in editors:
            self.target = editors[0]
        cur_idx = editors.index(self.target)
        # 현재 에디터에서 먼저 탐색
        cur_ed = editors[cur_idx]
        cur_matches = _document_matches(cur_ed, needle, case_sensitive)
        cursor = cur_ed.textCursor()
        if step >= 0:
            anchor = cursor.selectionEnd() if cursor.hasSelection() else cursor.position()
            for start, end in cur_matches:
                if start >= anchor:
                    self._select_range(cur_ed, start, end)
                    return True
            # 다음 에디터들 순회 후 래핑
            for offset in range(1, len(editors) + 1):
                ed = editors[(cur_idx + offset) % len(editors)]
                matches = _document_matches(ed, needle, case_sensitive)
                if matches:
                    self._select_range(ed, matches[0][0], matches[0][1])
                    return True
        else:
            anchor = cursor.selectionStart() if cursor.hasSelection() else cursor.position()
            for start, end in reversed(cur_matches):
                if end <= anchor:
                    self._select_range(cur_ed, start, end)
                    return True
            for offset in range(1, len(editors) + 1):
                ed = editors[(cur_idx - offset) % len(editors)]
                matches = _document_matches(ed, needle, case_sensitive)
                if matches:
                    self._select_range(ed, matches[-1][0], matches[-1][1])
                    return True
        self.update_matches()
        return False

    def replace_one(self):
        needle = self.find_input.text()
        if not needle or self.target is None:
            return False
        case_sensitive = self.case_check.isChecked()
        cursor = self.target.textCursor()
        sel_range = (cursor.selectionStart(), cursor.selectionEnd()) if cursor.hasSelection() else None
        matches = _document_matches(self.target, needle, case_sensitive)
        if sel_range not in matches:
            return self.find_next(1)
        replacement = self.replace_input.text()
        cursor.beginEditBlock()
        cursor.insertText(replacement)
        cursor.endEditBlock()
        self.target.setTextCursor(cursor)
        self.find_next(1)
        return True

    def replace_all(self):
        needle = self.find_input.text()
        if not needle:
            return 0
        case_sensitive = self.case_check.isChecked()
        replacement = self.replace_input.text()
        total = 0
        batch_undo = []
        self._replacing_batch = True
        try:
            for ed in self.active_editors():
                matches = _document_matches(ed, needle, case_sensitive)
                if not matches:
                    continue
                cursor = ed.textCursor()
                cursor.beginEditBlock()
                for start, end in reversed(matches):
                    cursor.setPosition(start)
                    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                    cursor.insertText(replacement)
                cursor.endEditBlock()
                total += len(matches)
                doc = ed.document()
                batch_undo.append((ed, doc, doc.availableUndoSteps()))
        finally:
            self._replacing_batch = False
        self._last_batch_undo = batch_undo
        self.update_matches()
        if self._on_status:
            self._on_status(f'{total}곳을 바꿨습니다. Ctrl+Z로 되돌릴 수 있습니다.' if total else '바꿀 일치 항목이 없습니다.')
        return total


class NotesMixin:
    def note_sort_mode(self):
        combo = getattr(self, 'note_sort', None)
        if combo is None:
            return 'updated'
        return combo.currentData() or 'updated'

    def restore_note_sort(self):
        combo = getattr(self, 'note_sort', None)
        if combo is None:
            return
        saved = self.store.state('note_sort')
        if not isinstance(saved, str):
            return
        idx = combo.findData(saved)
        if idx >= 0:
            with QSignalBlocker(combo):
                combo.setCurrentIndex(idx)

    def change_note_sort(self, *_):
        self.store.state('note_sort', self.note_sort_mode())
        self.refresh_notes()

    def selected_tree_note_ids(self):
        return [
            item.data(0, Qt.ItemDataRole.UserRole)
            for item in self.notes.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole)
        ]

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
        searching = bool(query.strip())
        sort_mode = self.note_sort_mode()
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

        headers = self.store.note_headers(query, archived_only, sort=sort_mode)
        if sort_mode in ('name', 'name_desc'):
            # 이름순일 때는 폴더 순서도 일관되게 정렬합니다.
            all_cats = sorted({r[2] for r in headers if r[2]} | (set() if searching else set(empty_folders)), key=lambda s: s.casefold(), reverse=(sort_mode == 'name_desc'))
            for cat in all_cats:
                folder_for(cat, 0)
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

    def _apply_folder_rename(self, old_category, new_category):
        old = normalize_category(old_category)
        new = normalize_category(new_category)
        if not old or not new or old == new:
            return False
        if new.split('/')[0] == '미분류':
            self.statusBar().showMessage('"미분류"는 최상위 폴더 이름으로 쓸 수 없습니다.')
            return False
        if new.startswith(old + '/'):
            self.statusBar().showMessage('자기 자신의 하위 폴더로는 옮길 수 없습니다.')
            return False
        self.save_draft()
        # 폴더 이름 변경은 보관함 노트를 포함해 해당 폴더 전체를 함께 옮겨 폴더 분리를 막습니다.
        changed = self.store.rename_note_category(old, new, archived=None)
        prefix = old + '/'
        old_folders = self.note_folders()
        new_folders = []
        for folder in old_folders:
            if folder == old:
                new_folders.append(new)
            elif folder.startswith(prefix):
                new_folders.append(new + folder[len(old):])
            else:
                new_folders.append(folder)
        old_collapsed = self.collapsed_note_folders()
        old_key = '/' + old
        old_key_prefix = old_key + '/'
        new_key = '/' + new
        new_collapsed = set()
        for key in old_collapsed:
            if key == old_key:
                new_collapsed.add(new_key)
            elif key.startswith(old_key_prefix):
                new_collapsed.add(new_key + key[len(old_key):])
            else:
                new_collapsed.add(key)
        self.store_note_tree(collapsed=new_collapsed, folders=list(dict.fromkeys(new_folders)))
        if self.note_mode and self.note_id in changed:
            record = self.store.note(self.note_id)
            if record:
                self.loading = True
                try:
                    self.note_category.setCurrentText(record[3])
                    self.note_loaded = (self.note_id, self.note_state())
                finally:
                    self.loading = False
        self.refresh_notes()
        item = self.note_folder_item('/' + new)
        if item:
            self.notes.setCurrentItem(item)
            self.notes.scrollToItem(item)
        if changed:
            self.note_sync_soon(None)
        self.statusBar().showMessage(
            f'"{old}" 폴더를 "{new}"(으)로 바꿨습니다 (노트 {len(changed)}개 이동).'
            if changed
            else f'"{old}" 폴더 이름을 "{new}"(으)로 바꿨습니다.'
        )
        return True

    def rename_tree_folder(self, category):
        old = normalize_category(category)
        if not old:
            return False
        input_cls = _app_attr('QInputDialog', QInputDialog)
        name, ok = input_cls.getText(self, '폴더 이름 바꾸기', f'"{old}" 폴더의 새 이름 (하위 폴더 포함)', text=old)
        if not ok:
            return False
        return self._apply_folder_rename(old, name)

    def drop_tree_folder(self, source_category, target_parent_category):
        src = normalize_category(source_category)
        parent = normalize_category(target_parent_category)
        if not src:
            return
        leaf = src.rpartition('/')[2] or src
        target = normalize_category(f'{parent}/{leaf}' if parent else leaf)
        self._apply_folder_rename(src, target)

    def move_tree_notes(self, note_ids, target_category=None):
        nids = list(dict.fromkeys(nid for nid in note_ids if isinstance(nid, str) and nid))
        if not nids:
            return []
        if target_category is None:
            input_cls = _app_attr('QInputDialog', QInputDialog)
            choices = ['(미분류)'] + sorted(set(self.store.note_categories()) | set(self.note_folders()))
            chosen, ok = input_cls.getItem(
                self,
                '노트 폴더 이동',
                f'선택한 노트 {len(nids)}개를 옮길 폴더 (새 이름 입력 가능):',
                choices,
                0,
                True,
            )
            if not ok:
                return []
            target_category = '' if chosen.strip() == '(미분류)' else chosen
        target = normalize_category(target_category)
        if target and target.split('/')[0] == '미분류':
            self.statusBar().showMessage('"미분류"는 최상위 폴더 이름으로 쓸 수 없습니다.')
            return []
        self.save_draft()
        changed = self.store.move_notes_category(nids, target)
        if self.note_mode and self.note_id in changed:
            self.loading = True
            try:
                self.note_category.setCurrentText(target)
                self.note_loaded = (self.note_id, self.note_state())
            finally:
                self.loading = False
        self.refresh_notes()
        if changed:
            self.note_sync_soon(None)
            dest = target or '미분류'
            self.statusBar().showMessage(f'노트 {len(changed)}개를 "{dest}" 폴더로 옮겼습니다.')
        return changed

    def archive_tree_notes(self, note_ids, archived=True):
        nids = list(dict.fromkeys(nid for nid in note_ids if isinstance(nid, str) and nid))
        if not nids:
            return []
        self.save_draft()
        changed = self.store.archive_notes(nids, archived)
        if self.note_mode and self.note_id in changed:
            self.show_archive_action(self.store.note(self.note_id))
        self.refresh_notes()
        if changed:
            self.note_sync_soon(None)
            self.statusBar().showMessage(
                f'노트 {len(changed)}개를 보관함으로 옮겼습니다. 내용과 이력은 유지됩니다.'
                if archived
                else f'노트 {len(changed)}개를 보관함에서 복구했습니다.'
            )
        return changed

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
        selected_nids = self.selected_tree_note_ids()
        if nid and len(selected_nids) > 1 and nid in selected_nids:
            archived_view = self.show_archived.isChecked()
            menu.addAction(f'선택한 {len(selected_nids)}개 노트 폴더 이동…', lambda: self.move_tree_notes(selected_nids))
            menu.addAction(
                f'선택한 {len(selected_nids)}개 노트 보관함에서 복구' if archived_view else f'선택한 {len(selected_nids)}개 노트 보관함으로 옮기기',
                lambda: self.archive_tree_notes(selected_nids, not archived_view),
            )
            return menu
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
                    menu.addAction('폴더 이름 바꾸기…', lambda: self.rename_tree_folder(category))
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
        if not item:
            return
        nid = item.data(0, Qt.ItemDataRole.UserRole)
        if not nid:
            path = item.data(0, Qt.ItemDataRole.UserRole + 1)
            category = '' if not path or path == '/미분류' else path.lstrip('/')
            if category:
                self.rename_tree_folder(category)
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
        off_text = '사용 안 함으로 제외: ' + ', '.join(off) if off else ''
        self.lora_off.setText(off_text)
        self.lora_off.setToolTip(off_text)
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

    def open_find_replace(self, replace=False):
        bar = getattr(self, 'find_bar', None)
        if bar is None:
            return
        if hasattr(self, 'main_tabs') and self.main_tabs.currentIndex() == 1:
            self.tabs.setCurrentIndex(1)
        focus = QApplication.focusWidget()
        target = focus if focus in (self.draft, self.draft_negative, self.memo) else None
        bar.open_bar(target_editor=target, show_replace=replace)

    def eventFilter(self, watched, event):
        # The note list gets its filter before the tab bar exists, so both lookups tolerate a missing widget.
        if watched is getattr(self, 'note_tabs', None) and event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.MiddleButton:
            self.close_document(self.note_tabs.tabAt(event.position().toPoint()))
            return True
        if watched is getattr(self, 'notes', None) and event.type() == QEvent.Type.KeyPress and event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # The tree moves after this filter returns; Enter keeps the note through itemActivated.
            before = self.notes.currentItem()
            QTimer.singleShot(0, lambda: self.after_tree_key(before))
        lora_view = getattr(self, 'lora_view', None)
        if lora_view is not None and watched is lora_view.viewport() and event.type() == QEvent.Type.MouseButtonDblClick:
            self.edit_note_fields(tab=0)
            return True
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
        if hasattr(self, 'find_bar') and self.find_bar.isVisible():
            self.find_bar.update_matches()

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

    def edit_note_fields(self, tab=0):
        if not self.note_mode:
            self.statusBar().showMessage('추가 필드는 노트를 열거나 새 노트를 만든 뒤 편집하세요.')
            return
        dialog = _lazy_attr('NoteFieldsDialog')(self.note_body(), self, initial_tab=tab)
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
        stem = safe_name(self.note_title.text().strip(), 'note')
        target = self._export_dir(self.store.root) / f'{stem}.json'
        path, _ = _app_attr('QFileDialog', QFileDialog).getSaveFileName(self, '노트 내보내기', str(target), 'JSON (*.json)')
        if path:
            def work():
                Path(path).write_text(
                    json_text({**self.note_body(), '_studio_category': normalize_category(self.note_category.currentText())}),
                    encoding='utf-8',
                )
                self._remember_export_dir(path)

            self.safe(work)
