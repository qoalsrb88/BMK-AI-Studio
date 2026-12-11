"""Wave 3-3 회귀 테스트: 크롭 변 핸들/스왑/중앙정렬, WebP/JPEG/빠른 내보내기, 색상 정규화 미리보기, 브레드크럼/자동완성, 와일드카드 삽입/랜덤시드, 프롬프트 가중치/카운터."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QDoubleSpinBox, QLabel

from bmk_studio import app as app_mod
from bmk_studio.color import srgb_profile
from bmk_studio.core import fingerprint, save_derived
from bmk_studio.crop_ui import edge_resized_box
from bmk_studio.disk_browser import breadcrumb_segments, folder_completions
from bmk_studio.prompt_highlight import (
    PromptEdit,
    adjust_prompt_weight,
    count_prompt_stats,
    format_prompt_stats,
)
from bmk_studio.wildcard_dialog import WildcardDialog


def _ensure_app():
    return QApplication.instance() or QApplication([])


class Wave3UxPolishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def _new_studio(self, name='studio'):
        app = _ensure_app()
        app_mod.configure_app(app)
        ini = str(self.root / f'{name}.ini')
        with patch.object(app_mod, 'QSettings', side_effect=lambda *a: QSettings(ini, QSettings.Format.IniFormat)):
            w = app_mod.Studio(self.root / name)
        return w

    def _close_studio(self, w):
        app = _ensure_app()
        app.processEvents()
        w.confirm_image_change = lambda: True
        w.close()
        deadline = time.monotonic() + 10
        while w.jobs and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()

    def test_crop_edge_resize_ratio_swap_and_center(self):
        """4방향 변 핸들(자유/고정 비율)·비율 가로/세로 스왑·중앙정렬 동작을 검증."""
        # 자유 비율 4방향 변 리사이즈
        self.assertEqual(edge_resized_box((100, 100, 200, 160), 'n', (200, 60), (500, 400), 0, 1), (100, 60, 200, 200))
        self.assertEqual(edge_resized_box((100, 100, 200, 160), 's', (200, 320), (500, 400), 0, 1), (100, 100, 200, 220))
        self.assertEqual(edge_resized_box((100, 100, 200, 160), 'w', (40, 180), (500, 400), 0, 1), (40, 100, 260, 160))
        self.assertEqual(edge_resized_box((100, 100, 200, 160), 'e', (420, 180), (500, 400), 0, 1), (100, 100, 320, 160))

        # 고정 비율(4:3) 변 리사이즈: 중심 유지 + 비율 유지 + 이미지 경계 안
        box = edge_resized_box((100, 100, 160, 120), 's', (180, 280), (500, 400), 4 / 3, 1)
        self.assertEqual(box[1], 100)
        self.assertEqual(box[3], 180)
        self.assertEqual(box[2], 240)
        self.assertEqual(box[0], 60)

        # Studio 실제 마우스 변 드래그 + 비율 스왑 + 중앙정렬
        app = _ensure_app()
        src = self.root / 'crop_src.png'
        Image.new('RGB', (400, 300), '#336699').save(src)
        w = self._new_studio('crop_studio')
        try:
            w.show()
            w.load(src)
            w.tabs.setCurrentIndex(3)
            w.crop_toggle.setChecked(True)
            app.processEvents()
            w.viewer.actual_size()
            app.processEvents()

            w.set_box((80, 60, 200, 120))
            edge_e = w.viewer.crop_edge_points()['e']
            start_pt = w.viewer.mapFromScene(QPointF(*edge_e))
            self.assertEqual(w.viewer.crop_hit(start_pt), 'e')
            end_pt = w.viewer.mapFromScene(QPointF(340, 120))
            QTest.mousePress(w.viewer.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start_pt)
            QTest.mouseMove(w.viewer.viewport(), end_pt)
            QTest.mouseRelease(w.viewer.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_pt)
            app.processEvents()
            self.assertEqual(w.box, (80, 60, 260, 120))

            # 중앙정렬
            w.center_crop_box()
            self.assertEqual(w.box, ((400 - 260) // 2, (300 - 120) // 2, 260, 120))

            # 비율 가로/세로 스왑 (2:3 <-> 3:2)
            w.ratio.setCurrentText('2:3')
            w.swap_crop_ratio()
            self.assertEqual(w.ratio.currentText(), '3:2')
            w.swap_crop_ratio()
            self.assertEqual(w.ratio.currentText(), '2:3')
        finally:
            self._close_studio(w)

    def test_save_derived_webp_jpeg_and_quick_export_preserve_original(self):
        """WebP(손실/무손실)·JPEG(알파 흰배경)·빠른 내보내기가 원본 불변과 .bmk.json 사이드카를 지키는지 검증."""
        src = self.root / 'rgba_src.png'
        Image.new('RGBA', (64, 48), (40, 120, 200, 128)).save(src, icc_profile=srgb_profile())
        before_hash = fingerprint(src)

        # WebP 손실 & 무손실
        img = Image.open(src)
        try:
            webp_out = save_derived(img, self.root / 'out.webp', {'source': str(src)}, image_format='WEBP', quality=85)
            self.assertEqual(webp_out.suffix, '.webp')
            self.assertTrue(Path(str(webp_out) + '.bmk.json').is_file())
            meta_w = json.loads(Path(str(webp_out) + '.bmk.json').read_text(encoding='utf-8'))
            self.assertEqual(meta_w['export_format'], 'WEBP')
            self.assertEqual(meta_w['export_quality'], 85)
            with Image.open(webp_out) as check_w:
                self.assertEqual(check_w.format, 'WEBP')
                self.assertEqual(check_w.size, (64, 48))

            webp_ll = save_derived(img, self.root / 'out_ll.webp', {'source': str(src)}, image_format='WEBP', lossless=True)
            with Image.open(webp_ll) as check_ll:
                self.assertEqual(check_ll.getpixel((0, 0)), (40, 120, 200, 128))

            # JPEG: RGBA 알파를 흰 배경으로 안전 합성해 RGB 저장 + 원본 불변
            jpg_out = save_derived(img, self.root / 'out.jpg', {'source': str(src)}, image_format='JPEG', quality=90)
            self.assertEqual(jpg_out.suffix, '.jpg')
            self.assertTrue(Path(str(jpg_out) + '.bmk.json').is_file())
            with Image.open(jpg_out) as check_j:
                self.assertEqual(check_j.format, 'JPEG')
                self.assertEqual(check_j.mode, 'RGB')
                self.assertEqual(check_j.size, (64, 48))
        finally:
            img.close()

        # Studio 빠른 내보내기(대화상자 없이 저장 + 자동 넘버링 + 원본 불변)
        w = self._new_studio('export_studio')
        try:
            w.load(src)
            w.appearance['export_format'] = 'WEBP'
            w.appearance['export_quality'] = 88
            w.appearance['export_lossless'] = False
            self.assertTrue(w.quick_export_image())
            self.assertTrue(w.quick_export_image())
            exports = sorted((w.store.root / 'exports').glob('*.webp'))
            self.assertEqual(len(exports), 2)
            for exp in exports:
                self.assertTrue(Path(str(exp) + '.bmk.json').is_file())
            self.assertEqual(fingerprint(src), before_hash)
        finally:
            self._close_studio(w)

    def test_color_normalization_dialog_live_preview(self):
        """ICC/HDR 색상 정규화 다이얼로그에서 실시간 미리보기 픽스맵이 갱신되고 취소·적용이 안전한지 검증."""
        app = _ensure_app()
        src = self.root / 'hdr_preview.png'
        Image.new('RGBA', (40, 30), (30, 90, 160, 255)).save(src, icc_profile=srgb_profile())
        w = self._new_studio('color_studio')
        try:
            w.load(src)
            preview_checked = {'ok': False}

            def inspect_and_close():
                dlg = app.activeModalWidget()
                if dlg is None or dlg.windowTitle() != '원본 색상 정규화':
                    return
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    app.processEvents()
                    labels = [l for l in dlg.findChildren(QLabel) if not l.pixmap().isNull()]
                    if len(labels) >= 2:
                        preview_checked['ok'] = True
                        break
                    time.sleep(0.02)
                # 노출 변경해도 크래시 없이 처리 후 Cancel
                spin = dlg.findChild(QDoubleSpinBox)
                if spin:
                    spin.setValue(1.0)
                    app.processEvents()
                dlg.reject()

            QTimer.singleShot(40, inspect_and_close)
            w.normalize_color()
            self.assertTrue(preview_checked['ok'])
        finally:
            self._close_studio(w)

    def test_disk_browser_breadcrumbs_and_address_folder_completions(self):
        """파일 탐색 클릭형 브레드크럼 이동과 주소창 하위 폴더 자동완성(UNC 제외)을 검증."""
        tree_root = self.root / 'browse_root'
        sub_alpha = tree_root / 'alpha_chars'
        sub_apricot = tree_root / 'apricot_bg'
        sub_beta = tree_root / 'beta_other'
        deep = sub_alpha / 'nested'
        for d in (sub_alpha, sub_apricot, sub_beta, deep):
            d.mkdir(parents=True, exist_ok=True)
        (tree_root / 'sample.png').write_bytes(b'not_dir')

        # 순수 함수: 브레드크럼 분해 및 폴더 자동완성
        segs = breadcrumb_segments(str(deep))
        self.assertEqual(segs[-2][0], 'alpha_chars')
        self.assertEqual(segs[-1], ('nested', str(deep)))

        comp_a = folder_completions(str(tree_root) + os.sep + 'a')
        self.assertEqual(comp_a, sorted([str(sub_alpha), str(sub_apricot)], key=str.casefold))
        comp_all = folder_completions(str(tree_root) + os.sep)
        self.assertEqual(len(comp_all), 3)
        # UNC 네트워크 경로는 즉시 빈 목록 반환(UI 블로킹 방지)
        self.assertEqual(folder_completions(r'\\server\share\dir'), [])

        # 실제 DiskBrowser 위젯 브레드크럼 클릭 이동 검증
        app = _ensure_app()
        w = self._new_studio('disk_studio')
        try:
            w.show()
            w.main_tabs.setCurrentIndex(0)
            app.processEvents()
            w.disk_browser.set_active(True)
            w.disk_browser.navigate(str(deep))
            deadline = time.monotonic() + 10
            while (w.disk_browser.scan_job or w.disk_browser.folder != str(deep)) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(w.disk_browser.folder, str(deep))
            self.assertTrue(w.disk_browser.breadcrumbs.isVisible())
            # 상위 세그먼트('alpha_chars') 버튼 클릭 -> 해당 폴더로 이동
            alpha_btn = next(b for b in w.disk_browser.breadcrumbs._buttons if b.text() == 'alpha_chars')
            alpha_btn.click()
            deadline = time.monotonic() + 10
            while (w.disk_browser.scan_job or w.disk_browser.folder != str(sub_alpha)) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(w.disk_browser.folder, str(sub_alpha))
            w.disk_browser.set_active(False)
        finally:
            self._close_studio(w)

    def test_wildcard_insert_and_random_seed_plus_prompt_weight_and_counter(self):
        """와일드카드 자동 삽입·랜덤 시드, 프롬프트 Ctrl+↑/↓ 가중치 조절 및 글자/태그 수 카운터를 검증."""
        app = _ensure_app()
        # 1) 프롬프트 가중치 순수 로직(A1111 + NovelAI + 1.0 언래핑 + 커서 자동 태그 선택)
        t1, s1, e1 = adjust_prompt_weight('1girl, blue sky, sunset', 9, 9, 0.1)
        self.assertEqual(t1, '1girl, (blue sky:1.1), sunset')
        self.assertEqual(t1[s1:e1], '(blue sky:1.1)')
        t2, s2, e2 = adjust_prompt_weight(t1, s1, e1, 0.1)
        self.assertEqual(t2, '1girl, (blue sky:1.2), sunset')
        t3, s3, e3 = adjust_prompt_weight(t2, s2, e2, -0.2)
        self.assertEqual(t3, '1girl, blue sky, sunset')
        self.assertEqual(t3[s3:e3], 'blue sky')
        # NovelAI 문법 가중치 조절
        tn, sn, en = adjust_prompt_weight('1.2::red hair::, smile', 3, 3, 0.1)
        self.assertEqual(tn, '1.3::red hair::, smile')
        tn2, _, _ = adjust_prompt_weight('1.1::red hair::', 0, 15, -0.1)
        self.assertEqual(tn2, 'red hair')

        # 2) 글자/태그 수 카운터(주석 줄 제외)
        sample_prompt = '// comment line\nmasterpiece, best quality,\n1girl, blue sky'
        self.assertEqual(count_prompt_stats(sample_prompt), (len(sample_prompt), 4))
        self.assertIn('4태그', format_prompt_stats(sample_prompt))

        # 3) PromptEdit 실제 Ctrl+↑ / Ctrl+↓ / Ctrl+Z 단일 Undo 및 ReadOnly 보호
        ed = PromptEdit()
        try:
            ed.setPlainText('cat, red hat, dog')
            cur = ed.textCursor()
            cur.setPosition(7)  # 'red hat' 안
            ed.setTextCursor(cur)
            QTest.keyClick(ed, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(ed.toPlainText(), 'cat, (red hat:1.1), dog')
            QTest.keyClick(ed, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(ed.toPlainText(), 'cat, (red hat:1.2), dog')
            ed.undo()
            self.assertEqual(ed.toPlainText(), 'cat, (red hat:1.1), dog')
            QTest.keyClick(ed, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(ed.toPlainText(), 'cat, red hat, dog')

            ed.setReadOnly(True)
            QTest.keyClick(ed, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(ed.toPlainText(), 'cat, red hat, dog')
        finally:
            ed.deleteLater()

        # 4) WildcardDialog 자동 삽입 + 랜덤 시드 + 확장 미리보기
        wc_dir = self.root / 'wc'
        wc_dir.mkdir()
        (wc_dir / 'color.txt').write_text('red\nblue\ngreen\ngold\nsilver\n', encoding='utf-8')
        inserted_log = []
        def on_ins(idx, tok):
            inserted_log.append((idx, tok))
            return '1girl, ' + tok
        dlg = WildcardDialog(wc_dir, '1girl', '', on_insert=on_ins)
        try:
            dlg.name.setText('color')
            self.assertTrue(dlg.insert_token())
            self.assertEqual(inserted_log, [(0, '__color__')])
            self.assertEqual(dlg.originals[0], '1girl, __color__')
            before_seed = dlg.seed.value()
            dlg.randomize_seed()
            self.assertNotEqual(dlg.seed.value(), before_seed)
            self.assertIsNotNone(dlg.result)
            self.assertTrue(dlg.apply.isEnabled())
            self.assertNotIn('__color__', dlg.result)
        finally:
            dlg.deleteLater()

        # 5) Studio 프롬프트 헤더 카운터 실시간 연동 확인
        w = self._new_studio('prompt_studio')
        try:
            w.draft.setPlainText('1girl, blue eyes, silver hair')
            app.processEvents()
            self.assertIn('3태그', w.work_prompt_header.counter_label.text())
        finally:
            self._close_studio(w)


if __name__ == '__main__':
    unittest.main()
