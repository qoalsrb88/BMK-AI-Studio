"""Wave 2-2 회귀 테스트: 라이브러리 정렬 확장·2장 즉시 A/B 비교/Diff·A 배지·인스펙터 정리·파일 탐색 7종 고도화."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PIL.PngImagePlugin import PngInfo
from PySide6.QtCore import QItemSelectionModel, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from bmk_studio.app import Studio, configure_app
from bmk_studio.compare_browser import BrowserCompareDialog, compute_prompt_diff_text
from bmk_studio.core import inspect_image
from bmk_studio.metadata import format_key_params_summary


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


class Wave2LibAndExplorerTests(unittest.TestCase):
    def _make_studio(self, root):
        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(root / 's.ini'), QSettings.Format.IniFormat)):
            studio = Studio(root / 'data')
            studio.resize(1400, 900)
            studio.show()
            _app().processEvents()
            return studio

    def _close_studio(self, studio):
        studio.close()
        _wait(lambda: studio.closed and not studio.jobs and not studio.library.search_pending)
        studio.deleteLater()
        _app().processEvents()

    def test_metadata_summary_and_prompt_diff_helpers(self):
        info_a1111 = {
            'size': (832, 1216),
            'settings': {'Model': 'animagine_v4', 'Sampler': 'Euler a', 'Steps': '28', 'CFG scale': '7', 'Seed': '12345'},
            'branches': [],
        }
        summary = format_key_params_summary(info_a1111)
        self.assertIn('832×1216', summary)
        self.assertIn('Model: animagine_v4', summary)
        self.assertIn('Steps: 28', summary)
        self.assertIn('CFG: 7', summary)

        # ComfyUI 다중 분기는 추측하지 않고 분기 수만 안내
        info_multi = {'size': (1024, 1024), 'settings': {}, 'branches': [{'settings': {'steps': 20}}, {'settings': {'steps': 30}}]}
        multi_summary = format_key_params_summary(info_multi)
        self.assertIn('ComfyUI 분기 2개', multi_summary)
        self.assertNotIn('Steps: 20', multi_summary)

        diff = compute_prompt_diff_text(
            {'positive': '1girl, blue eyes, sunset', 'negative': 'lowres'},
            {'positive': '1girl, green eyes, sunset, smile', 'negative': 'lowres, blurry'},
            'a.png',
            'b.png',
        )
        self.assertIn('blue eyes', diff)
        self.assertIn('green eyes', diff)
        self.assertIn('smile', diff)
        self.assertIn('blurry', diff)

        # 양쪽 모두 기록된 프롬프트가 없으면 '같음'으로 단정하지 않고 기록 없음을 안내
        empty_diff = compute_prompt_diff_text({'positive': '', 'negative': ''}, {'positive': '', 'negative': ''})
        self.assertIn('기록된 프롬프트/네거티브가 없습니다', empty_diff)

        # 한쪽만 비어 있으면 기록 없음 명시
        one_side = compute_prompt_diff_text({'positive': '1girl', 'negative': ''}, {'positive': '', 'negative': ''})
        self.assertIn('기록 없음', one_side)

        # NovelAI V4/V5 캐릭터 프롬프트·네거티브 차이 감지
        nai_a = {
            'positive': '2girls, outdoor',
            'negative': 'lowres',
            'characters': [
                {'field': 'v4_prompt', 'characters': [{'char_caption': '1girl, blue eyes'}]},
                {'field': 'v4_negative_prompt', 'characters': [{'char_caption': 'hat'}]},
            ],
        }
        nai_b = {
            'positive': '2girls, outdoor',
            'negative': 'lowres',
            'characters': [
                {'field': 'v4_prompt', 'characters': [{'char_caption': '1girl, green eyes'}]},
                {'field': 'v4_negative_prompt', 'characters': [{'char_caption': 'hat, glasses'}]},
            ],
        }
        nai_diff = compute_prompt_diff_text(nai_a, nai_b, 'nai_a.png', 'nai_b.png')
        self.assertIn('캐릭터 1 프롬프트', nai_diff)
        self.assertIn('blue eyes', nai_diff)
        self.assertIn('green eyes', nai_diff)
        self.assertIn('캐릭터 1 네거티브', nai_diff)
        self.assertIn('glasses', nai_diff)

        # JPEG EXIF UserComment에 NovelAI JSON이 들어 있을 때도 inspect_image -> compute_prompt_diff_text가 캐릭터 차이를 감지
        import json as _json
        with tempfile.TemporaryDirectory(prefix='bmk-w22-exif-') as tmp:
            p1 = Path(tmp) / 'nai1.webp'
            p2 = Path(tmp) / 'nai2.webp'
            base_im = Image.new('RGB', (32, 32), '#445566')
            for dest, eye in ((p1, 'blue eyes'), (p2, 'amber eyes')):
                payload = _json.dumps({
                    'prompt': '2girls, outdoor',
                    'uc': 'lowres',
                    'v4_prompt': {'caption': {'base_caption': '2girls, outdoor', 'char_captions': [{'char_caption': f'1girl, {eye}'}]}},
                    'v4_negative_prompt': {'caption': {'base_caption': 'lowres', 'char_captions': [{'char_caption': 'hat'}]}},
                })
                exif = base_im.getexif()
                exif[0x9286] = b'ASCII\x00\x00\x00' + payload.encode('ascii')
                base_im.save(dest, format='WEBP', exif=exif.tobytes())
            exif_diff = compute_prompt_diff_text(inspect_image(p1), inspect_image(p2), p1.name, p2.name)
            self.assertIn('blue eyes', exif_diff)
            self.assertIn('amber eyes', exif_diff)

    def test_library_sort_extensions_instant_ab_compare_pin_and_inspector_organize(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w22-lib-') as tmp:
            root = Path(tmp)
            p_small = root / 'c_small.png'
            p_mid = root / 'a_mid.png'
            p_big = root / 'b_big.png'

            meta_small = PngInfo()
            meta_small.add_text('parameters', '1girl, blue eyes\nNegative prompt: lowres\nSteps: 20, Sampler: Euler a, CFG scale: 7, Seed: 1')
            Image.new('RGB', (64, 64), '#304050').save(p_small, pnginfo=meta_small)

            meta_mid = PngInfo()
            meta_mid.add_text('parameters', '1girl, red eyes\nNegative prompt: blurry\nSteps: 30, Sampler: DPM++ 2M, CFG scale: 6, Seed: 2')
            meta_mid.add_text('XML:com.adobe.xmp', '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreateDate="2026-01-10T10:00:00"/></rdf:RDF></x:xmpmeta>')
            Image.new('RGB', (256, 128), '#506070').save(p_mid, pnginfo=meta_mid)

            meta_big = PngInfo()
            meta_big.add_text('XML:com.adobe.xmp', '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreateDate="2026-05-20T12:00:00"/></rdf:RDF></x:xmpmeta>')
            Image.new('RGB', (512, 512), '#708090').save(p_big, pnginfo=meta_big)

            # 수정일(mtime) 차별화: p_mid 가장 오래됨 < p_big 중간 < p_small 최신
            now = time.time()
            os.utime(p_mid, (now - 300, now - 300))
            os.utime(p_big, (now - 100, now - 100))
            os.utime(p_small, (now, now))

            studio = self._make_studio(root)
            try:
                # 이미지가 열려 있지 않을 때 A 고정 클릭 시 체크 상태 원복 확인
                studio.pin_button.click()
                self.assertFalse(studio.pin_button.isChecked())
                self.assertIsNone(getattr(studio, 'compare_path', None))

                studio.add_paths([p_small, p_mid, p_big], open_first=True)
                _wait(lambda: not studio.jobs and len(studio.library.sort_meta) == 3)

                # 대량 update_sort_meta 연속 호출 시 매 건마다 proxy.invalidate()하지 않고 디바운스
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('mtime_desc'))
                orig_small_meta = studio.library.sort_meta[str(p_small.resolve())]
                inv_count = [0]
                orig_inv = studio.library.proxy.invalidate

                def counted_inv(*a, **kw):
                    inv_count[0] += 1
                    return orig_inv(*a, **kw)

                with patch.object(studio.library.proxy, 'invalidate', side_effect=counted_inv):
                    # 연속 25회 갱신 중에는 즉시 invalidate하지 않고 타이머를 계속 연장(디바운스)
                    for i in range(25):
                        studio.library.update_sort_meta(str(p_small.resolve()), f'{1000 + i}:10', '')
                    self.assertTrue(studio.library._sort_meta_timer.isActive())
                    self.assertEqual(inv_count[0], 0)
                    time.sleep(0.08)
                    rem_before = studio.library._sort_meta_timer.remainingTime()
                    studio.library.update_sort_meta(str(p_small.resolve()), '2000:10', '')
                    rem_after = studio.library._sort_meta_timer.remainingTime()
                    self.assertGreater(rem_after, rem_before)
                    self.assertEqual(inv_count[0], 0)
                    _wait(lambda: inv_count[0] == 1, timeout=2.0)
                self.assertEqual(inv_count[0], 1)
                studio.library.sort_meta[str(p_small.resolve())] = orig_small_meta
                studio.library.proxy.invalidate()

                def order():
                    return [
                        Path(studio.library.proxy.data(studio.library.proxy.index(i, 0), Qt.ItemDataRole.UserRole)).name
                        for i in range(studio.library.proxy.rowCount())
                    ]

                # 파일명 오름/내림
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('name_asc'))
                self.assertEqual(order(), ['a_mid.png', 'b_big.png', 'c_small.png'])
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('name_desc'))
                self.assertEqual(order(), ['c_small.png', 'b_big.png', 'a_mid.png'])

                # 수정일 최신/오래된 순
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('mtime_desc'))
                self.assertEqual(order(), ['c_small.png', 'b_big.png', 'a_mid.png'])
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('mtime_asc'))
                self.assertEqual(order(), ['a_mid.png', 'b_big.png', 'c_small.png'])

                # 생성일 최신/오래된 순 (지연 워커 적재 후 생성일 없는 c_small.png는 항상 맨 뒤)
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('created_desc'))
                _wait(lambda: not studio.jobs and studio.library._sort_meta_full)
                self.assertEqual(order(), ['b_big.png', 'a_mid.png', 'c_small.png'])
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('created_asc'))
                self.assertEqual(order(), ['a_mid.png', 'b_big.png', 'c_small.png'])

                # 해상도 큰 순
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('pixels_desc'))
                self.assertEqual(order(), ['b_big.png', 'a_mid.png', 'c_small.png'])

                # 인스펙터 1클릭 즐겨찾기·별점·컬렉션 표시/해제 및 별점 정렬
                studio.load(p_small)
                self.assertIn('64×64', studio.params_summary.text())
                self.assertIn('Steps: 20', studio.params_summary.text())
                studio.inspector_star_buttons[4].click()  # ★5
                self.assertEqual(studio.library.favorite_ratings.get(str(p_small.resolve())), 5)
                studio.load(p_mid)
                studio.inspector_star_buttons[1].click()  # ★2
                self.assertEqual(studio.library.favorite_ratings.get(str(p_mid.resolve())), 2)
                studio.sort_order.setCurrentIndex(studio.sort_order.findData('rating_desc'))
                self.assertEqual(order(), ['c_small.png', 'a_mid.png', 'b_big.png'])

                # 같은 별점 다시 클릭하면 별점 해제(0, 즐겨찾기 유지)
                studio.inspector_star_buttons[1].click()
                self.assertEqual(studio.library.favorite_ratings.get(str(p_mid.resolve())), 0)
                studio.inspector_fav_btn.click()  # 즐겨찾기 해제
                self.assertNotIn(str(p_mid.resolve()), studio.library.favorite_ratings)

                # 컬렉션 드래그 드롭 직후 인스펙터 칩 즉시 갱신 및 1클릭 해제
                with studio.store.db:
                    studio.store.db.execute('INSERT OR IGNORE INTO collections VALUES(?)', ('FavSet',))
                studio.drop_collection('FavSet', [str(p_mid.resolve())])
                self.assertEqual(len(studio.inspector_collections.chips), 1)
                studio.remove_current_collection('FavSet')
                self.assertEqual(len(studio.inspector_collections.chips), 0)

                # A 고정 토글
                studio.pin_compare()
                self.assertEqual(studio.compare_path, str(p_mid.resolve()))
                self.assertEqual(studio.pin_button.text(), 'A 고정됨')
                self.assertTrue(studio.pin_button.isChecked())
                studio.pin_compare()
                self.assertIsNone(studio.compare_path)
                self.assertEqual(studio.pin_button.text(), 'A 고정')
                self.assertFalse(studio.pin_button.isChecked())

                # 2장 다중 선택 시 A 고정 없이 즉시 A/B 비교 다이얼로그(프롬프트 Diff 탭 포함) 실행
                studio.library.clearSelection()
                for row in range(2):
                    idx = studio.library.proxy.index(row, 0)
                    studio.library.selectionModel().select(idx, QItemSelectionModel.SelectionFlag.Select)
                app.processEvents()
                captured = {}

                def inspect_compare():
                    dlg = app.activeModalWidget()
                    if isinstance(dlg, BrowserCompareDialog):
                        captured['diff'] = dlg.prompt_diff.toPlainText()
                        captured['tabs'] = dlg.info_tabs.count()
                        dlg.reject()
                    else:
                        QTimer.singleShot(20, inspect_compare)

                QTimer.singleShot(20, inspect_compare)
                studio.compare_selection()
                _wait(lambda: 'diff' in captured and not studio.jobs)
                self.assertEqual(captured['tabs'], 2)
                self.assertIn('eyes', captured['diff'])

                studio.sort_order.setCurrentIndex(studio.sort_order.findData('created_desc'))
                studio.save_browser_state()
            finally:
                self._close_studio(studio)

            # 재기동 시 생성일 정렬 기준 복원 및 백그라운드 워커 적재 확인
            studio2 = self._make_studio(root)
            try:
                self.assertEqual(studio2.sort_order.currentData(), 'created_desc')
                _wait(lambda: not studio2.jobs and studio2.library._sort_meta_full)
                order2 = [
                    Path(studio2.library.proxy.data(studio2.library.proxy.index(i, 0), Qt.ItemDataRole.UserRole)).name
                    for i in range(studio2.library.proxy.rowCount())
                ]
                self.assertEqual(order2, ['b_big.png', 'a_mid.png', 'c_small.png'])
            finally:
                self._close_studio(studio2)

    def test_disk_browser_sort_persist_history_restore_badges_dblclick_splitter_meta_and_filter_count(self):
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w22-disk-') as tmp:
            root = Path(tmp)
            folder = root / 'pics'
            child = folder / 'sub'
            child.mkdir(parents=True)
            img1 = folder / 'alpha.png'
            img2 = folder / 'beta.png'
            meta = PngInfo()
            meta.add_text('parameters', 'cyberpunk street\nNegative prompt: lowres\nSteps: 25, Sampler: Euler a, CFG scale: 6.5, Seed: 77')
            Image.new('RGB', (120, 90), '#204060').save(img1, pnginfo=meta)
            Image.new('RGB', (80, 80), '#604020').save(img2)
            Image.new('RGB', (64, 64), '#307030').save(child / 'gamma.png')

            studio = self._make_studio(root)
            try:
                studio.workspace_mode.setCurrentIndex(2)
                d = studio.disk_browser
                d.navigate(str(folder))
                _wait(lambda: d.folder == str(folder) and not d.scan_job)

                # 우측 수직 스플리터 존재 확인
                self.assertEqual(d.right_split.orientation(), Qt.Orientation.Vertical)
                self.assertEqual(d.right_split.count(), 2)

                # 필터 결과 수 표시 확인
                d.search.setText('alpha')
                self.assertIn('필터 결과 1 / 3개', d.status.text())
                d.search.clear()
                self.assertIn('3개 항목', d.status.text())
                self.assertNotIn('필터 결과', d.status.text())

                # 메타 요약 표시 및 좁은 폭에서도 원문 전체 복사 확인
                def find_row(name):
                    return next(
                        d.proxy.index(i, 0)
                        for i in range(d.proxy.rowCount())
                        if d.proxy.data(d.proxy.index(i, 0), Qt.ItemDataRole.UserRole)[1] == name
                    )

                alpha_idx = find_row('alpha.png')
                d.view.setCurrentIndex(alpha_idx)
                _wait(lambda: 'Steps: 25' in d.meta_summary.full)
                self.assertFalse(d.meta_summary_row.isHidden())
                # 우측 패널을 극도로 좁혀 엘라이드를 유도한 뒤 요약 복사 클릭 시 원문 전체가 복사되는지 확인
                d.meta_summary.setFixedWidth(60)
                app.processEvents()
                self.assertIn('…', d.meta_summary.text())
                d.meta_copy_button.click()
                self.assertEqual(app.clipboard().text(), d.meta_summary.full)
                self.assertIn('Seed: 77', app.clipboard().text())

                # 정렬 변경 저장 및 뒤로가기 다중 선택 복원 확인 (정렬 후 인덱스 재조회)
                d.sort.setCurrentIndex(3)  # 수정일 ↓
                self.assertEqual(d.state['sort'], 3)
                alpha_idx = find_row('alpha.png')
                beta_idx = find_row('beta.png')
                d.view.selectionModel().clearSelection()
                d.view.selectionModel().select(alpha_idx, QItemSelectionModel.SelectionFlag.Select)
                d.view.selectionModel().select(beta_idx, QItemSelectionModel.SelectionFlag.Select)
                d.view.selectionModel().setCurrentIndex(alpha_idx, QItemSelectionModel.SelectionFlag.NoUpdate)
                d.navigate(str(child))
                _wait(lambda: d.folder == str(child) and not d.scan_job)
                d.travel(-1)
                _wait(lambda: d.folder == str(folder) and not d.scan_job)
                app.processEvents()
                cur_row = d.proxy.data(d.view.currentIndex(), Qt.ItemDataRole.UserRole)
                self.assertIsNotNone(cur_row)
                self.assertEqual(cur_row[1], 'alpha.png')
                selected_names = {r[1] for r in d.selected_rows()}
                self.assertEqual(selected_names, {'alpha.png', 'beta.png'})

                # 더블클릭 열기 취소 시 미등록 및 파일 탐색 모드 유지 확인
                alpha_idx = find_row('alpha.png')
                self.assertFalse(d.is_in_library(str(img1)))
                with patch.object(studio, 'confirm_image_change', return_value=False):
                    self.assertFalse(d.double_click_item(alpha_idx))
                self.assertFalse(d.is_in_library(str(img1)))
                self.assertEqual(studio.workspace_mode.currentIndex(), 2)

                # 라이브러리 등록 배지 & 이미지 더블클릭 작업 화면 진입 확인
                self.assertTrue(d.double_click_item(alpha_idx))
                _wait(lambda: not studio.jobs)
                self.assertTrue(d.is_in_library(str(img1)))
                self.assertEqual(studio.workspace_mode.currentIndex(), 1)
                self.assertEqual(studio.path, img1.resolve())

                # 목록에서 제거 시 등록 배지 즉시 해제
                studio.remove_library_paths([str(img1.resolve())])
                self.assertFalse(d.is_in_library(str(img1)))

                d.save()
            finally:
                self._close_studio(studio)

            # 재기동 시 파일 탐색 정렬 기준 복원 확인
            studio2 = self._make_studio(root)
            try:
                self.assertEqual(studio2.disk_browser.sort.currentIndex(), 3)
            finally:
                self._close_studio(studio2)

    def test_disk_browser_large_folder_history_scroll_and_multi_selection_restore(self):
        """100개 초과(Batched) 폴더에서 하단 스크롤+다중 선택 후 뒤로가기 시 스크롤과 선택이 모두 복원되는지 확인."""
        app = _app()
        with tempfile.TemporaryDirectory(prefix='bmk-w22-large-') as tmp:
            root = Path(tmp)
            folder = root / 'many'
            child = folder / 'sub'
            child.mkdir(parents=True)
            base = Image.new('RGB', (16, 16), '#334455')
            for i in range(120):
                base.save(folder / f'img_{i:03d}.png')
            base.save(child / 'inside.png')

            studio = self._make_studio(root)
            try:
                studio.workspace_mode.setCurrentIndex(2)
                d = studio.disk_browser
                d.navigate(str(folder))
                _wait(lambda: d.folder == str(folder) and not d.scan_job)
                # Batched 레이아웃 완료를 유도해 하단 항목까지 스크롤
                d.view.setLayoutMode(d.view.LayoutMode.SinglePass)
                d.view.doItemsLayout()
                d.view.setLayoutMode(d.view.LayoutMode.Batched)
                app.processEvents()
                targets = []
                for name in ('img_105.png', 'img_106.png', 'img_107.png'):
                    idx = next(
                        d.proxy.index(i, 0)
                        for i in range(d.proxy.rowCount())
                        if d.proxy.data(d.proxy.index(i, 0), Qt.ItemDataRole.UserRole)[1] == name
                    )
                    targets.append(idx)
                d.view.selectionModel().clearSelection()
                for idx in targets:
                    d.view.selectionModel().select(idx, QItemSelectionModel.SelectionFlag.Select)
                d.view.selectionModel().setCurrentIndex(targets[0], QItemSelectionModel.SelectionFlag.NoUpdate)
                app.processEvents()
                vbar = d.view.verticalScrollBar()
                self.assertGreater(vbar.maximum(), 100)
                target_scroll = max(100, int(vbar.maximum() * 0.5))
                vbar.setValue(target_scroll)
                app.processEvents()
                saved_scroll = vbar.value()
                self.assertGreater(saved_scroll, 50)

                d.navigate(str(child))
                _wait(lambda: d.folder == str(child) and not d.scan_job)
                d.travel(-1)
                _wait(lambda: d.folder == str(folder) and not d.scan_job)
                app.processEvents()
                time.sleep(0.05)
                app.processEvents()

                self.assertEqual({r[1] for r in d.selected_rows()}, {'img_105.png', 'img_106.png', 'img_107.png'})
                self.assertEqual(d.proxy.data(d.view.currentIndex(), Qt.ItemDataRole.UserRole)[1], 'img_105.png')
                self.assertAlmostEqual(d.view.verticalScrollBar().value(), saved_scroll, delta=20)
                self.assertEqual(d.view.layoutMode(), d.view.LayoutMode.Batched)

                # 선택 해제(0개) + 스크롤 맨 위(0) 상태에서 이동 후 뒤로가기: 선택이 되살아나지 않고 스크롤도 0 유지
                d.view.selectionModel().clearSelection()
                d.view.verticalScrollBar().setValue(0)
                app.processEvents()
                d.navigate(str(child))
                _wait(lambda: d.folder == str(child) and not d.scan_job)
                d.travel(-1)
                _wait(lambda: d.folder == str(folder) and not d.scan_job)
                app.processEvents()
                time.sleep(0.05)
                app.processEvents()
                self.assertEqual(d.selected_rows(), [])
                self.assertEqual(d.view.verticalScrollBar().value(), 0)
                self.assertFalse(d.add.isEnabled())
            finally:
                self._close_studio(studio)


if __name__ == '__main__':
    unittest.main()
