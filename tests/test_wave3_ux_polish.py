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

        # 고정 비율(2:3)에서 x=0 왼쪽 경계에 붙은 영역도 n/s 변으로 바깥 확장 가능해야 함
        edge_box = edge_resized_box((0, 212, 400, 600), 'n', (200, 0), (1536, 1024), 2 / 3, 1)
        self.assertEqual(edge_box[0], 0)
        self.assertEqual(edge_box[1], 0)
        self.assertGreater(edge_box[2], 400)
        self.assertGreater(edge_box[3], 600)
        self.assertAlmostEqual(edge_box[2] / edge_box[3], 2 / 3, places=2)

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
        """WebP(손실/무손실·투명 RGB 보존)·JPEG(알파 흰배경)·ICC 안전성·빠른 내보내기 격리를 검증."""
        src = self.root / 'rgba_src.png'
        im_src = Image.new('RGBA', (64, 48), (40, 120, 200, 128))
        # 완전 투명(alpha=0) 유색 픽셀 포함
        im_src.putpixel((1, 1), (200, 100, 50, 0))
        im_src.save(src, icc_profile=srgb_profile())
        before_hash = fingerprint(src)

        # WebP 손실 & 무손실 (exact=True로 alpha=0 픽셀 RGB까지 완전 보존)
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
                self.assertTrue(check_w.info.get('icc_profile'))

            webp_ll = save_derived(img, self.root / 'out_ll.webp', {'source': str(src)}, image_format='WEBP', lossless=True)
            with Image.open(webp_ll) as check_ll:
                self.assertEqual(check_ll.getpixel((0, 0)), (40, 120, 200, 128))
                self.assertEqual(check_ll.getpixel((1, 1)), (200, 100, 50, 0))

            # 비-RGB(CMYK) ICC는 WebP뿐 아니라 기본 PNG 출력에서도 승계·삽입되지 않아야 함
            cmyk_dummy = Image.new('RGBA', (16, 16), (10, 20, 30, 255))
            cmyk_dummy.info['icc_profile'] = b'\x00' * 16 + b'CMYK' + b'\x00' * 108
            cmyk_webp = save_derived(cmyk_dummy, self.root / 'cmyk_guard.webp', {'source': str(src)}, image_format='WEBP')
            with Image.open(cmyk_webp) as check_c:
                self.assertFalse(check_c.info.get('icc_profile'))
            cmyk_png = save_derived(cmyk_dummy, self.root / 'cmyk_guard.png', {'source': str(src)}, image_format='PNG')
            with Image.open(cmyk_png) as check_p:
                self.assertFalse(check_p.info.get('icc_profile'))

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

        # Studio 빠른 내보내기 + 필터 PNG 선택 + 노트/탐색 탭 단축키 격리 및 이미지 본문 분리
        w = self._new_studio('export_studio')
        try:
            w.load(src)
            w.draft.setPlainText('image_a_prompt')
            w.save_draft()
            w.appearance['export_format'] = 'WEBP'
            w.appearance['export_quality'] = 88
            w.appearance['export_lossless'] = False
            self.assertTrue(w.quick_export_image())
            self.assertTrue(w.quick_export_image())
            exports = sorted((w.store.root / 'exports').glob('*.webp'))
            self.assertEqual(len(exports), 2)
            for exp in exports:
                self.assertTrue(Path(str(exp) + '.bmk.json').is_file())

            # 기본 형식 WEBP 상태에서 PNG 필터 + 확장자 없는 경로 선택 -> PNG로 저장
            with patch.object(app_mod.QFileDialog, 'getSaveFileName', return_value=(str(self.root / 'filter_png_noext'), 'PNG (*.png)')):
                self.assertTrue(w.export_image())
            self.assertTrue((self.root / 'filter_png_noext.png').is_file())

            # 파일 탐색 탭에서는 Ctrl+Shift+E 단축키 차단
            w.main_tabs.setCurrentIndex(0)
            self.assertFalse(w.quick_export_shortcut())

            # 별도 노트 B 편집 중(main_tabs=2, note_mode=True)에는 단축키 차단 & 직접 내보내기 시에도 이미지 A 작업 본문만 기록
            w.main_tabs.setCurrentIndex(2)
            w.new_note()
            w.note_title.setText('secret_note_b')
            w.draft.setPlainText('note_b_prompt_must_not_leak')
            w.save_draft()
            self.assertTrue(w.note_mode)
            self.assertFalse(w.quick_export_shortcut())
            export_dir = w._export_dir()
            before_webps = set(export_dir.glob('*.webp'))
            self.assertTrue(w.quick_export_image())
            created_webps = set(export_dir.glob('*.webp')) - before_webps
            self.assertEqual(len(created_webps), 1)
            newest = next(iter(created_webps))
            meta_iso = json.loads(Path(str(newest) + '.bmk.json').read_text(encoding='utf-8'))
            self.assertEqual(meta_iso['work']['prompt'], 'image_a_prompt')
            self.assertNotIn('note_b_prompt_must_not_leak', json.dumps(meta_iso))
            # 이미지 라이브러리 탭(이미지 작업 모드)에서는 Ctrl+Shift+E 단축키 정상 동작
            w.main_tabs.setCurrentIndex(1)
            self.assertFalse(w.note_mode)
            self.assertTrue(w.quick_export_shortcut())
            self.assertEqual(fingerprint(src), before_hash)
        finally:
            self._close_studio(w)

    def test_color_normalization_dialog_live_preview(self):
        """ICC/HDR 색상 정규화 다이얼로그에서 비동기 실시간 미리보기(초기·HDR 노출 변경)와 취소가 안전한지 검증."""
        app = _ensure_app()
        src = self.root / 'hdr_preview.png'
        Image.new('RGBA', (40, 30), (30, 90, 160, 255)).save(src, icc_profile=srgb_profile())
        w = self._new_studio('color_studio')
        try:
            w.load(src)
            preview_checked = {'icc_ok': False, 'hdr_ok': False}

            def inspect_and_close():
                dlg = app.activeModalWidget()
                if dlg is None or dlg.windowTitle() != '원본 색상 정규화':
                    return
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    app.processEvents()
                    labels = [l for l in dlg.findChildren(QLabel) if not l.pixmap().isNull()]
                    if len(labels) >= 2:
                        preview_checked['icc_ok'] = True
                        break
                    time.sleep(0.02)
                # HDR 모드로 전환 + 노출 변경 후 비동기 미리보기 텍스트 갱신 확인
                from PySide6.QtWidgets import QComboBox
                combos = dlg.findChildren(QComboBox)
                if combos:
                    combos[0].setCurrentIndex(1)
                spin = dlg.findChild(QDoubleSpinBox)
                if spin:
                    spin.setValue(1.5)
                deadline2 = time.monotonic() + 5
                while time.monotonic() < deadline2:
                    app.processEvents()
                    if any('+1.5 EV' in l.text() for l in dlg.findChildren(QLabel)):
                        preview_checked['hdr_ok'] = True
                        break
                    time.sleep(0.02)
                dlg.reject()

            QTimer.singleShot(40, inspect_and_close)
            w.normalize_color()
            self.assertTrue(preview_checked['icc_ok'])
            self.assertTrue(preview_checked['hdr_ok'])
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
        # 파일이 350개 이상 있는 출력 폴더에서도 뒤쪽 이름의 하위 폴더가 누락되지 않아야 함
        many_dir = self.root / 'many_files'
        many_dir.mkdir()
        for i in range(350):
            (many_dir / f'ComfyUI_{i:05d}_.png').write_bytes(b'')
        late_sub = many_dir / 'zzz_upscaled'
        late_sub.mkdir()
        self.assertEqual(folder_completions(str(many_dir) + os.sep + 'zzz'), [str(late_sub)])
        # UNC 네트워크 경로는 즉시 빈 목록 반환(UI 블로킹 방지)
        self.assertEqual(folder_completions(r'\\server\share\dir'), [])

        # 실제 DiskBrowser 위젯 브레드크럼 클릭 이동 및 비동기 자동완성 검증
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
            # 비동기 주소창 자동완성 확인
            w.disk_browser.address.setText(str(tree_root) + os.sep + 'a')
            w.disk_browser.update_address_completions()
            deadline = time.monotonic() + 5
            while (w.disk_browser.address_complete_job or not w.disk_browser.address_model.stringList()) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(w.disk_browser.address_model.stringList(), comp_a)
            # 주소 입력 변경 시 이전 경로 후보가 즉시 무효화되어야 함
            w.disk_browser.address.setText(str(tree_root) + os.sep + 'b')
            w.disk_browser._on_address_edited(w.disk_browser.address.text())
            self.assertEqual(w.disk_browser.address_model.stringList(), [])
            w.disk_browser.address_complete_timer.stop()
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
        # NovelAI 문법 가중치 조절 및 다중 태그 가중치 그룹 내부 커서 인식
        tn, sn, en = adjust_prompt_weight('1.2::red hair::, smile', 3, 3, 0.1)
        self.assertEqual(tn, '1.3::red hair::, smile')
        tn2, _, _ = adjust_prompt_weight('1.1::red hair::', 0, 15, -0.1)
        self.assertEqual(tn2, 'red hair')
        # 쉼표 포함 A1111 / NAI 그룹 내부 커서에서도 문법을 깨지 않고 그룹 전체 가중치 증감
        tg1, _, _ = adjust_prompt_weight('(masterpiece, best quality:1.2)', 16, 16, 0.1)
        self.assertEqual(tg1, '(masterpiece, best quality:1.3)')
        tg2, _, _ = adjust_prompt_weight('1.2::red hair, blue eyes::', 18, 18, 0.1)
        self.assertEqual(tg2, '1.3::red hair, blue eyes::')
        # ±5 초과 기존 가중치에서도 임의 클램프 없이 정확히 증감
        self.assertEqual(adjust_prompt_weight('(cat:6)', 2, 2, 0.1)[0], '(cat:6.1)')
        self.assertEqual(adjust_prompt_weight('(flat color:-18.0)', 5, 5, 0.1)[0], '(flat color:-17.9)')
        self.assertEqual(adjust_prompt_weight('7.5::boost::', 6, 6, -0.1)[0], '7.4::boost::')
        # // 주석 줄은 가중치 단축키로 변형되지 않아야 함(단일·혼합 다중 줄 모두)
        self.assertEqual(adjust_prompt_weight('// 메모 주석', 4, 4, 0.1)[0], '// 메모 주석')
        self.assertEqual(adjust_prompt_weight('// 메모\ncat', 0, len('// 메모\ncat'), 0.1)[0], '// 메모\n(cat:1.1)')
        self.assertEqual(adjust_prompt_weight('cat\n// 메모\ndog', 0, len('cat\n// 메모\ndog'), 0.1)[0], '(cat:1.1)\n// 메모\n(dog:1.1)')
        # 중첩 가중치 내부 커서에서는 가장 안쪽 그룹만 조절
        self.assertEqual(adjust_prompt_weight('((cat:1.2):1.4)', 3, 3, 0.1)[0], '((cat:1.3):1.4)')
        # 숫자로 끝나는 NovelAI 본문(예: persona 5)과 닫는 :: 충돌 없이 조절
        self.assertEqual(adjust_prompt_weight('1.2::persona 5::', 8, 8, 0.1)[0], '1.3::persona 5::')
        # 다중 그룹 전체 선택 시 잘못 언래핑/오파싱하지 않고 안전하게 감싸기
        self.assertEqual(adjust_prompt_weight('(a:1.1), (b:1.2)', 0, 16, 0.1)[0], '((a:1.1), (b:1.2):1.1)')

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

        # 콜백 거절 시 성공 표시 대신 False 반환
        dlg_reject = WildcardDialog(wc_dir, '1girl', '', on_insert=lambda _i, _t: None)
        try:
            dlg_reject.name.setText('color')
            self.assertFalse(dlg_reject.insert_token())
            self.assertEqual(dlg_reject.inserted_tokens, [])
        finally:
            dlg_reject.deleteLater()

        # 5) Studio 실제 경로: 빈 새 노트에서 와일드카드 2회 삽입 + 확장 적용 & 헤더 카운터 연동
        w = self._new_studio('prompt_studio')
        try:
            w.draft.setPlainText('1girl, blue eyes, silver hair')
            app.processEvents()
            self.assertIn('3태그', w.work_prompt_header.counter_label.text())

            # 빈 새 노트 생성 -> 와일드카드 대화상자에서 2회 연속 삽입 후 확장 결과 적용
            w.main_tabs.setCurrentIndex(2)
            w.new_note()
            self.assertIsNone(w.note_id)
            wc_root = w.store.root / 'wildcards'
            wc_root.mkdir(parents=True, exist_ok=True)
            (wc_root / 'color.txt').write_text('crimson\n', encoding='utf-8')
            (wc_root / 'mood.txt').write_text('serene\n', encoding='utf-8')
            applied = {'ins1': False, 'ins2': False}

            def drive_wildcard():
                dlg_live = app.activeModalWidget()
                if not isinstance(dlg_live, WildcardDialog):
                    return
                dlg_live.name.setText('color')
                applied['ins1'] = dlg_live.insert_token()
                dlg_live.name.setText('mood')
                applied['ins2'] = dlg_live.insert_token()
                dlg_live.preview()
                dlg_live.accept()

            QTimer.singleShot(30, drive_wildcard)
            w.expand_work_wildcards()
            self.assertTrue(applied['ins1'])
            self.assertTrue(applied['ins2'])
            self.assertIsNotNone(w.note_id)
            self.assertEqual(w.draft.toPlainText(), 'crimson, serene')
        finally:
            self._close_studio(w)


if __name__ == '__main__':
    unittest.main()
