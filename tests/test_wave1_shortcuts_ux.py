"""Wave 1-3 회귀 테스트: 핵심 단축키 일관화·Undo 보존·검색 깜빡임·Stitch/Resize UX·내보내기 폴더 기억."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin
from PySide6.QtCore import QItemSelectionModel, QPointF, Qt, qInstallMessageHandler
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from bmk_studio.app import Studio, configure_app
from bmk_studio.dialogs import MaskDialog, ResizeDialog
from bmk_studio.stitch_dialog import StitchDialog


def _app():
    app = QApplication.instance() or QApplication([])
    configure_app(app)
    return app


def _wait(app, check, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if check():
            return
        time.sleep(0.01)
    raise AssertionError('조건 대기 시간 초과')


class Wave1ShortcutsUxTests(unittest.TestCase):
    def _new_studio(self, root):
        studio = Studio(root / 'data')
        studio.show()
        studio.activateWindow()
        _app().processEvents()
        return studio

    def _close_studio(self, studio):
        app = _app()
        studio.close()
        _wait(app, lambda: not studio.jobs and not studio.library.search_pending)
        app.processEvents()

    def test_global_shortcuts_tabs_search_and_no_ambiguous_warning(self):
        app = _app()
        warnings = []
        previous = qInstallMessageHandler(lambda mode, ctx, msg: warnings.append(msg))
        try:
            with tempfile.TemporaryDirectory(prefix='bmk-w13-tabs-') as tmp:
                studio = self._new_studio(Path(tmp))
                try:
                    # Ctrl+1 → 파일 탐색 + Ctrl+F → 탐색 검색창
                    QTest.keyClick(studio, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertEqual(studio.main_tabs.currentIndex(), 0)
                    studio.disk_browser.address.setFocus()
                    QTest.keyClick(studio.disk_browser.address, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertTrue(studio.disk_browser.search.hasFocus())

                    # Ctrl+2 → 이미지 라이브러리 + 접힌 검색 섹션 자동 펼침 + Ctrl+F
                    QTest.keyClick(studio, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertEqual(studio.main_tabs.currentIndex(), 1)
                    studio.sections['search'].set_expanded(False)
                    studio.library.setFocus()
                    QTest.keyClick(studio.library, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertTrue(studio.sections['search'].header.isChecked())
                    self.assertTrue(studio.search.hasFocus())

                    # Ctrl+3 → 노트 트리에서 Ctrl+F → 노트 검색창, 본문에서 Ctrl+F → 본문 찾기 바
                    QTest.keyClick(studio, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertEqual(studio.main_tabs.currentIndex(), 2)
                    studio.notes.setFocus()
                    QTest.keyClick(studio.notes, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertTrue(studio.note_search.hasFocus())
                    studio.draft.setFocus()
                    QTest.keyClick(studio.draft, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                    app.processEvents()
                    self.assertTrue(studio.find_bar.isVisible())
                    self.assertTrue(studio.find_bar.find_input.hasFocus())
                    studio.find_bar.close_bar()
                finally:
                    self._close_studio(studio)
        finally:
            qInstallMessageHandler(previous)
        ambiguous = [msg for msg in warnings if 'Ambiguous' in msg]
        self.assertEqual(ambiguous, [], f'단축키 충돌 경고 발생: {ambiguous}')

    def test_library_rating_and_favorite_shortcuts_respect_text_focus(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w13-rate-') as tmp:
            root = Path(tmp).resolve()
            img = root / 'sample.png'
            Image.new('RGB', (64, 64), '#406080').save(img)
            studio = self._new_studio(root)
            try:
                studio.add_paths([img])
                _wait(app, lambda: not studio.jobs and studio.library.count() == 1)
                idx = studio.library.proxy.index(0, 0)
                studio.library.selectionModel().select(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                studio.library.setFocus()
                app.processEvents()

                # 0~5 별점 및 F 즐겨찾기 토글
                QTest.keyClick(studio.library, Qt.Key.Key_4)
                app.processEvents()
                self.assertEqual(studio.library.favorite_ratings.get(str(img)), 4)

                QTest.keyClick(studio.library, Qt.Key.Key_0)
                app.processEvents()
                self.assertEqual(studio.library.favorite_ratings.get(str(img)), 0)

                # 현재 즐겨찾기(별점 0) 상태이므로 F → 해제, 다시 F → 추가
                QTest.keyClick(studio.library, Qt.Key.Key_F)
                app.processEvents()
                self.assertNotIn(str(img), studio.library.favorite_ratings)

                QTest.keyClick(studio.library, Qt.Key.Key_F)
                app.processEvents()
                self.assertIn(str(img), studio.library.favorite_ratings)

                # 검색 입력창 포커스 중에는 숫자·F 키가 텍스트로 입력되고 별점을 건드리지 않음
                studio.search.setFocus()
                app.processEvents()
                QTest.keyClick(studio.search, Qt.Key.Key_3)
                QTest.keyClick(studio.search, Qt.Key.Key_F)
                app.processEvents()
                self.assertEqual(studio.search.text(), '3f')
                self.assertEqual(studio.library.favorite_ratings.get(str(img)), 0)
            finally:
                self._close_studio(studio)

    def test_ctrl_z_and_use_original_undo_preservation(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w13-undo-') as tmp:
            root = Path(tmp)
            img = root / 'portrait.png'
            meta = PngImagePlugin.PngInfo()
            meta.add_text('parameters', 'original sky\nNegative prompt: original blur\nSteps: 10')
            Image.new('RGB', (120, 80), '#335577').save(img, pnginfo=meta)
            studio = self._new_studio(root)
            try:
                studio.load(img)
                studio.draft.setPlainText('my custom prompt')
                studio.draft_negative.setPlainText('my custom neg')
                studio.use_original()
                self.assertEqual(studio.draft.toPlainText(), 'original sky')
                self.assertEqual(studio.draft_negative.toPlainText(), 'original blur')

                # 텍스트 에디터 포커스 시 Ctrl+Z는 텍스트 Undo로 동작해 이전 작업 프롬프트 복구
                studio.draft.setFocus()
                app.processEvents()
                QTest.keyClick(studio.draft, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertEqual(studio.draft.toPlainText(), 'my custom prompt')
                studio.draft_negative.undo()
                self.assertEqual(studio.draft_negative.toPlainText(), 'my custom neg')

                # 뷰어 포커스 시 Ctrl+Z는 이미지 편집 실행 취소로 동작하고 텍스트는 보존
                self.assertEqual(studio.current.size, (120, 80))
                studio.rotate()
                self.assertEqual(studio.current.size, (80, 120))
                studio.workspace_mode.setCurrentIndex(1)
                app.processEvents()
                studio.viewer.setFocus()
                app.processEvents()
                QTest.keyClick(studio.viewer, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertEqual(studio.current.size, (120, 80))
                self.assertEqual(studio.draft.toPlainText(), 'my custom prompt')

                # MaskDialog에서도 Ctrl+Z가 획 취소로 동작
                mask_dlg = MaskDialog(Image.new('RGBA', (100, 100), '#204060'), parent=studio)
                mask_dlg.show()
                app.processEvents()
                mask_dlg.canvas.fill(0)
                mask_dlg.canvas.undo_stack.append(mask_dlg.canvas.mask.copy())
                mask_dlg.canvas.paint(QPointF(50, 50))
                mask_dlg.canvas.last = None
                self.assertGreater(mask_dlg.canvas.result().getpixel((50, 50)), 0)
                QTest.keyClick(mask_dlg, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertEqual(mask_dlg.canvas.result().getpixel((50, 50)), 0)
                mask_dlg.reject()
            finally:
                self._close_studio(studio)

    def test_viewer_zoom_shortcuts(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w13-zoom-') as tmp:
            root = Path(tmp)
            img = root / 'wide.png'
            Image.new('RGB', (1600, 1000), '#557799').save(img)
            studio = self._new_studio(root)
            try:
                studio.load(img)
                studio.workspace_mode.setCurrentIndex(1)
                app.processEvents()
                studio.viewer.fit()
                fit_scale = studio.viewer.transform().m11()

                studio.viewer.setFocus()
                app.processEvents()
                QTest.keyClick(studio.viewer, Qt.Key.Key_Equal)
                app.processEvents()
                zoomed = studio.viewer.transform().m11()
                self.assertGreater(zoomed, fit_scale)

                QTest.keyClick(studio.viewer, Qt.Key.Key_Minus)
                app.processEvents()
                self.assertAlmostEqual(studio.viewer.transform().m11(), fit_scale, places=3)

                QTest.keyClick(studio.viewer, Qt.Key.Key_1)
                app.processEvents()
                self.assertAlmostEqual(studio.viewer.transform().m11(), 1.0, places=3)

                QTest.keyClick(studio.viewer, Qt.Key.Key_0)
                app.processEvents()
                self.assertAlmostEqual(studio.viewer.transform().m11(), fit_scale, places=3)

                # 창 수준 Ctrl+= / Ctrl+- / Ctrl+0
                studio.tabs.setFocus()
                app.processEvents()
                QTest.keyClick(studio.tabs, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertGreater(studio.viewer.transform().m11(), fit_scale)
                QTest.keyClick(studio.tabs, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
                app.processEvents()
                self.assertAlmostEqual(studio.viewer.transform().m11(), fit_scale, places=3)
            finally:
                self._close_studio(studio)

    def test_search_no_flicker_keeps_previous_results_until_ready(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w13-search-') as tmp:
            root = Path(tmp)
            a = root / 'alpha_moon.png'
            b = root / 'beta_sun.png'
            Image.new('RGB', (64, 64), '#224466').save(a)
            Image.new('RGB', (64, 64), '#664422').save(b)
            studio = self._new_studio(root)
            try:
                studio.add_paths([a, b])
                _wait(app, lambda: not studio.jobs and studio.library.count() == 2)
                self.assertEqual(studio.library.proxy.rowCount(), 2)

                # 첫 검색 입력 직후(디바운스 중) 0개로 깜빡이지 않고 기존 2개 유지
                studio.search.setText('alpha')
                app.processEvents()
                self.assertTrue(studio.library.search_pending)
                self.assertEqual(studio.library.proxy.rowCount(), 2)

                _wait(app, lambda: not studio.library.search_pending)
                self.assertEqual(studio.library.proxy.rowCount(), 1)

                # 후속 타이핑 중에도 이전 1개 결과를 유지한 채 검색 완료 후 0개로 전환
                studio.search.setText('alpha_nomatch')
                app.processEvents()
                self.assertTrue(studio.library.search_pending)
                self.assertEqual(studio.library.proxy.rowCount(), 1)

                _wait(app, lambda: not studio.library.search_pending)
                self.assertEqual(studio.library.proxy.rowCount(), 0)

                # 검색어 비우기 시 즉시 전체 복원
                studio.search.clear()
                app.processEvents()
                self.assertFalse(studio.library.search_pending)
                self.assertEqual(studio.library.proxy.rowCount(), 2)
            finally:
                self._close_studio(studio)

    def test_stitch_dialog_preserves_zoom_on_parameter_change(self):
        app = _app()
        base = Image.new('RGB', (360, 280), '#285050')
        patch_img = Image.new('RGBA', (80, 100), (200, 60, 30, 200))
        ctx = {'box': [100, 80, 80, 100], 'rotation': 0}
        dlg = StitchDialog(base, patch_img, None, ctx, 8)
        dlg.show()
        try:
            _wait(app, lambda: dlg.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled() and dlg.job is None)
            self.assertTrue(dlg._has_fitted)
            fit_scale = dlg.canvas.transform().m11()

            # 확대 후 파라미터 변경 → 재렌더링 후에도 줌이 리셋되지 않아야 함
            dlg.canvas.scale(2.5, 2.5)
            zoomed_scale = dlg.canvas.transform().m11()
            self.assertGreater(zoomed_scale, fit_scale * 2.0)

            dlg.dx.setValue(6)
            _wait(app, lambda: dlg.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled() and dlg.job is None and not dlg.timer.isActive())
            self.assertAlmostEqual(dlg.canvas.transform().m11(), zoomed_scale, places=4)

            # 명시적 화면 맞춤 버튼은 확대 상태를 다시 화면 맞춤 범위로 되돌림
            dlg.fit_button.click()
            app.processEvents()
            self.assertLess(dlg.canvas.transform().m11(), zoomed_scale * 0.6)
            self.assertAlmostEqual(dlg.canvas.transform().m11(), fit_scale, delta=0.1)
        finally:
            dlg.reject()
            _wait(app, lambda: dlg.job is None)

    def test_resize_dialog_aspect_lock_and_presets(self):
        app = _app()
        dlg = ResizeDialog(Image.new('RGB', (720, 960), '#304050'))
        dlg.show()
        try:
            app.processEvents()
            self.assertTrue(dlg.lock_ratio.isChecked())

            dlg.width.setValue(360)
            self.assertEqual((dlg.width.value(), dlg.height.value()), (360, 480))

            dlg.height.setValue(1920)
            self.assertEqual((dlg.width.value(), dlg.height.value()), (1440, 1920))

            # 잠금 해제 시 독립 편집
            dlg.lock_ratio.setChecked(False)
            dlg.width.setValue(500)
            self.assertEqual((dlg.width.value(), dlg.height.value()), (500, 1920))

            # 비율이 다른 프리셋 선택 시 정확한 규격 적용
            dlg.presets.setCurrentIndex(1)  # 1024 × 1024
            self.assertEqual(dlg.settings()[:2], (1024, 1024))
            self.assertFalse(dlg.lock_ratio.isChecked())

            # 다시 비율 잠금 시 현재 1:1 비율 유지
            dlg.lock_ratio.setChecked(True)
            dlg.width.setValue(512)
            self.assertEqual((dlg.width.value(), dlg.height.value()), (512, 512))
        finally:
            dlg.reject()

    def test_export_remembers_folder_and_falls_back_when_missing(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w13-export-') as tmp:
            root = Path(tmp).resolve()
            src = root / 'source.png'
            custom_dir = root / 'custom_out'
            custom_dir.mkdir()
            Image.new('RGB', (48, 36), '#6688aa').save(src)
            studio = self._new_studio(root)
            try:
                studio.load(src)
                captured = []

                def fake_save(_parent, _title, proposed, _filt):
                    captured.append(Path(proposed))
                    return str(custom_dir / f'out_{len(captured)}.png'), 'PNG (*.png)'

                with patch('bmk_studio.app.QFileDialog.getSaveFileName', side_effect=fake_save):
                    self.assertTrue(studio.export_image())
                    self.assertEqual(captured[0].parent, studio.store.root / 'exports')
                    self.assertTrue(studio.export_image())
                    self.assertEqual(captured[1].parent, custom_dir)

                # 노트 내보내기도 기억된 폴더를 기본값으로 사용
                note_captured = []
                with patch(
                    'bmk_studio.app.QFileDialog.getSaveFileName',
                    side_effect=lambda _p, _t, proposed, _f: (note_captured.append(Path(proposed)) or '', ''),
                ):
                    studio.export_note()
                self.assertEqual(note_captured[0].parent, custom_dir)
            finally:
                self._close_studio(studio)

            # 재시작 후에도 프로필별 DB에서 내보내기 폴더 유지 및 폴더 삭제 시 안전 폴백
            studio2 = self._new_studio(root)
            try:
                studio2.load(src)
                self.assertEqual(studio2._export_dir(), custom_dir)
                shutil.rmtree(custom_dir)
                self.assertEqual(studio2._export_dir(), studio2.store.root / 'exports')
            finally:
                self._close_studio(studio2)


if __name__ == '__main__':
    unittest.main()
