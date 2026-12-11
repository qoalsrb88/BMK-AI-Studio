"""Wave 2-3 회귀 테스트: MaskCanvas 레이어/팬/커서/단축키, ToneDialog 캐싱, 회전/반전, Redo 스택, 원본 보기 배지, 편집 초기화."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bmk_studio.app import Studio, configure_app
from bmk_studio.core import fingerprint
from bmk_studio.dialogs import MaskDialog, ToneDialog


def _app():
    app = QApplication.instance() or QApplication([])
    configure_app(app)
    return app


def _wait(check, timeout=15.0):
    app = _app()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if check():
            return
        time.sleep(0.01)
    raise AssertionError('조건 대기 시간 초과')


def _quadrant_image(width=80, height=60):
    """4분면이 서로 다른 색(좌상=빨강, 우상=초록, 좌하=파랑, 우하=노랑)인 비대칭 테스트 이미지."""
    im = Image.new('RGBA', (width, height), (0, 0, 0, 255))
    arr = np.asarray(im).copy()
    hw, hh = width // 2, height // 2
    arr[:hh, :hw] = [220, 40, 40, 255]    # 좌상: 빨강
    arr[:hh, hw:] = [40, 200, 40, 255]    # 우상: 초록
    arr[hh:, :hw] = [40, 80, 220, 255]    # 좌하: 파랑
    arr[hh:, hw:] = [230, 210, 40, 255]   # 우하: 노랑
    return Image.fromarray(arr, mode='RGBA')


class Wave2ImageEditTests(unittest.TestCase):
    def _make_studio(self, root):
        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(root / 's.ini'), QSettings.Format.IniFormat)):
            studio = Studio(root / 'data')
            studio.resize(1400, 900)
            studio.show()
            _app().processEvents()
            return studio

    def _close_studio(self, studio):
        with patch.object(studio, 'confirm_image_change', return_value=True):
            studio.close()
        _wait(lambda: studio.closed and not studio.jobs and not studio.library.search_pending)
        studio.deleteLater()
        _app().processEvents()

    def test_mask_canvas_layers_pan_cursor_and_shortcuts(self):
        app = _app()
        img = _quadrant_image(400, 300)
        dlg = MaskDialog(img)
        try:
            dlg.resize(900, 700)
            dlg.show()
            app.processEvents()
            canvas = dlg.canvas

            # 레이어 분리: 베이스 이미지와 오버레이가 별도 아이템이며 paint 시 alpha_composite를 호출하지 않음
            self.assertIsNot(canvas._base_item, canvas._overlay_item)
            self.assertGreater(canvas._overlay_item.zValue(), canvas._base_item.zValue())
            self.assertGreater(canvas._cursor_item.zValue(), canvas._overlay_item.zValue())
            base_before = canvas._base_item

            canvas.fill(0)
            with patch('bmk_studio.dialogs.Image.alpha_composite', side_effect=AssertionError('alpha_composite 호출 금지')):
                canvas.undo_stack.append(canvas.mask.copy())
                canvas.redo_stack.clear()
                canvas.paint(QPointF(200, 150))
                canvas.last = None
            self.assertIs(canvas._base_item, base_before)
            self.assertGreater(canvas.result().getpixel((200, 150)), 0)

            # [ / ] 단축키로 브러시 크기 조절 + 실제 크기 커서 반지름 동기화
            initial_brush = dlg.brush_spin.value()
            dlg.adjust_brush(1)
            self.assertGreater(dlg.brush_spin.value(), initial_brush)
            r_big = canvas.brush_radius_scene()
            dlg.adjust_brush(-1)
            self.assertEqual(dlg.brush_spin.value(), initial_brush)
            dlg.adjust_brush(-1)
            self.assertLess(dlg.brush_spin.value(), initial_brush)
            self.assertLess(canvas.brush_radius_scene(), r_big)

            # X 단축키로 추가/지우기 토글 및 커서 펜 색상 변경
            self.assertFalse(canvas.erase)
            dlg.toggle_erase_mode()
            self.assertTrue(canvas.erase)
            self.assertEqual(dlg.mode_combo.currentIndex(), 1)
            self.assertEqual(canvas._cursor_item.pen().color().name().lower(), '#ff5a5f')
            dlg.toggle_erase_mode()
            self.assertFalse(canvas.erase)
            self.assertEqual(canvas._cursor_item.pen().color().name().lower(), '#22d3aa')

            # Ctrl+Z 획 취소 및 Ctrl+Y 다시 실행
            canvas.undo()
            self.assertEqual(canvas.result().getpixel((200, 150)), 0)
            self.assertTrue(dlg.redo_button.isEnabled())
            canvas.redo()
            self.assertGreater(canvas.result().getpixel((200, 150)), 0)
            self.assertFalse(dlg.redo_button.isEnabled())

            # 확대 후 Space+드래그 팬 시 마스크를 변경하지 않고 스크롤바만 이동
            canvas.scale(4.0, 4.0)
            app.processEvents()
            canvas.horizontalScrollBar().setValue(100)
            canvas.verticalScrollBar().setValue(100)
            before_mask = canvas.mask.tobytes()
            h_before = canvas.horizontalScrollBar().value()
            v_before = canvas.verticalScrollBar().value()

            canvas.setFocus()
            QTest.keyPress(canvas, Qt.Key.Key_Space)
            self.assertTrue(canvas._space_pan)
            p1 = QPointF(220, 220)
            p2 = QPointF(160, 170)
            ev_press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, p1, p1, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            ev_move = QMouseEvent(QMouseEvent.Type.MouseMove, p2, p2, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            ev_rel = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, p2, p2, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            canvas.mousePressEvent(ev_press)
            canvas.mouseMoveEvent(ev_move)
            canvas.mouseReleaseEvent(ev_rel)
            QTest.keyRelease(canvas, Qt.Key.Key_Space)

            self.assertEqual(canvas.mask.tobytes(), before_mask)
            self.assertNotEqual((canvas.horizontalScrollBar().value(), canvas.verticalScrollBar().value()), (h_before, v_before))
            self.assertFalse(canvas._space_pan)

            # 중클릭 드래그 팬도 마스크를 변경하지 않고 스크롤 이동
            h_mid = canvas.horizontalScrollBar().value()
            v_mid = canvas.verticalScrollBar().value()
            m_press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, p2, p2, Qt.MouseButton.MiddleButton, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier)
            m_move = QMouseEvent(QMouseEvent.Type.MouseMove, p1, p1, Qt.MouseButton.NoButton, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier)
            m_rel = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, p1, p1, Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            canvas.mousePressEvent(m_press)
            canvas.mouseMoveEvent(m_move)
            canvas.mouseReleaseEvent(m_rel)
            self.assertEqual(canvas.mask.tobytes(), before_mask)
            self.assertNotEqual((canvas.horizontalScrollBar().value(), canvas.verticalScrollBar().value()), (h_mid, v_mid))
        finally:
            dlg.reject()
            dlg.deleteLater()
            app.processEvents()

    def test_tone_dialog_caches_corrected_on_split_drag(self):
        app = _app()
        content = _quadrant_image(120, 90)
        ref = Image.new('RGB', (120, 90), (200, 160, 120))
        calls = [0]
        from bmk_studio import dialogs as dlg_mod
        real_apply = dlg_mod.apply_tone_delta

        def counted_apply(*a, **kw):
            calls[0] += 1
            return real_apply(*a, **kw)

        with patch('bmk_studio.dialogs.apply_tone_delta', side_effect=counted_apply):
            dlg = ToneDialog(content, ref, 0.8, 3, False)
            try:
                dlg.show()
                _wait(lambda: dlg.before is not None and not dlg.job.isRunning())
                self.assertEqual(calls[0], 1)

                # 분할 슬라이더를 여러 번 움직여도 apply_tone_delta 재호출 0회
                for pos in (0, 25, 50, 75, 100, 40):
                    dlg.split.setValue(pos)
                    app.processEvents()
                self.assertEqual(calls[0], 1)

                # 강도 슬라이더를 바꿀 때만 정확히 1회 재계산
                dlg.strength.setValue(120)
                app.processEvents()
                self.assertEqual(calls[0], 2)
                dlg.split.setValue(60)
                app.processEvents()
                self.assertEqual(calls[0], 2)
            finally:
                dlg.reject()
                _wait(lambda: not dlg.job.isRunning())
                dlg.deleteLater()
                app.processEvents()

    def test_rotate_flip_redo_stack_view_badge_and_reset_edits_preserve_original(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w23-edit-') as tmp:
            root = Path(tmp)
            img_path = root / 'quad.png'
            _quadrant_image(80, 60).save(img_path)
            orig_hash = fingerprint(img_path)

            studio = self._make_studio(root)
            try:
                studio.add_paths([img_path], open_first=True)
                _wait(lambda: studio.path == img_path.resolve() and not studio.jobs)
                studio.workspace_mode.setCurrentIndex(1)
                app.processEvents()

                # 초기 상태 배지 및 Undo/Redo/초기화 버튼 상태
                self.assertFalse(studio.view_mode_badge.isHidden())
                self.assertIn('원본과 동일', studio.view_mode_badge.text())
                self.assertFalse(studio.undo_button.isEnabled())
                self.assertFalse(studio.redo_button.isEnabled())
                self.assertFalse(studio.reset_edits_button.isEnabled())

                # 반시계 90° 회전: (80x60) -> (60x80), 기존 우상(초록)이 좌상으로 이동
                studio.rotate(-90)
                self.assertEqual(studio.current.size, (60, 80))
                self.assertEqual(studio.current.getpixel((5, 5))[:3], (40, 200, 40))
                self.assertEqual(studio.operations[-1], {'rotate': -90})
                self.assertIn('편집 1건', studio.view_mode_badge.text())
                self.assertTrue(studio.undo_button.isEnabled())
                self.assertTrue(studio.reset_edits_button.isEnabled())

                # 180° 회전: 좌상(초록)이 우하로 이동
                studio.rotate(180)
                self.assertEqual(studio.current.size, (60, 80))
                self.assertEqual(studio.current.getpixel((55, 75))[:3], (40, 200, 40))
                self.assertEqual(studio.operations[-1], {'rotate': 180})

                # Undo 후 Redo(단축키 및 메서드) 검증
                studio.undo()
                self.assertEqual(studio.current.getpixel((5, 5))[:3], (40, 200, 40))
                self.assertTrue(studio.redo_button.isEnabled())
                studio.viewer.setFocus()
                app.processEvents()
                studio.redo_shortcut()
                self.assertEqual(studio.current.getpixel((55, 75))[:3], (40, 200, 40))
                self.assertFalse(studio.redo_button.isEnabled())

                # 텍스트 에디터 포커스 시 Ctrl+Shift+Z / redo_shortcut은 텍스트 Redo 우선
                studio.draft.setPlainText('base')
                cursor = studio.draft.textCursor()
                cursor.movePosition(cursor.MoveOperation.End)
                studio.draft.setTextCursor(cursor)
                studio.draft.insertPlainText(' extra')
                studio.draft.undo()
                self.assertEqual(studio.draft.toPlainText(), 'base')
                studio.draft.setFocus()
                app.processEvents()
                studio.redo_shortcut()
                self.assertEqual(studio.draft.toPlainText(), 'base extra')

                # 좌우 반전 / 상하 반전 픽셀 검증 (원본에서 새로 시작)
                studio.reset_edits()
                self.assertEqual(studio.current.size, (80, 60))
                self.assertEqual(studio.operations, [])
                np.testing.assert_array_equal(np.asarray(studio.current), np.asarray(studio.original))

                # 편집 초기화 직후 Ctrl+Z(undo)로 직전 편집 상태 완전 복구 가능
                studio.undo()
                self.assertEqual(studio.current.size, (60, 80))
                self.assertEqual(len(studio.operations), 2)

                # 다시 초기화 후 좌우 반전 + 상하 반전 확인
                studio.reset_edits()
                studio.flip('horizontal')
                # 좌우 반전: 좌상은 원래 우상(초록), 우상은 원래 좌상(빨강)
                self.assertEqual(studio.current.getpixel((5, 5))[:3], (40, 200, 40))
                self.assertEqual(studio.current.getpixel((75, 5))[:3], (220, 40, 40))
                studio.flip('vertical')
                # 상하 추가 반전: 좌상은 원래 우하(노랑)
                self.assertEqual(studio.current.getpixel((5, 5))[:3], (230, 210, 40))

                # 원본 보기 배지 표시 및 클릭 토글
                studio.show_original()
                self.assertTrue(studio.showing_original)
                self.assertIn('원본 보는 중', studio.view_mode_badge.text())
                studio.view_mode_badge.click()
                self.assertFalse(studio.showing_original)
                self.assertIn('작업본 · 편집 2건', studio.view_mode_badge.text())

                # 원본 파일은 한 비트도 변경되지 않음
                self.assertEqual(fingerprint(img_path), orig_hash)
            finally:
                self._close_studio(studio)


if __name__ == '__main__':
    unittest.main()
