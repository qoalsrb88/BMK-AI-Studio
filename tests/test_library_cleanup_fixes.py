"""원본 누락 처리, 선택 프레임 리페인트·배지, 160px 온디맨드 썸네일, 캐시 정리·데이터 초기화·종료 시 썸네일 초기화 회귀 테스트."""
import hashlib
import os
import shutil
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

from PIL import Image
from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyleOptionViewItem,
)

from bmk_studio import app as studio_app
from bmk_studio import maintenance
from bmk_studio.app import Studio, configure_app
from bmk_studio.appearance import apply_theme, tokens
from bmk_studio.cards import paint_card
from bmk_studio.core import Store, connect_db, file_stamp
from bmk_studio.data_location import LOCK, copy_data, validate_existing
from bmk_studio.maintenance import (
    RESET_BACKUP_PREFIX,
    ResetRollbackError,
    cleanup_cache_and_temp,
    clear_thumbnails,
    estimate_cache_bytes,
    format_bytes,
    reset_user_data,
)


def _app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
        configure_app(instance)
    return instance


def _wait_jobs(window, timeout=15.0):
    app = _app()
    end = time.monotonic() + timeout
    while (window.jobs or window.pending_index) and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        app.processEvents()


def _close_and_wait(window, timeout=10.0):
    app = _app()
    window.close()
    end = time.monotonic() + timeout
    while not window.closed and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    window.deleteLater()
    for _ in range(5):
        app.processEvents()


def _make_image(path: Path, color='#4a90d9', size=(120, 90)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color).save(path)
    return path


class TestMaintenanceUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='bmk-maint-')).resolve()
        self.root = self.tmp / 'data'
        self.img = _make_image(self.tmp / 'src' / 'sample.png', '#cc6633')
        store = Store(self.root)
        try:
            self.note_id = store.save_note('유지될 노트', {'prompt': 'keep me'}, category='테스트')
            store.state('appearance', {'theme': 'dark', 'clear_thumbnails_on_exit': True})
            blob = self.img.read_bytes()
            store.index_image(self.img, file_stamp(self.img), 'sample.png', blob)
            with store.db:
                store.db.execute(
                    'INSERT OR REPLACE INTO large_thumbnails VALUES(?,?,?,?)',
                    (str(self.img), file_stamp(self.img), blob * 2, time.time()),
                )
                store.db.execute(
                    'INSERT OR REPLACE INTO visual_signatures VALUES(?,?,?,?,?)',
                    (str(self.img), file_stamp(self.img), 'abcd', 1.33, 'rgb'),
                )
                store.db.execute(
                    'INSERT OR REPLACE INTO semantic_vectors VALUES(?,?,?,?,?)',
                    (str(self.img), 'prompt', 'sig', 'model', b'12345678'),
                )
                store.db.execute('INSERT OR REPLACE INTO favorites VALUES(?,?)', (str(self.img), 5))
                store.db.execute('INSERT OR REPLACE INTO collections VALUES(?)', ('중요',))
                store.db.execute('INSERT OR REPLACE INTO collection_items VALUES(?,?)', ('중요', str(self.img)))
        finally:
            store.db.close()

        folder_thumbs = self.root / 'folder-thumbnails'
        folder_thumbs.mkdir(parents=True, exist_ok=True)
        self.sha_thumb_name = hashlib.sha256(b'cache-entry').hexdigest() + '.png'
        (folder_thumbs / self.sha_thumb_name).write_bytes(b'PNGDATA12345')
        (folder_thumbs / 'result.png').write_bytes(b'USER_IMAGE_MUST_STAY')
        (folder_thumbs / 'keep.txt').write_text('not png', encoding='utf-8')
        (self.root / 'exports').mkdir(exist_ok=True)
        (self.root / 'exports' / 'out.png').write_bytes(b'export-img')
        (self.root / 'models').mkdir(exist_ok=True)
        (self.root / 'models' / 'weights.bin').write_bytes(b'weights')
        (self.root / 'wildcards').mkdir(exist_ok=True)
        (self.root / 'wildcards' / 'colors.txt').write_text('red\nblue\n', encoding='utf-8')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_estimate_and_clear_thumbnails_only_removes_sha256_cache_pngs(self):
        stats = estimate_cache_bytes(self.root)
        self.assertEqual(stats['folder_files'], 1)
        self.assertGreater(stats['small_bytes'], 0)
        self.assertGreater(stats['large_bytes'], 0)
        self.assertEqual(stats['visual_rows'], 1)
        self.assertEqual(stats['semantic_rows'], 1)
        self.assertTrue(format_bytes(stats['total_bytes']))

        res = clear_thumbnails(self.root, include_small=True, vacuum=True)
        self.assertEqual(res['folder_files'], 1)
        self.assertEqual(res['large_rows'], 1)
        self.assertEqual(res['small_rows'], 1)
        self.assertTrue(res['vacuumed'])
        self.assertFalse((self.root / 'folder-thumbnails' / self.sha_thumb_name).exists())
        # 일반 사용자 PNG와 텍스트 파일은 절대 삭제되지 않습니다.
        self.assertTrue((self.root / 'folder-thumbnails' / 'result.png').is_file())
        self.assertTrue((self.root / 'folder-thumbnails' / 'keep.txt').is_file())

        # 다시 호출하면 비울 DB 데이터가 없으므로 VACUUM을 건너뜁니다.
        res2 = clear_thumbnails(self.root, include_small=True, vacuum=True)
        self.assertEqual(res2['small_rows'], 0)
        self.assertEqual(res2['large_rows'], 0)
        self.assertFalse(res2['vacuumed'])

        with closing(connect_db(self.root / 'library.sqlite3', wal=False)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM notes').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM favorites').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM collection_items').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM large_thumbnails').fetchone()[0], 0)
            row = db.execute('SELECT searchable, length(thumbnail) FROM image_index WHERE path=?', (str(self.img),)).fetchone()
            self.assertEqual(row, ('sample.png', 0))
            self.assertEqual(db.execute('SELECT count(*) FROM visual_signatures').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM semantic_vectors').fetchone()[0], 1)

    def test_cleanup_cache_and_temp_clears_visual_and_semantic_too(self):
        res = cleanup_cache_and_temp(self.root)
        self.assertEqual(res['visual_rows'], 1)
        self.assertEqual(res['semantic_rows'], 1)
        self.assertTrue(res['vacuumed'])
        with closing(connect_db(self.root / 'library.sqlite3', wal=False)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM notes').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM visual_signatures').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM semantic_vectors').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM image_index').fetchone()[0], 1)
        self.assertTrue((self.root / 'exports' / 'out.png').is_file())
        self.assertTrue((self.root / 'models' / 'weights.bin').is_file())
        self.assertTrue((self.root / 'wildcards' / 'colors.txt').is_file())

    def test_reset_user_data_moves_only_managed_items_and_rolls_back_on_failure(self):
        (self.root / LOCK).write_text('lock', encoding='utf-8')
        prev_backup = self.root / f'{RESET_BACKUP_PREFIX}20260101-000000'
        prev_backup.mkdir()
        (prev_backup / 'old.txt').write_text('old', encoding='utf-8')
        # 사용자 원본 이미지와 무관한 하위 폴더는 초기화 시 절대 이동하지 않아야 합니다.
        user_img = _make_image(self.root / 'my_original_art.png', '#112233')
        user_dir = self.root / 'MyPhotos'
        user_dir.mkdir()
        (user_dir / 'family.png').write_bytes(b'precious')

        res = reset_user_data(self.root, keep_exports=True, keep_models=True, keep_wildcards=True)
        backup_dir = Path(res['backup_dir'])
        self.assertTrue(backup_dir.is_dir())
        self.assertIn('library.sqlite3', res['moved'])
        self.assertFalse((self.root / 'library.sqlite3').exists())
        self.assertTrue((backup_dir / 'library.sqlite3').is_file())
        self.assertTrue(user_img.is_file())
        self.assertTrue((user_dir / 'family.png').is_file())
        self.assertTrue((self.root / LOCK).is_file())
        self.assertTrue((self.root / 'exports' / 'out.png').is_file())
        self.assertTrue((self.root / 'models' / 'weights.bin').is_file())
        self.assertTrue((self.root / 'wildcards' / 'colors.txt').is_file())
        self.assertTrue((prev_backup / 'old.txt').is_file())

        # 부분 이동 실패 시 역순 롤백으로 기존 DB가 제자리에 돌아와야 합니다.
        partial_root = self.tmp / 'partial-fail'
        partial_root.mkdir()
        Store(partial_root).db.close()
        (partial_root / 'sessions').mkdir()
        (partial_root / 'sessions' / 's.png').write_bytes(b's')
        real_rename = os.rename

        def fail_on_sessions(src, dst):
            if Path(src).name == 'sessions':
                raise PermissionError('locked sessions')
            return real_rename(src, dst)

        with patch.object(maintenance.os, 'rename', side_effect=fail_on_sessions):
            with self.assertRaises(PermissionError):
                reset_user_data(partial_root)
        self.assertTrue((partial_root / 'library.sqlite3').is_file())
        self.assertFalse(any(p.name.startswith(RESET_BACKUP_PREFIX) for p in partial_root.iterdir()))

        # 롤백마저 실패하면 ResetRollbackError가 발생해 빈 DB 재생성을 차단할 수 있어야 합니다.
        def fail_move_and_rollback(src, dst):
            if Path(src).name == 'sessions':
                raise PermissionError('locked sessions')
            if Path(src).parent.name.startswith(RESET_BACKUP_PREFIX):
                raise PermissionError('rollback blocked')
            return real_rename(src, dst)

        with patch.object(maintenance.os, 'rename', side_effect=fail_move_and_rollback):
            with self.assertRaises(ResetRollbackError) as ctx:
                reset_user_data(partial_root)
        self.assertTrue(ctx.exception.backup_dir.is_dir())
        self.assertIn('library.sqlite3', ctx.exception.failed_restore)

        # 초기화된 폴더(백업만 남은 경우)에 대한 validate_existing / copy_data 호환성 확인
        empty_reset = self.tmp / 'empty-reset'
        empty_reset.mkdir()
        Store(empty_reset).db.close()
        reset_user_data(empty_reset, keep_exports=False, keep_models=False, keep_wildcards=False)
        self.assertEqual(validate_existing(empty_reset), empty_reset)

        Store(empty_reset).db.close()
        target = self.tmp / 'copied-target'
        target.mkdir()
        copy_data(empty_reset, target)
        self.assertFalse(any(p.name.startswith(RESET_BACKUP_PREFIX) for p in target.iterdir()))


