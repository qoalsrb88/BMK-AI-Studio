"""Wave 1-2 고DPI(125%/150%) 및 치명 UX 버그 수정 회귀 테스트."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QEvent, QRect, QSettings, qInstallMessageHandler
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QListView, QWidget

from bmk_studio import app as app_mod
from bmk_studio import appearance
from bmk_studio.chips import ChipRow
from bmk_studio.compare_browser import BrowserCompareDialog
from bmk_studio.dialogs import CompareDialog, MaskDialog, ResizeDialog, RevisionDialog, ToneDialog
from bmk_studio.hints import HintListWidget
from bmk_studio.note_transfer import NoteTransferDialog
from bmk_studio.stitch_dialog import StitchDialog
from bmk_studio.ui_helpers import fit_to_screen
from bmk_studio.wildcard_dialog import WildcardDialog
from bmk_studio.workspace import filmstrip_height
from bmk_studio.cards import caption_height


def _ensure_app():
    app = QApplication.instance() or QApplication([])
    app_mod.configure_app(app)
    return app


class _FakeScreen:
    def __init__(self, width, height):
        self._rect = QRect(0, 0, width, height)

    def availableGeometry(self):
        return self._rect


class Wave1UxDpiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_fit_to_screen_and_nine_large_dialogs_clamped_on_150_percent_laptop(self):
        app = _ensure_app()
        # 1920x1080 @ 150% DPI 작업영역(작업표시줄 제외 1280x672) 시뮬레이션
        small_screen = _FakeScreen(1280, 672)
        large_screen = _FakeScreen(1920, 1040)

        probe = QDialog()
        try:
            with patch.object(probe, 'screen', return_value=small_screen), \
                 patch.object(QApplication, 'primaryScreen', return_value=small_screen):
                w, h = fit_to_screen(probe, 1200, 850)
                self.assertLessEqual(w, 1280 - 48)
                self.assertLessEqual(h, 672 - 72)
            with patch.object(probe, 'screen', return_value=large_screen), \
                 patch.object(QApplication, 'primaryScreen', return_value=large_screen):
                w2, h2 = fit_to_screen(probe, 1200, 850)
                self.assertEqual((w2, h2), (1200, 850))
            with patch.object(probe, 'screen', return_value=None), \
                 patch.object(QApplication, 'primaryScreen', return_value=None):
                w3, h3 = fit_to_screen(probe, 700, 500)
                self.assertEqual((w3, h3), (700, 500))
        finally:
            probe.deleteLater()

        # 대형 다이얼로그 9개 모두가 1280x672 화면 이내로 클램핑되는지 실체 생성 검증
        img_a = Image.new('RGB', (128, 128), '#446688')
        img_b = Image.new('RGB', (128, 128), '#884466')
        src_path = self.root / 'sample.png'
        img_a.save(src_path)
        info = {'positive': 'p', 'negative': 'n', 'source': 'test', 'size': [128, 128], 'settings': {}, 'branches': []}
        ctx = {'base': str(src_path), 'base_hash': 'h', 'box': [0, 0, 64, 64], 'rotation': 0}

        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(self.root / 's.ini'), QSettings.Format.IniFormat)):
            studio = app_mod.Studio(self.root / 'profile')
            try:
                with patch.object(QWidget, 'screen', return_value=small_screen), \
                     patch.object(QApplication, 'primaryScreen', return_value=small_screen):
                    dialogs = [
                        BrowserCompareDialog((str(src_path), info, img_a), (str(src_path), info, img_b), studio),
                        CompareDialog(img_a, img_b, studio),
                        ResizeDialog(img_a, studio),
                        MaskDialog(img_a, None, studio),
                        ToneDialog(img_a, img_b, 0.8, 3, False, studio),
                        RevisionDialog([(1, '2026-01-01', '{"prompt":"a"}', 't', '')], studio),
                        StitchDialog(img_a, img_b, None, ctx, 8, studio),
                        WildcardDialog(self.root / 'wc', 'pos', 'neg', studio),
                        NoteTransferDialog(studio, str(src_path), [('원본 프롬프트', 'prompt', 'hello', True)]),
                    ]
                    self.assertEqual(len(dialogs), 9)
                    for dlg in dialogs:
                        try:
                            size = dlg.size()
                            self.assertLessEqual(size.width(), 1280 - 48, type(dlg).__name__)
                            self.assertLessEqual(size.height(), 672 - 72, type(dlg).__name__)
                        finally:
                            if hasattr(dlg, 'timer') and dlg.timer.isActive():
                                dlg.timer.stop()
                            if hasattr(dlg, 'job') and dlg.job is not None and dlg.job.isRunning():
                                dlg.job.wait(5000)
                            dlg.close()
                            dlg.deleteLater()
            finally:
                app.processEvents()
                studio.close()
                studio.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()

    def test_hints_pixel_size_font_emits_no_qt_pointsize_warning(self):
        app = _ensure_app()
        warnings = []

        def handler(_mode, _ctx, message):
            if 'setPointSizeF' in message:
                warnings.append(message)

        prev = qInstallMessageHandler(handler)
        widget = HintListWidget('비어 있는 상태 안내 문구')
        try:
            font = QFont('Malgun Gothic')
            font.setPixelSize(13)
            self.assertEqual(font.pointSizeF(), -1.0)
            widget.setFont(font)
            widget.resize(320, 200)
            widget.show()
            widget.grab()
            app.processEvents()
            self.assertEqual(warnings, [])
        finally:
            qInstallMessageHandler(prev)
            widget.close()
            widget.deleteLater()
            app.processEvents()

    def test_progressbar_stylesheet_and_pixmap_dpr(self):
        _ensure_app()
        for mode in ('light', 'dark'):
            css = appearance.stylesheet(appearance.tokens(mode))
            self.assertNotIn('max-height:16px', css)
            self.assertIn('min-height:22px', css)

        p1 = appearance.pixmap('folder', 64, dpr=1.0)
        p15 = appearance.pixmap('folder', 64, dpr=1.5)
        p2 = appearance.pixmap('folder', 64, dpr=2.0)
        self.assertEqual((p1.width(), p1.height()), (64, 64))
        self.assertAlmostEqual(p1.devicePixelRatio(), 1.0, places=2)
        self.assertEqual((p15.width(), p15.height()), (96, 96))
        self.assertAlmostEqual(p15.devicePixelRatio(), 1.5, places=2)
        self.assertEqual((p2.width(), p2.height()), (128, 128))
        self.assertAlmostEqual(p2.devicePixelRatio(), 2.0, places=2)
        self.assertAlmostEqual(p15.deviceIndependentSize().width(), 64.0, places=1)

    def test_chip_row_elides_overflowing_chip_and_keeps_short_chip_exact(self):
        app = _ensure_app()
        row = ChipRow('전체 이미지')
        try:
            row.resize(210, 40)
            row.show()
            long_text = '검색: ' + 'super_long_prompt_filter_keyword_' * 3
            row.set_chips([(long_text, lambda: None), ('세로', lambda: None)])
            app.processEvents()
            self.assertEqual(row.minimumSizeHint().width(), 0)
            long_btn, short_btn = row.widgets[0], row.widgets[1]
            self.assertLessEqual(long_btn.width(), 210)
            self.assertTrue(long_btn.text().endswith('  ×'))
            self.assertNotEqual(long_btn.text(), long_text + '  ×')
            self.assertIn(long_text, long_btn.toolTip())
            self.assertEqual(short_btn.text(), '세로  ×')
        finally:
            row.close()
            row.deleteLater()
            app.processEvents()

    def test_filmstrip_dynamic_height_and_min_window_and_saved_note_banner(self):
        app = _ensure_app()
        view = QListView()
        try:
            small_font = QFont('Malgun Gothic')
            small_font.setPixelSize(12)
            view.setFont(small_font)
            h_small = filmstrip_height(view, 96)
            self.assertGreaterEqual(h_small, 96 + 16 + caption_height(view.fontMetrics()) + 12)

            big_font = QFont('Malgun Gothic')
            big_font.setPixelSize(20)
            view.setFont(big_font)
            h_big = filmstrip_height(view, 96)
            self.assertGreater(h_big, h_small)
        finally:
            view.deleteLater()

        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(self.root / 's2.ini'), QSettings.Format.IniFormat)):
            w = app_mod.Studio(self.root / 'profile2')
            try:
                # 최소 창 760px 완화: 1080p @ 150% 작업영역(1280x672, 클라이언트 ~640px) 이내
                self.assertEqual(w.minimumWidth(), 1120)
                self.assertLessEqual(w.minimumHeight(), 620)

                nid = w.store.save_note('전달 테스트', {'prompt': 'hello'})
                w.transferred_note = nid
                w.show()
                w.saved_note_banner.show()
                w.open_saved_note.show()
                w.saved_note_timer.start()
                app.processEvents()
                self.assertTrue(w.saved_note_banner.isVisible())
                self.assertTrue(w.open_saved_note.isVisible())

                # 저장한 노트 열기 클릭 시 배너가 즉시 숨겨지고 노트 탭으로 이동
                w.open_saved_note.click()
                app.processEvents()
                self.assertEqual(w.main_tabs.currentIndex(), 2)
                self.assertFalse(w.saved_note_banner.isVisible())
                self.assertFalse(w.saved_note_timer.isActive())

                # 이미지 탭에서 다시 보인 뒤 닫기 버튼 클릭 시 숨김
                w.main_tabs.setCurrentIndex(1)
                w.saved_note_banner.show()
                w.saved_note_timer.start()
                app.processEvents()
                self.assertTrue(w.saved_note_banner.isVisible())
                w.saved_note_close.click()
                app.processEvents()
                self.assertFalse(w.saved_note_banner.isVisible())
                self.assertFalse(w.saved_note_timer.isActive())

                # 이미지 탭에서 배너 표시 중 노트 탭으로 직접 이동해도 자동 숨김
                w.saved_note_banner.show()
                w.saved_note_timer.start()
                w.main_tabs.setCurrentIndex(2)
                app.processEvents()
                self.assertFalse(w.saved_note_banner.isVisible())
                self.assertFalse(w.saved_note_timer.isActive())
            finally:
                w.close()
                self.assertFalse(w.saved_note_timer.isActive())
                w.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()


if __name__ == '__main__':
    unittest.main()
