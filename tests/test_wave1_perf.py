"""Wave 1-1 성능 개선 회귀 테스트 (기동·SQLite·ThumbnailPages·DiskBrowser·Workspace·add_paths)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication

from bmk_studio import app as app_mod
from bmk_studio import appearance, schema
from bmk_studio.core import Store, connect_db
from bmk_studio.disk_browser import DiskBrowser, prune_thumbnail_cache
from bmk_studio.library_disk import ThumbnailPages
from bmk_studio.viewer import Viewer


def _ensure_app():
    return QApplication.instance() or QApplication([])


class Wave1PerfTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_sqlite_pragmas_indexes_and_v1_migration(self):
        # 구 v1 스키마 DB(인덱스 없음)를 만든 뒤 Store로 열었을 때 5종 인덱스와 PRAGMA가 적용되는지 확인
        db_path = self.root / 'library.sqlite3'
        legacy = sqlite3.connect(db_path)
        legacy.executescript(schema.ORGANIZE_SCHEMA + schema.DISCOVERY_SCHEMA + schema.CORE_SCHEMA)
        legacy.execute('PRAGMA user_version = 1')
        with legacy:
            legacy.execute("INSERT INTO notes VALUES('n1','기존 노트','{\"prompt\":\"keep\"}','2026-01-01T00:00:00')")
            legacy.execute("INSERT INTO note_meta VALUES('n1','캐릭터',0)")
        legacy.close()

        store = Store(self.root)
        try:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], schema.SCHEMA_VERSION)
            self.assertEqual(store.db.execute('PRAGMA journal_mode').fetchone()[0].lower(), 'wal')
            self.assertEqual(store.db.execute('PRAGMA synchronous').fetchone()[0], 1)  # NORMAL
            self.assertEqual(store.db.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
            self.assertEqual(store.db.execute('PRAGMA temp_store').fetchone()[0], 2)  # MEMORY
            self.assertEqual(store.db.execute('PRAGMA cache_size').fetchone()[0], -16000)

            expected_indexes = {
                'idx_history_note_id',
                'idx_notes_title',
                'idx_note_meta_archived_category',
                'idx_large_thumbnails_used',
                'idx_collection_items_path',
            }
            existing_indexes = {
                row[0] for row in store.db.execute("SELECT name FROM sqlite_master WHERE type='index'")
            }
            self.assertTrue(expected_indexes.issubset(existing_indexes))
            self.assertEqual(store.note('n1')[1], '기존 노트')

            # 실제 쿼리 플랜이 보조 인덱스를 사용하는지 검증
            plans = {
                'idx_history_note_id': store.db.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM history WHERE note_id=? ORDER BY id DESC", ('n1',)
                ).fetchall(),
                'idx_notes_title': store.db.execute(
                    "EXPLAIN QUERY PLAN SELECT body FROM notes WHERE title=?", ('기존 노트',)
                ).fetchall(),
                'idx_note_meta_archived_category': store.db.execute(
                    "EXPLAIN QUERY PLAN SELECT DISTINCT category FROM note_meta WHERE archived=0 AND category<>''"
                ).fetchall(),
                'idx_large_thumbnails_used': store.db.execute(
                    "EXPLAIN QUERY PLAN SELECT path FROM large_thumbnails ORDER BY used"
                ).fetchall(),
                'idx_collection_items_path': store.db.execute(
                    "EXPLAIN QUERY PLAN SELECT name FROM collection_items WHERE path=?", ('/a.png',)
                ).fetchall(),
            }
            for idx_name, rows in plans.items():
                detail = ' '.join(row[3] for row in rows)
                self.assertIn(idx_name, detail, f'{idx_name} 미사용: {detail}')
        finally:
            store.db.close()

        # 비-WAL(delete) DB에 wal=False로 접속하면 synchronous=FULL(2)을 유지해야 함
        delete_db = self.root / 'nonwal.sqlite3'
        raw = sqlite3.connect(delete_db)
        raw.execute('PRAGMA journal_mode = DELETE')
        raw.execute('CREATE TABLE t(x INT)')
        raw.commit()
        raw.close()
        conn = connect_db(delete_db, wal=False)
        try:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0].lower(), 'delete')
            self.assertEqual(conn.execute('PRAGMA synchronous').fetchone()[0], 2)
        finally:
            conn.close()

    def test_note_headers_and_categories_match_note_entries(self):
        store = Store(self.root)
        try:
            n1 = store.save_note('알파', {'prompt': 'blue sky'}, category='배경/하늘')
            n2 = store.save_note('베타', {'prompt': 'red dress'}, category='캐릭터')
            n3 = store.save_note('감마', {'prompt': 'blue ocean'}, category='')
            n4 = store.save_note('보관됨', {'prompt': 'blue archived'}, category='보관분류')
            store.archive_note(n4, True)

            for query in ('', 'blue', '캐릭터', '알파'):
                for archived in (False, True):
                    entries = [(r[0], r[1], r[3], r[4]) for r in store.note_entries(query, archived)]
                    headers = store.note_headers(query, archived)
                    self.assertEqual(headers, entries)
            self.assertEqual(store.note_categories(), ['배경/하늘', '캐릭터'])
            self.assertEqual({n1, n2, n3}, {r[0] for r in store.note_headers()})
        finally:
            store.db.close()

    def test_thumbnail_pages_cache_hit_avoids_db_reconnect(self):
        store = Store(self.root)
        try:
            buf = io.BytesIO()
            Image.new('RGB', (16, 16), 'red').save(buf, format='PNG')
            blob = buf.getvalue()
            with store.db:
                store.db.executemany(
                    'INSERT INTO image_index VALUES(?,?,?,?)',
                    [(f'/img/{i:03d}.png', 's', f'img{i}', blob) for i in range(150)],
                )
        finally:
            store.db.close()

        pages = ThumbnailPages(self.root / 'library.sqlite3', page_size=64, max_pages=2)
        with patch('bmk_studio.library_disk.connect_db', wraps=connect_db) as spy:
            # 페이지 0 첫 조회 시 DB 연결 1회
            first = pages.get('/img/000.png')
            self.assertEqual(first, blob)
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(pages.reads, 1)

            # 같은 페이지의 다른 항목 60건은 DB 재연결 0회로 메모리 히트
            for i in range(1, 61):
                self.assertEqual(pages.get(f'/img/{i:03d}.png'), blob)
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(pages.reads, 1)

            # max_pages=2 초과 퇴출 후 페이지 0 재조회 시 DB에서 안전하게 다시 로드
            self.assertEqual(pages.get('/img/070.png'), blob)
            self.assertEqual(pages.get('/img/140.png'), blob)
            self.assertEqual(spy.call_count, 3)
            self.assertEqual(pages.get('/img/000.png'), blob)
            self.assertEqual(spy.call_count, 4)

            # clear 후 재조회
            pages.clear()
            self.assertEqual(pages.get('/img/000.png'), blob)
            self.assertEqual(spy.call_count, 5)

    def test_disk_browser_cache_prune_lifo_and_proxy_cache(self):
        cache = self.root / 'cache'
        cache.mkdir()
        files = []
        base_mtime = time.time() - 100
        for i in range(5):
            p = cache / f'item{i}.png'
            p.write_bytes(b'x' * 100)
            os.utime(p, (base_mtime + i * 10, base_mtime + i * 10))
            files.append(p)
        keep_non_png = cache / 'readme.txt'
        keep_non_png.write_bytes(b'y' * 500)

        removed, remaining = prune_thumbnail_cache(cache, budget=350, target=250)
        self.assertEqual(removed, 3)
        self.assertEqual(remaining, 200)
        self.assertFalse(files[0].exists())
        self.assertFalse(files[1].exists())
        self.assertFalse(files[2].exists())
        self.assertTrue(files[3].exists())
        self.assertTrue(files[4].exists())
        self.assertTrue(keep_non_png.exists())

        app = _ensure_app()
        store = Store(self.root / 'studio')
        try:
            owner = type('Owner', (), {
                'store': store,
                'closing_requested': False,
                'viewer': Viewer(),
                'prompt_header': lambda self, title, editor: editor,
            })()
            # DiskBrowser 위젯의 모델/프록시/LIFO 큐 직접 검증
            from PySide6.QtWidgets import QLabel
            owner.prompt_header = lambda title, editor: QLabel(title)
            browser = DiskBrowser(owner, Viewer)
            try:
                rows = [
                    ('/d/b_dir', 'b_dir', True, 0, 10),
                    ('/d/a_dir', 'a_dir', True, 0, 20),
                    ('/d/alpha.png', 'alpha.png', False, 300, 100),
                    ('/d/Beta.png', 'Beta.png', False, 100, 300),
                    ('/d/gamma.png', 'gamma.png', False, 200, 200),
                ]
                browser.model.replace(rows)
                browser.filter_changed()
                names = [browser.proxy.index(i, 0).data() for i in range(browser.proxy.rowCount())]
                self.assertEqual(names, ['a_dir', 'b_dir', 'alpha.png', 'Beta.png', 'gamma.png'])

                # 정렬 변경(크기 내림차순: index 5) 시 폴더 우선 + 크기 내림차순
                browser.sort.setCurrentIndex(5)
                names = [browser.proxy.index(i, 0).data() for i in range(browser.proxy.rowCount())]
                self.assertEqual(names, ['a_dir', 'b_dir', 'alpha.png', 'gamma.png', 'Beta.png'])

                # 검색어 필터 변경 후에도 정렬 순서 유지
                browser.search.setText('a')
                names = [browser.proxy.index(i, 0).data() for i in range(browser.proxy.rowCount())]
                self.assertEqual(names, ['a_dir', 'alpha.png', 'gamma.png', 'Beta.png'])
                browser.search.clear()

                # LIFO 큐 및 128 상한 검증
                browser.active = True
                browser.timer.stop()
                for i in range(140):
                    browser.icon((f'/img/{i}.png', f'{i}.png', False, 10, i))
                self.assertEqual(len(browser.pending), 128)
                self.assertNotIn('/img/0.png', browser.pending)
                self.assertIn('/img/139.png', browser.pending)
                # 가장 최근 요청 항목이 LIFO로 먼저 꺼내져야 함
                self.assertEqual(browser.pending.popitem(last=True)[0], '/img/139.png')
                # 기존 항목 재요청 시 최우선(끝)으로 이동
                browser.icon(('/img/20.png', '20.png', False, 10, 20))
                self.assertEqual(browser.pending.popitem(last=True)[0], '/img/20.png')
                browser.timer.stop()
            finally:
                browser.deleteLater()
                owner.viewer.deleteLater()
                app.processEvents()
        finally:
            store.db.close()

    def test_startup_lazy_imports_and_font_theme_dedup(self):
        # 별도 서브프로세스에서 bmk_studio.app import 시 무거운 모듈이 로드되지 않음을 확인
        code = (
            "import sys, bmk_studio.app as m; "
            "heavy = [k for k in ('numpy','PIL','urllib.request','http.client','bmk_studio.dialogs',"
            "'bmk_studio.model_dialog','bmk_studio.stitch_dialog','bmk_studio.color','bmk_studio.batch') if k in sys.modules]; "
            "assert not heavy, heavy; "
            "assert callable(m.export_stem) and m.StitchDialog is not None; "
            "print('OK')"
        )
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertEqual(res.stdout.strip(), 'OK')

        app = _ensure_app()
        # windows 플랫폼(모의)에서는 addApplicationFont 생략, offscreen에서는 실행
        with patch.object(app, 'platformName', return_value='windows'), \
             patch('bmk_studio.app.QFontDatabase.addApplicationFont') as add_font:
            app_mod.configure_app(app)
            add_font.assert_not_called()

        with patch.object(app, 'platformName', return_value='offscreen'), \
             patch('bmk_studio.app.Path.is_file', return_value=True), \
             patch('bmk_studio.app.QFontDatabase.addApplicationFont') as add_font:
            app_mod.configure_app(app)
            self.assertEqual(add_font.call_count, 3)

        # PyInstaller 정적 분석기가 _LAZY_LOADERS 모든 지연 모듈을 수집할 수 있는지 AST로 검증
        import ast
        import inspect
        app_tree = ast.parse(Path(inspect.getsourcefile(app_mod)).read_text(encoding='utf-8'))
        loader_imports = {}
        for node in app_tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith('_load_'):
                mods = [
                    sub.module
                    for sub in ast.walk(node)
                    if isinstance(sub, ast.ImportFrom) and sub.level == 1 and sub.module
                ]
                loader_imports[node.name] = mods
        for name, loader in app_mod._LAZY_LOADERS.items():
            self.assertTrue(loader_imports.get(loader.__name__), f'정적 import 누락: {name}')
            self.assertIsNotNone(getattr(app_mod, name))

        # 동일 테마 재적용 스킵 및 테마 변경 시 재적용 확인
        appearance.apply_theme(app, 'light')
        with patch.object(app, 'setStyleSheet', wraps=app.setStyleSheet) as set_qss:
            self.assertFalse(appearance.apply_theme(app, 'light'))
            set_qss.assert_not_called()
            self.assertTrue(appearance.apply_theme(app, 'dark'))
            set_qss.assert_called_once()
            self.assertFalse(appearance.apply_theme(app, 'dark'))
            set_qss.assert_called_once()
        appearance.apply_theme(app, 'light')

    def test_workspace_idle_timer_and_batch_add_paths(self):
        app = _ensure_app()
        app_mod.configure_app(app)
        images_dir = self.root / 'imgs'
        images_dir.mkdir()
        paths = []
        for i in range(25):
            p = images_dir / f'pic_{i:02d}.png'
            Image.new('RGB', (16, 16), (i * 8, 80, 120)).save(p)
            paths.append(p)

        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(self.root / 's.ini'), QSettings.Format.IniFormat)):
            w = app_mod.Studio(self.root / 'profile')
            try:
                app.processEvents()
                # 유휴 상태에서는 workspace_timer가 상시 동작하지 않아야 함
                self.assertFalse(w.workspace_timer.isActive())

                # 미리 숨긴 경로 5개에 대해 reveal_paths 실패 시 removed_paths에서 조기 제거되지 않아야 함
                hidden = [str(p.resolve()) for p in paths[:5]]
                w.store.hide_paths(hidden)
                w.removed_paths = w.store.hidden_paths()
                with patch.object(w.store, 'reveal_paths', side_effect=sqlite3.OperationalError('locked')):
                    with self.assertRaises(sqlite3.OperationalError):
                        w.add_paths(paths[:5], open_first=False)
                self.assertTrue(set(hidden).issubset(w.removed_paths))

                # 순환 링크 등으로 Path.resolve()가 RuntimeError를 내도 나머지 정상 파일은 일괄 삽입
                real_resolve = Path.resolve
                bad_path = images_dir / 'loop.png'
                def flaky_resolve(self_p, *a, **kw):
                    if self_p.name == 'loop.png':
                        raise RuntimeError('Symlink loop')
                    return real_resolve(self_p, *a, **kw)

                inserts = []
                w.library.records.rowsInserted.connect(lambda parent, first, last: inserts.append((first, last)))
                with patch.object(Path, 'resolve', flaky_resolve), \
                     patch.object(w.store, 'reveal_paths', wraps=w.store.reveal_paths) as reveal_spy:
                    w.add_paths([bad_path] + paths, open_first=False)
                    self.assertEqual(reveal_spy.call_count, 1)
                    self.assertEqual(len(reveal_spy.call_args.args[0]), 5)
                self.assertEqual(inserts, [(0, 24)])
                self.assertEqual(w.library.count(), 25)
                self.assertFalse(set(hidden) & w.removed_paths)

                # 색인 완료 대기 후 유휴 상태 복귀 확인
                deadline = time.monotonic() + 20
                while (w.jobs or w.pending_index) and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                self.assertFalse(w.jobs)
                w.workspace_timer.stop()
                w.update_workspace_status()
                self.assertFalse(w.workspace_timer.isActive())

                # TrackedJobs: 유휴 상태에서 외부 작업(ThumbnailJob/ModelJob 등) 등록 시 상태바 타이머 자동 기동
                dummy_job = object()
                w.jobs.append(dummy_job)
                self.assertTrue(w.workspace_timer.isActive())
                w.jobs.remove(dummy_job)
                w.workspace_timer.stop()
                w.update_workspace_status()
                self.assertFalse(w.workspace_timer.isActive())

                # update_workspace_status는 favorites DB를 직접 쿼리하지 않고 favorite_ratings 캐시를 사용
                w.load(paths[0])
                w.library.favorite_ratings[str(paths[0].resolve())] = 5
                w.update_workspace_status()
                self.assertIn('즐겨찾기 ★5', w.save_status.text())

                # DiskBrowser 썸네일 워커가 공개 thumbnail()을 호출하며 바이트 누적으로 불필요한 재스캔을 피하고 상한 초과 시 정리함
                from bmk_studio import disk_browser as db_mod
                d = w.disk_browser
                d.active = True
                d.folder = str(images_dir)
                d.model.replace([(str(p.resolve()), p.name, False, p.stat().st_size, p.stat().st_mtime_ns) for p in paths[:3]], 0)
                with patch.object(db_mod, 'thumbnail', wraps=db_mod.thumbnail) as thumb_spy, \
                     patch.object(db_mod, 'prune_thumbnail_cache', wraps=db_mod.prune_thumbnail_cache) as prune_spy:
                    d.pending[str(paths[0].resolve())] = None
                    d.start_thumbnails()
                    deadline = time.monotonic() + 10
                    while d.thumb_job is not None and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(0.01)
                    self.assertEqual(thumb_spy.call_count, 1)
                    self.assertEqual(prune_spy.call_count, 1)  # 최초 미스캔 상태에서 1회 실측
                    self.assertIsNotNone(d._cache_bytes)
                    # 상한 여유가 충분하면 다음 쓰기 배치에서는 디렉터리 재스캔(prune) 0회
                    d.pending[str(paths[1].resolve())] = None
                    d.start_thumbnails()
                    deadline = time.monotonic() + 10
                    while d.thumb_job is not None and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(0.01)
                    self.assertEqual(thumb_spy.call_count, 2)
                    self.assertEqual(prune_spy.call_count, 1)
                    # 상한을 초과하는 쓰기가 발생하면 즉시 정리 호출
                    with patch.object(db_mod, 'CACHE_BUDGET', 10), patch.object(db_mod, 'CACHE_TARGET', 0):
                        d.pending[str(paths[2].resolve())] = None
                        d.start_thumbnails()
                        deadline = time.monotonic() + 10
                        while d.thumb_job is not None and time.monotonic() < deadline:
                            app.processEvents()
                            time.sleep(0.01)
                    self.assertEqual(prune_spy.call_count, 2)
                    self.assertEqual(d._cache_bytes, 0)
                d.set_active(False)
            finally:
                w.close()
                deadline = time.monotonic() + 10
                while w.jobs and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)
                w.close()
                w.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()


if __name__ == '__main__':
    unittest.main()
