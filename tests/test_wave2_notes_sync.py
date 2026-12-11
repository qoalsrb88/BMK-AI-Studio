"""Wave 2-1 회귀 테스트: 노트 검색/정렬/트리/찾기바꾸기/LoRA/이력Diff/내보내기 및 note_sync 캐시·충돌 Diff."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from bmk_studio.app import Studio, configure_app
from bmk_studio.core import Store, note_searchable_text
from bmk_studio.dialogs import RevisionDialog
from bmk_studio.note_fields import LORA, FieldsTable, NoteFieldsDialog, parse_lora_tags
from bmk_studio.note_sync import (
    STAMPS_KEY,
    NoteFolderSync,
    compute_side_by_side_diff,
    compute_unified_diff,
    describe_diff_summary,
    format_note_for_diff,
)
from bmk_studio.notes_ui import find_text_matches


def _app():
    app = QApplication.instance() or QApplication([])
    configure_app(app)
    return app


def _node_write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return path


class Wave2CoreAndSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bmk-w21-core-')
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / 'data')

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_multi_word_search_excludes_json_keys_and_supports_sort(self):
        n1 = self.store.save_note(
            'Beta Hero',
            {
                'schema': 1,
                'source': 'C:/ignore_source_token/img.png',
                'prompt': '1girl, blue eyes, sunset',
                'negative': 'blurry',
                'notes': 'lighting study',
                'loras': [{'name': 'anime_style', 'weight': 0.75, 'enabled': True, 'tag_hint': 'cel_shade'}],
                'params': [{'label': 'CFG', 'value': True, 'enabled': True}],
                'custom': {'mood': 'warm_glow'},
            },
            category='Characters/Main',
        )
        n2 = self.store.save_note(
            'Alpha Outfit',
            {
                'schema': 1,
                'prompt': 'knight armor, red cape',
                'negative': 'lowres',
                'notes': 'metal texture',
                'loras': [],
            },
            category='Items',
        )

        # JSON 키 이름("prompt", "negative", "schema", "source", "loras", "enabled")이나 내부 source 경로는 오탐되지 않음
        for noise in ('prompt', 'negative', 'schema', 'source', 'loras', 'enabled', 'ignore_source_token'):
            self.assertEqual(self.store.note_entries(noise), [], f'JSON 키 오탐: {noise}')
            self.assertEqual(self.store.note_headers(noise), [], f'헤더 JSON 키 오탐: {noise}')

        # 다중 단어 AND 검색: 제목·분류·본문·LoRA(강도/추가필드)·파라미터(불리언 값)·추가필드 값 조합
        self.assertEqual([r[0] for r in self.store.note_entries('blue anime_style')], [n1])
        self.assertEqual([r[0] for r in self.store.note_entries('0.75 cel_shade')], [n1])
        self.assertEqual([r[0] for r in self.store.note_entries('CFG true')], [n1])
        self.assertEqual([r[0] for r in self.store.note_headers('characters warm_glow')], [n1])
        self.assertEqual([r[0] for r in self.store.note_entries('armor metal')], [n2])
        self.assertEqual(self.store.note_entries('blue armor'), [])

        # 이름순 / 역순 정렬 및 entries ↔ headers 일치
        self.assertEqual([r[0] for r in self.store.note_headers(sort='name')], [n2, n1])
        self.assertEqual([r[0] for r in self.store.note_headers(sort='name_desc')], [n1, n2])
        self.assertEqual(
            [(r[0], r[1], r[3], r[4]) for r in self.store.note_entries('eyes', sort='name')],
            self.store.note_headers('eyes', sort='name'),
        )
        self.assertNotIn('prompt', note_searchable_text('T', '{"prompt":"hello","enabled":true}', ''))

    def test_note_sync_hash_cache_skip_cache_persisted_stamps_and_o1_owned(self):
        folder = self.root / 'bmk_notes'
        _node_write(folder / '캐릭터' / 'hero.json', {'prompt': '1girl', 'negative': '', 'loras': [], 'notes': ''})
        _node_write(folder / '캐릭터' / 'workflow.json', {'nodes': [], 'links': []})
        self.store.save_note('mine', {'prompt': 'app note', 'negative': '', 'notes': ''}, category='MOSS')

        cache = {}
        engine = NoteFolderSync(self.store, folder, cache)
        plan = engine.plan()
        report = engine.apply(plan)
        self.assertEqual(report['failed'], [])
        self.assertEqual(report['written'], 1)
        self.assertEqual(len(report['imported']), 1)
        self.assertEqual(plan['ignored'], {'ComfyUI 워크플로': 1})

        # 2회차 평시 폴링: 변경 없는 노트는 doc_hash 재계산 0회, 비-노트 스킵 파일도 재파싱 0회
        with patch('bmk_studio.note_sync.doc_hash', side_effect=AssertionError('캐시 히트 시 doc_hash 재계산 금지')), \
             patch('bmk_studio.note_sync.parse_note', side_effect=AssertionError('스킵 캐시 히트 시 parse_note 재호출 금지')):
            plan2 = NoteFolderSync(self.store, folder, cache).plan()
        self.assertEqual(plan2['actions'], [])
        self.assertEqual(plan2['conflicts'], [])
        self.assertEqual(plan2['ignored'], {'ComfyUI 워크플로': 1})

        # 영속 stamp가 app_state에 저장되었고, 빈 cache로 재기동해도 파일 재읽기·비-노트 재파싱 0회
        saved_stamps = self.store.state(STAMPS_KEY)
        self.assertIsInstance(saved_stamps, dict)
        self.assertIn('캐릭터/workflow.json', saved_stamps['skip'])

        fresh_cache = {}
        reopened = Store(self.root / 'data')
        try:
            with patch('bmk_studio.note_sync.parse_note', side_effect=AssertionError('영속 스킵 캐시 미적용')):
                plan3 = NoteFolderSync(reopened, folder, fresh_cache).plan()
            self.assertEqual(plan3['actions'], [])
            self.assertEqual(plan3['ignored'], {'ComfyUI 워크플로': 1})
        finally:
            reopened.db.close()

        # 앱 노트 변경 시 즉시 캐시 미스되어 write 계획 생성
        nid = next(r[0] for r in self.store.note_entries() if r[1] == 'mine')
        self.store.save_note('mine', {'prompt': 'changed in app', 'negative': '', 'notes': ''}, nid, 'MOSS')
        plan4 = NoteFolderSync(self.store, folder, cache).plan()
        self.assertEqual([a['op'] for a in plan4['actions']], ['write'])

        # owned() O(1) 인덱스가 다른 노트 소유 경로 충돌을 차단
        engine2 = NoteFolderSync(self.store, folder, cache)
        from bmk_studio.note_sync import Changed
        with self.assertRaises(Changed):
            engine2.owned('MOSS/mine.json', 'other-note-id')
        engine2.owned('MOSS/mine.json', nid)  # 자기 자신은 통과

    def test_diff_helpers_side_by_side_and_unified(self):
        left = format_note_for_diff('Hero', 'Char', {'prompt': 'a\nb\nc', 'negative': 'low', 'loras': [{'name': 'L1', 'weight': 0.8, 'enabled': True, 'clip': 0.5}], 'notes': ''})
        right = format_note_for_diff('Hero', 'Char', {'prompt': 'a\nb2\nc\nd', 'negative': 'low', 'loras': [{'name': 'L1', 'weight': 0.8, 'enabled': True, 'clip': 0.9}], 'notes': ''})
        ll, rl, lt, rt = compute_side_by_side_diff(left, right)
        self.assertEqual(len(ll), len(rl))
        self.assertEqual(len(ll), len(lt))
        self.assertEqual(len(rl), len(rt))
        self.assertIn('replace', lt)
        self.assertIn('insert', rt)
        self.assertIn('"clip": 0.5', left)
        self.assertIn('"clip": 0.9', right)
        summary = describe_diff_summary('Hero', 'Char', {'prompt': 'a', 'loras': [1]}, 'Hero', 'Char', {'prompt': 'b', 'loras': [2]})
        self.assertIn('프롬프트', summary)
        self.assertIn('LoRA', summary)
        unified = compute_unified_diff(left, right)
        self.assertIn('-b', unified)
        self.assertIn('+b2', unified)
        self.assertIn('"clip": 0.9', unified)

    def test_rename_note_category_ignores_like_wildcards_and_moves_archived_together(self):
        keep_similar = self.store.save_note('n_other', {'prompt': 'x'}, category='PoseXB/Sub')
        keep_case = self.store.save_note('n_case', {'prompt': 'y'}, category='pose_b/Sub')
        move_active = self.store.save_note('n_act', {'prompt': 'a'}, category='Pose_B')
        move_sub = self.store.save_note('n_sub', {'prompt': 'b'}, category='Pose_B/Hands')
        move_arch = self.store.save_note('n_arch', {'prompt': 'c'}, category='Pose_B/Old')
        self.store.archive_note(move_arch, True)

        changed = self.store.rename_note_category('Pose_B', 'Renamed')
        self.assertEqual(set(changed), {move_active, move_sub, move_arch})
        self.assertEqual(self.store.note(keep_similar)[3], 'PoseXB/Sub')
        self.assertEqual(self.store.note(keep_case)[3], 'pose_b/Sub')
        self.assertEqual(self.store.note(move_active)[3], 'Renamed')
        self.assertEqual(self.store.note(move_sub)[3], 'Renamed/Hands')
        self.assertEqual(self.store.note(move_arch)[3], 'Renamed/Old')
        self.assertTrue(self.store.note(move_arch)[4])


class Wave2NotesUiTests(unittest.TestCase):
    def _make_studio(self, root):
        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(root / 's.ini'), QSettings.Format.IniFormat)):
            studio = Studio(root / 'data')
            studio.show()
            studio.activateWindow()
            _app().processEvents()
            return studio

    def _close_studio(self, studio):
        studio.close()
        _app().processEvents()

    def test_find_replace_bar_all_fields_and_single_undo(self):
        app = _app()
        self.assertEqual(find_text_matches('cat CAT cat', 'cat', False), [(0, 3), (4, 7), (8, 11)])
        self.assertEqual(find_text_matches('cat CAT cat', 'cat', True), [(0, 3), (8, 11)])

        with tempfile.TemporaryDirectory(prefix='bmk-w21-find-') as tmp:
            studio = self._make_studio(Path(tmp))
            try:
                # 이모지(UTF-16 서로게이트)와 ß(casefold 길이 변화) 뒤에서도 정확한 위치로 치환 및 Ctrl+Z 일괄 3칸 복원
                nid = studio.store.save_note('Find Test', {'prompt': '😀 cat, ß dog, CAT', 'negative': '🔥 bad cat', 'notes': 'cat memo'})
                studio.open_note_id(nid)
                studio.open_find_replace(replace=True)
                app.processEvents()
                self.assertTrue(studio.find_bar.isVisible())
                self.assertTrue(studio.find_bar.replace_row.isVisible())

                studio.find_bar.find_input.setText('cat')
                studio.find_bar.replace_input.setText('fox')
                self.assertEqual(studio.find_bar.update_matches(), 2)  # 현재 칸(draft) 2건

                # 3칸 전체 체크 시 총 4건, 바를 닫아 본문 에디터에 포커스가 돌아간 뒤 실제 Ctrl+Z 키 이벤트로 3칸 모두 원복
                studio.find_bar.all_fields_check.setChecked(True)
                self.assertEqual(studio.find_bar.update_matches(), 4)
                changed = studio.find_bar.replace_all()
                self.assertEqual(changed, 4)
                self.assertEqual(studio.draft.toPlainText(), '😀 fox, ß dog, fox')
                self.assertEqual(studio.draft_negative.toPlainText(), '🔥 bad fox')
                self.assertEqual(studio.memo.toPlainText(), 'fox memo')

                studio.find_bar.close_bar()
                self.assertFalse(studio.find_bar.isVisible())
                self.assertEqual(studio.draft.extraSelections(), [])
                studio.draft.setFocus()
                app.processEvents()
                QTest.keyClick(studio.draft, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertEqual(studio.draft.toPlainText(), '😀 cat, ß dog, CAT')
                self.assertEqual(studio.draft_negative.toPlainText(), '🔥 bad cat')
                self.assertEqual(studio.memo.toPlainText(), 'cat memo')
            finally:
                self._close_studio(studio)

    def test_tree_sort_folder_rename_bulk_move_archive_and_export_filename(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w21-tree-') as tmp:
            root = Path(tmp)
            studio = self._make_studio(root)
            try:
                n1 = studio.store.save_note('Zeta Note', {'prompt': 'z', 'custom': {'keep': 1}}, category='Team/Old')
                n2 = studio.store.save_note('Alpha Note', {'prompt': 'a', 'custom': {'keep': 2}}, category='Team/Old/Sub')
                n3 = studio.store.save_note('Mid Note', {'prompt': 'm'}, category='Other')
                studio.refresh_notes()

                # 정렬 전환 및 상태 저장 (note_tree state 오염 없음)
                idx = studio.note_sort.findData('name')
                studio.note_sort.setCurrentIndex(idx)
                self.assertEqual(studio.store.state('note_sort'), 'name')
                self.assertNotIn('sort', studio.store.state('note_tree') or {})

                # 폴더 이름 변경 (하위 폴더 + 열린 노트 동기화 + 추가 필드 보존)
                studio.open_note_id(n1)
                with patch('bmk_studio.app.QInputDialog.getText', return_value=('Team/New', True)):
                    self.assertTrue(studio.rename_tree_folder('Team/Old'))
                self.assertEqual(studio.store.note(n1)[3], 'Team/New')
                self.assertEqual(studio.store.note(n2)[3], 'Team/New/Sub')
                self.assertEqual(studio.note_category.currentText(), 'Team/New')
                self.assertEqual(json.loads(studio.store.note(n1)[2])['custom'], {'keep': 1})

                # 드래그앤드롭 시그널 기반 다중 이동 및 일괄 보관/복구
                studio.notes.notesDropped.emit([n1, n3], 'ArchiveTarget')
                self.assertEqual(studio.store.note(n1)[3], 'ArchiveTarget')
                self.assertEqual(studio.store.note(n3)[3], 'ArchiveTarget')
                studio.archive_tree_notes([n1, n3], True)
                self.assertTrue(studio.store.note(n1)[4] and studio.store.note(n3)[4])
                studio.archive_tree_notes([n1, n3], False)
                self.assertFalse(studio.store.note(n1)[4] or studio.store.note(n3)[4])

                # 내보내기 기본 파일명이 노트 제목(특수문자 정제)으로 설정됨
                studio.open_note_id(n1)
                studio.note_title.setText('Hero: Special/Name')
                captured = []
                with patch(
                    'bmk_studio.app.QFileDialog.getSaveFileName',
                    side_effect=lambda _p, _t, proposed, _f: (captured.append(Path(proposed)) or '', ''),
                ):
                    studio.export_note()
                self.assertEqual(captured[0].name, 'Hero_ Special_Name.json')
            finally:
                self._close_studio(studio)

            # 재기동 시 note_sort 복원 확인
            studio2 = self._make_studio(root)
            try:
                self.assertEqual(studio2.note_sort_mode(), 'name')
            finally:
                self._close_studio(studio2)

    def test_lora_checkbox_bugfix_paste_quick_edit_and_revision_diff(self):
        app = _app()
        parsed = parse_lora_tags('<lora:Anima\\style_v1:0.75>, <lora:char_b:0.9:0.5>, <lora:plain>')
        self.assertEqual(
            parsed,
            [
                {'name': 'Anima\\style_v1', 'weight': 0.75, 'enabled': True},
                {'name': 'char_b', 'weight': 0.9, 'enabled': True},
                {'name': 'plain', 'weight': 1.0, 'enabled': True},
            ],
        )

        # FieldsTable 체크박스 셀은 편집 불가(ItemIsEditable 꺼짐) + 체크 가능(ItemIsUserCheckable 켜짐)
        table = FieldsTable([{'name': 'keep', 'weight': 0.8, 'enabled': True}], LORA, lora_paste=True)
        enabled_item = table.table.item(0, 2)
        self.assertFalse(bool(enabled_item.flags() & Qt.ItemFlag.ItemIsEditable))
        self.assertTrue(bool(enabled_item.flags() & Qt.ItemFlag.ItemIsUserCheckable))
        self.assertEqual(table.append_lora_text('<lora:extra:0.6>'), 1)
        self.assertEqual(len(table.values()), 2)
        self.assertEqual(table.values()[1]['name'], 'extra')

        # NoteFieldsDialog initial_tab 동작 + RevisionDialog Diff/JSON 전환
        dlg = NoteFieldsDialog({'prompt': 'p', 'loras': [{'name': 'k', 'weight': 1.0, 'enabled': True}]}, initial_tab=1)
        self.assertEqual(dlg.tabs.currentIndex(), 1)
        dlg.deleteLater()

        with tempfile.TemporaryDirectory(prefix='bmk-w21-rev-') as tmp:
            root = Path(tmp)
            studio = self._make_studio(root)
            try:
                nid = studio.store.save_note('Rev Note', {'prompt': 'line1\nold', 'negative': '', 'loras': [{'name': 'L1', 'weight': 0.8, 'enabled': True}], 'notes': ''})
                studio.store.save_note('Rev Note', {'prompt': 'line1\nnew', 'negative': '', 'loras': [{'name': 'L1', 'weight': 0.8, 'enabled': True}], 'notes': ''}, nid)
                revs = studio.store.revisions(nid)
                rev_dlg = RevisionDialog(revs, studio)
                self.assertIn('-old', rev_dlg.preview.toPlainText())
                self.assertIn('+new', rev_dlg.preview.toPlainText())
                self.assertTrue(len(rev_dlg.preview.extraSelections()) > 0)
                rev_dlg.view_mode.setCurrentIndex(1)  # raw JSON 모드
                self.assertIn('"prompt"', rev_dlg.preview.toPlainText())
                self.assertEqual(rev_dlg.preview.extraSelections(), [])
                rev_dlg.deleteLater()

                # lora_view 더블클릭 시 edit_note_fields(tab=0) 진입
                studio.open_note_id(nid)
                called = []
                with patch.object(studio, 'edit_note_fields', side_effect=lambda tab=0: called.append(tab)):
                    ev = QMouseEvent(
                        QMouseEvent.Type.MouseButtonDblClick,
                        QPointF(5, 5),
                        QPointF(5, 5),
                        Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                    QApplication.sendEvent(studio.lora_view.viewport(), ev)
                self.assertEqual(called, [0])
            finally:
                self._close_studio(studio)

    def test_conflict_dialog_shows_side_by_side_and_unified_diff(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w21-conflict-') as tmp:
            root = Path(tmp)
            folder = root / 'bmk_notes'
            _node_write(folder / 'Char' / 'hero.json', {'prompt': 'file line 1\nfile edit', 'negative': '', 'loras': [], 'notes': ''})
            studio = self._make_studio(root)
            try:
                nid = studio.store.save_note('hero', {'prompt': 'file line 1\napp edit', 'negative': '', 'loras': [], 'notes': ''}, category='Char')
                studio.store.state('note_sync', {'folder': str(folder), 'enabled': True})
                studio.note_sync_conflicts = [
                    {'kind': 'both', 'note_id': nid, 'path': 'Char/hero.json', 'title': 'hero', 'category': 'Char', 'reason': '앱과 폴더에서 모두 바뀜'}
                ]
                captured = {}

                def inspect_and_close():
                    dlg = app.activeModalWidget()
                    self.assertIsInstance(dlg, QDialog)
                    captured['app'] = dlg.app_diff.toPlainText()
                    captured['file'] = dlg.file_diff.toPlainText()
                    captured['unified'] = dlg.unified_diff.toPlainText()
                    captured['summary'] = dlg.diff_summary.text()
                    captured['app_sel'] = len(dlg.app_diff.extraSelections())
                    captured['file_sel'] = len(dlg.file_diff.extraSelections())
                    dlg.reject()

                QTimer.singleShot(0, inspect_and_close)
                studio.show_note_sync_conflicts()
                self.assertIn('app edit', captured['app'])
                self.assertIn('file edit', captured['file'])
                self.assertIn('-app edit', captured['unified'])
                self.assertIn('+file edit', captured['unified'])
                self.assertIn('프롬프트', captured['summary'])
                self.assertGreater(captured['app_sel'], 0)
                self.assertGreater(captured['file_sel'], 0)
            finally:
                self._close_studio(studio)


if __name__ == '__main__':
    unittest.main()