class TestLibraryAndMaintenanceUI(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        self.tmp = Path(tempfile.mkdtemp(prefix='bmk-ui-fix-')).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_paint_card_separates_selected_and_current_visuals(self):
        apply_theme(self.app, 'light')
        t = tokens()
        accent_rgb = QColor(t['accent']).getRgb()[:3]
        teal_rgb = QColor('#0f766e').getRgb()[:3]

        def render(selected, current, secondary_badge=None, width=128, height=160):
            img = QImage(width, height, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.white)
            painter = QPainter(img)
            opt = QStyleOptionViewItem()
            opt.rect = QRect(0, 0, width, height)
            opt.font = self.app.font()
            opt.fontMetrics = QFontMetrics(self.app.font())
            if selected:
                opt.state |= QStyle.StateFlag.State_Selected
            paint_card(painter, opt, opt.rect, lambda p, r: p.fillRect(r, QColor('#cccccc')), 'sample.png', None, current, secondary_badge)
            painter.end()
            return img

        def has_color(img, rgb, tolerance=18):
            tr, tg, tb = rgb
            for y in range(img.height()):
                for x in range(img.width()):
                    c = img.pixelColor(x, y)
                    if abs(c.red() - tr) <= tolerance and abs(c.green() - tg) <= tolerance and abs(c.blue() - tb) <= tolerance:
                        return True
            return False

        sel_img = render(selected=True, current=False)
        self.assertTrue(has_color(sel_img, accent_rgb))
        self.assertFalse(has_color(sel_img, teal_rgb))

        cur_img = render(selected=False, current=True)
        self.assertFalse(has_color(cur_img, accent_rgb))
        self.assertTrue(has_color(cur_img, teal_rgb))

        narrow_img = render(selected=False, current=True, secondary_badge='A', width=64, height=96)
        self.assertEqual(narrow_img.width(), 64)

    def test_selection_repaint_missing_file_undo_and_bulk_cleanup(self):
        data = self.tmp / 'data'
        img_a = _make_image(self.tmp / 'imgs' / 'a.png', '#3366cc')
        img_b = _make_image(self.tmp / 'imgs' / 'b.png', '#33aa66')
        img_gone = _make_image(self.tmp / 'imgs' / 'gone.png', '#cc3333')
        img_gone2 = _make_image(self.tmp / 'imgs' / 'gone2.png', '#aa3399')

        w = Studio(data)
        try:
            w.show()
            w.add_paths([img_a, img_b, img_gone, img_gone2])
            _wait_jobs(w)
            self.assertEqual(w.library.count(), 4)

            # A → B 전환 시 라이브러리 뷰포트 리페인트가 호출되어 잔상이 남지 않음
            w.load(img_a)
            with patch.object(w.library.viewport(), 'update', wraps=w.library.viewport().update) as vp_update:
                self.assertTrue(w.load(img_b))
                self.assertGreaterEqual(vp_update.call_count, 1)

            # 원본 파일 2개 삭제
            img_gone.unlink()
            img_gone2.unlink()

            # 삭제된 파일 클릭(load) 시 원시 에러 대신 안내 다이얼로그가 뜨고 '목록에서 제거' → '되돌리기'로 즉시 복원 확인
            errors = []
            w.error = errors.append

            def click_remove():
                modal = self.app.activeModalWidget()
                self.assertIsInstance(modal, QMessageBox)
                btn = next(b for b in modal.buttons() if b.text() == '목록에서 제거')
                btn.click()

            QTimer.singleShot(0, click_remove)
            self.assertFalse(w.load(img_gone))
            self.assertEqual(errors, [])
            self.assertNotIn(str(img_gone), w.library_items)
            self.assertTrue(w.restore_removed_button.isEnabled())

            # 누락 항목 제거 되돌리기 시 현재 목록 및 해상도/정렬 메타가 실제로 복원되어야 함
            w.undo_library_removal()
            self.assertIn(str(img_gone), w.library_items)
            self.assertEqual(w.library.count(), 4)
            self.assertEqual(w.library.sort_meta[str(img_gone)][2], 120 * 90)

            # 누락 항목 2개를 '원본 없는 항목 정리…'로 백그라운드 스캔 후 일괄 제거
            def confirm_bulk():
                modal = self.app.activeModalWidget()
                if modal is None:
                    QTimer.singleShot(20, confirm_bulk)
                    return
                btn = next(b for b in modal.findChildren(QPushButton) if '목록에서 제거' in b.text())
                btn.click()

            QTimer.singleShot(30, confirm_bulk)
            w.clean_missing_library_items()
            end = time.monotonic() + 10.0
            while (str(img_gone) in w.library_items or str(img_gone2) in w.library_items) and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertNotIn(str(img_gone), w.library_items)
            self.assertNotIn(str(img_gone2), w.library_items)
            self.assertIn(str(img_a), w.library_items)
            self.assertIn(str(img_b), w.library_items)

            # 이동한 원본 재연결: b를 moved_b로 이동시킨 뒤 handle_missing_source의 재연결 경로로 복구
            img_moved = self.tmp / 'imgs' / 'moved_b.png'
            shutil.move(str(img_b), str(img_moved))

            def click_relink():
                modal = self.app.activeModalWidget()
                self.assertIsInstance(modal, QMessageBox)
                btn = next(b for b in modal.buttons() if '재연결' in b.text())
                btn.click()

            with patch.object(studio_app.QFileDialog, 'getOpenFileName', return_value=(str(img_moved), '')):
                QTimer.singleShot(0, click_relink)
                self.assertFalse(w.load(img_b))
            _wait_jobs(w)
            self.assertEqual(w.path, img_moved.resolve())
            self.assertIn(str(img_moved.resolve()), w.library_items)
            self.assertNotIn(str(img_b.resolve()), w.library_items)
        finally:
            _close_and_wait(w)

    def test_clear_thumbnails_on_exit_ondemand_recovery_and_discovery_icons(self):
        data = self.tmp / 'exit-clear'
        img_a = _make_image(self.tmp / 'imgs2' / 'first.png', '#2288aa')
        img_temp_off = _make_image(self.tmp / 'imgs2' / 'detachable.png', '#aa2222')
        sha_name = hashlib.sha256(b'disk-thumb').hexdigest() + '.png'

        w = Studio(data)
        w.show()
        w.add_paths([img_a, img_temp_off])
        _wait_jobs(w)
        w.store.save_note('보존 노트', {'prompt': 'stay'})
        folder_thumbs = data / 'folder-thumbnails'
        folder_thumbs.mkdir(exist_ok=True)
        (folder_thumbs / sha_name).write_bytes(b'thumb-bytes')

        # 기본값은 False이므로 먼저 닫았을 때 썸네일이 유지되어야 함
        self.assertFalse(bool(w.appearance.get('clear_thumbnails_on_exit', False)))
        _close_and_wait(w)
        self.assertTrue((folder_thumbs / sha_name).exists())

        # 다시 열어 종료 시 썸네일 초기화 옵션을 켜고 종료
        w2 = Studio(data)
        w2.show()
        w2.appearance['clear_thumbnails_on_exit'] = True
        w2.store.state('appearance', w2.appearance)
        _close_and_wait(w2)
        self.assertTrue(w2.closed)

        self.assertFalse((folder_thumbs / sha_name).exists())
        with closing(connect_db(data / 'library.sqlite3', wal=False)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM notes').fetchone()[0], 1)
            self.assertEqual(
                db.execute('SELECT coalesce(sum(length(thumbnail)),0) FROM image_index').fetchone()[0],
                0,
            )

        # img_temp_off를 일시 이동(외장 드라이브 분리 시뮬레이션) 후 새 세션에서 요청
        parked = self.tmp / 'parked_detachable.png'
        shutil.move(str(img_temp_off), str(parked))
        w3 = Studio(data)
        try:
            w3.show()
            item_a = w3.library_items[str(img_a.resolve())]
            item_off = w3.library_items[str(img_temp_off.resolve())]
            # discovery 벌크 아이콘 조회도 빈 썸네일에 대해 온디맨드 재생성을 요청함
            w3._discovery_icons_bulk([str(img_a.resolve())])
            w3.library.records.thumbnail(item_off)
            end = time.monotonic() + 10.0
            while (
                str(img_a.resolve()) not in w3.library.small.cache
                or str(img_temp_off.resolve()) not in w3.library.small.failed
            ) and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertIn(str(img_a.resolve()), w3.library.small.cache)
            self.assertIn(str(img_temp_off.resolve()), w3.library.small.failed)
            self.assertFalse(w3.library.records.thumbnail(item_a).isNull())
            # DB에도 재생성된 160px 썸네일이 저장되었는지 검증
            db_len_a = w3.store.db.execute(
                'SELECT length(thumbnail) FROM image_index WHERE path=?',
                (str(img_a.resolve()),),
            ).fetchone()[0]
            self.assertGreater(db_len_a, 0)

            # 외장 드라이브 재연결 후 원본을 열면 failed 캐시가 무효화되어 160px 썸네일이 재생성됨
            shutil.move(str(parked), str(img_temp_off))
            self.assertTrue(w3.load(img_temp_off))
            self.assertNotIn(str(img_temp_off.resolve()), w3.library.small.failed)
            # 유사 이미지 결과 창에서 빈 아이콘이 ready_item으로 실시간 갱신되는지 직접 확인
            from PySide6.QtWidgets import QTreeWidget
            got_icon = []
            dialog_deadline = time.monotonic() + 10.0

            def check_similar_dialog():
                dlg = self.app.activeModalWidget()
                if time.monotonic() > dialog_deadline:
                    if dlg is not None:
                        dlg.reject()
                    return
                if dlg is None:
                    QTimer.singleShot(20, check_similar_dialog)
                    return
                tree = dlg.findChild(QTreeWidget)
                if tree and tree.topLevelItemCount() > 0:
                    top = tree.topLevelItem(0)
                    if not top.icon(0).isNull():
                        got_icon.append(True)
                        dlg.accept()
                        return
                QTimer.singleShot(30, check_similar_dialog)

            QTimer.singleShot(30, check_similar_dialog)
            w3.similar_results({'groups': [[str(img_temp_off.resolve()), str(img_a.resolve())]], 'failed': [], 'cancelled': False})
            self.assertTrue(got_icon)
            self.assertIn(str(img_temp_off.resolve()), w3.library.small.cache)
            self.assertFalse(w3.library.records.thumbnail(item_off).isNull())
        finally:
            _close_and_wait(w3)

    def test_settings_cleanup_keeps_recovery_timer_and_reset_blocks_db_recreate(self):
        data = self.tmp / 'settings-flow'
        img_a = _make_image(self.tmp / 'imgs3' / 'item.png', '#557799')
        (data / 'exports').mkdir(parents=True, exist_ok=True)
        (data / 'exports' / 'saved.png').write_bytes(b'my-export')

        w = Studio(data)
        w.show()
        w.add_paths([img_a])
        _wait_jobs(w)
        w.store.save_note('테스트 노트', {'prompt': 'hello'})

        # 1) 캐시·임시 데이터 정리 승인 후 recovery_timer가 반드시 다시 켜져 있어야 함
        def accept_cleanup():
            modal = self.app.activeModalWidget()
            self.assertIsInstance(modal, QMessageBox)
            btn = next(b for b in modal.buttons() if b.text() == '캐시 정리')
            btn.click()

        QTimer.singleShot(0, accept_cleanup)
        self.assertTrue(w.cleanup_cache_dialog())
        self.assertTrue(w.recovery_timer.isActive())
        self.assertEqual(w.store.db.execute('SELECT count(*) FROM notes').fetchone()[0], 1)
        self.assertEqual(
            w.store.db.execute('SELECT coalesce(sum(length(thumbnail)),0) FROM image_index').fetchone()[0],
            0,
        )

        # 2) 사용자 데이터 초기화 승인 → 백업 이동 + 앱 종료 + 예약 색인/종료 시 새 DB 미생성 확인
        def accept_reset():
            modal = self.app.activeModalWidget()
            checkboxes = modal.findChildren(QCheckBox)
            confirm_cb = next(c for c in checkboxes if '초기화하고 앱을 종료' in c.text())
            reset_btn = next(b for b in modal.findChildren(QPushButton) if b.text() == '초기화 후 종료')
            self.assertFalse(reset_btn.isEnabled())
            confirm_cb.setChecked(True)
            self.assertTrue(reset_btn.isEnabled())

            def close_info():
                # 완료 팝업이 열린 동안 start_index와 썸네일 재도색이 불려도 DB를 재생성하지 않아야 함
                w.pending_index.add(str(img_a.resolve()))
                w.start_index()
                w.library.records.icons.clear()
                if w.library.pages:
                    w.library.pages.clear()
                if str(img_a.resolve()) in w.library_items:
                    w.library.records.thumbnail(w.library_items[str(img_a.resolve())])
                info_box = self.app.activeModalWidget()
                if isinstance(info_box, QMessageBox):
                    info_box.accept()

            QTimer.singleShot(20, close_info)
            reset_btn.click()

        QTimer.singleShot(0, accept_reset)
        self.assertTrue(w.reset_data_dialog())
        self.app.processEvents()
        self.assertTrue(w.data_reset_ready)
        self.assertTrue(w.closed)
        w.deleteLater()
        self.app.processEvents()
        self.assertFalse((data / 'library.sqlite3').exists())
        self.assertTrue((data / 'exports' / 'saved.png').is_file())
        backups = [p for p in data.iterdir() if p.name.startswith(RESET_BACKUP_PREFIX)]
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / 'library.sqlite3').is_file())


if __name__ == '__main__':
    unittest.main()
