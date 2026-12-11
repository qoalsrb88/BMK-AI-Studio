"""Wave 3-1 회귀 테스트: FTS5·파생 검색 컬럼·timeline/completions 무파싱·inspect_image 단일 open·stealth 선검사."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import gzip
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo
from PySide6.QtWidgets import QApplication

from bmk_studio import discovery, organize, schema
from bmk_studio.core import (
    FTS_MAX_EXTRA_CHARS,
    Store,
    file_stamp,
    fingerprint,
    fts_match_query,
    inspect_image,
)
from bmk_studio.data_location import copy_data
from bmk_studio.library_disk import SearchJob
from bmk_studio.relink import relink_source
from bmk_studio.vendor.bmk_prompt_from_image import _read_stealth_pnginfo


def _ensure_app():
    return QApplication.instance() or QApplication([])


def _run_search(db_path, references, query='', filters=None):
    app = _ensure_app()
    results = []
    errors = []
    job = SearchJob(db_path, references, query, 1, filters=filters)
    job.result.connect(lambda payload: results.append(payload[1]))
    job.failed.connect(errors.append)
    job.start()
    assert job.wait(15000), 'SearchJob timeout'
    app.processEvents()
    assert not errors, errors
    assert len(results) == 1
    return results[0]


def _encode_stealth_rgba(size, magic, payload_text):
    """알파 채널 LSB 열 우선(column-major) 방식으로 stealth pnginfo RGBA 이미지를 생성합니다."""
    w, h = size
    compressed = magic.endswith('comp')
    raw_bytes = payload_text.encode('utf-8')
    if compressed:
        raw_bytes = gzip.compress(raw_bytes)
    magic_bytes = magic.encode('ascii')
    length_bytes = (len(raw_bytes) * 8).to_bytes(4, 'big')
    stream = magic_bytes + length_bytes + raw_bytes
    bits = np.unpackbits(np.frombuffer(stream, dtype=np.uint8))
    assert bits.size <= w * h
    arr = np.full((h, w, 4), 200, dtype=np.uint8)
    alpha_col = np.full(w * h, 254, dtype=np.uint8)
    alpha_col[:bits.size] = (alpha_col[:bits.size] & 0xFE) | bits
    arr[:, :, 3] = alpha_col.reshape((w, h)).T
    return Image.fromarray(arr, 'RGBA')


class Wave3SearchIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def _index_sample(self, store, name, record, stamp=None):
        p = self.root / name
        if not p.exists():
            Image.new('RGB', (64, 48), 'blue').save(p)
        st = stamp if stamp is not None else file_stamp(p)
        searchable = (p.name + '\n' + json.dumps(record, ensure_ascii=False)).casefold()
        store.index_image(p, st, searchable, b'')
        return str(p), st

    def test_v3_to_v4_migration_and_backfill_lossless(self):
        """구 v3 DB(image_index_meta/image_fts 없음)가 무손실 업그레이드 및 백필되는지 검증."""
        db_path = self.root / 'library.sqlite3'
        legacy = sqlite3.connect(db_path)
        legacy.executescript(
            schema.ORGANIZE_SCHEMA + schema.DISCOVERY_SCHEMA + schema.CORE_SCHEMA + schema.INDEX_SCHEMA
        )
        legacy.execute('PRAGMA user_version = 3')
        p1 = str(self.root / 'forest_scene.png')
        p2 = str(self.root / 'ocean_view.png')
        rec1 = {
            'positive': '1girl, red_hair, 파란하늘색 드레스',
            'negative': 'lowres, blurry',
            'source': 'A1111 parameters',
            'settings_origin': 'parameters',
            'settings': {'Model': 'animagineXL_v31.safetensors'},
            'size': [832, 1216],
            'raw': {'Creation Time': '2026-08-15T10:00:00Z'},
        }
        rec2 = {
            'positive': 'calm ocean sunset',
            'negative': 'ugly',
            'source': 'ComfyUI',
            'settings_origin': 'prompt',
            'settings': {'ckpt_name': 'flux_dev.safetensors'},
            'size': [1024, 1024],
            'raw': {},
        }
        now_ns = int(time.time() * 1e9)
        with legacy:
            legacy.execute("INSERT INTO notes VALUES('n1','기존노트','{\"prompt\":\"keep\"}','2026-01-01T00:00:00')")
            legacy.execute('INSERT INTO image_index VALUES(?,?,?,?)', (p1, f'{now_ns}:100', ('forest_scene.png\n' + json.dumps(rec1, ensure_ascii=False)).casefold(), b'png1'))
            legacy.execute('INSERT INTO image_index VALUES(?,?,?,?)', (p2, f'{now_ns}:200', ('ocean_view.png\n' + json.dumps(rec2, ensure_ascii=False)).casefold(), b'png2'))
            legacy.execute('INSERT INTO assets VALUES(?,?,?,?,?)', (p1, '{}', '작업프롬프트 하늘', '네거티브', '메모내용'))
            legacy.execute('INSERT INTO tag_search VALUES(?,?,?)', (p1, f'{now_ns}:100', '1girl\nred_hair\nred hair'))
        legacy.close()

        store = Store(self.root)
        try:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 4)
            self.assertEqual(store.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')
            self.assertEqual(store.note('n1')[1], '기존노트')
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 2)
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_fts').fetchone()[0], 2)
            self.assertEqual(store.backfill_image_index_meta(), 0)

            refs = [(p1, 'forest_scene.png'), (p2, 'ocean_view.png')]
            # FTS5 한글/언더스코어/작업/태그/모델/해상도/비율/생성일 검색 검증
            self.assertEqual(_run_search(db_path, refs, '하늘색', {'scope': 'positive'}), {p1})
            self.assertEqual(_run_search(db_path, refs, 'hair', {'scope': 'positive'}), {p1})
            self.assertEqual(_run_search(db_path, refs, '작업프롬프트', {'scope': 'work'}), {p1})
            self.assertEqual(_run_search(db_path, refs, 'red_hair', {'scope': 'tags'}), {p1})
            self.assertEqual(_run_search(db_path, refs, '', {'models': 'animaginexl'}), {p1})
            self.assertEqual(_run_search(db_path, refs, '', {'aspect': 'portrait'}), {p1})
            self.assertEqual(_run_search(db_path, refs, '', {'aspect': 'square'}), {p2})
            self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'generated', 'date_from': '2026-08-01', 'date_to': '2026-08-31'}), {p1})
            self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'generated', 'date_unknown': True}), {p2})
        finally:
            store.db.close()

    def test_search_fts_edge_cases_special_chars_large_json_and_raw_sql_triggers(self):
        """1~2글자, 특수문자, 초대형(16KB+) JSON, raw SQL 우회 변경 트리거, 미동기화 폴백을 검증."""
        store = Store(self.root)
        db_path = store.root / 'library.sqlite3'
        try:
            p1, st1 = self._index_sample(store, 'special.png', {
                'positive': 'foo:bar (1.2) "quoted" [tag] a-b*c ßeta',
                'negative': 'bad_hand',
                'source': 'NovelAI',
                'size': [100, 200],
                'raw': {'seed_note': 'unique_seed_999'},
            })
            # 16KB 초과 대형 ComfyUI JSON (has_full_fts = 0)
            huge_pad = 'x' * (FTS_MAX_EXTRA_CHARS + 2000)
            p2, st2 = self._index_sample(store, 'huge_comfy.png', {
                'positive': 'starry night sky',
                'negative': 'watermark',
                'source': 'ComfyUI',
                'size': [1024, 768],
                'raw': {'workflow': huge_pad + ' deep_hidden_node_token_777'},
            })
            # raw SQL로 직접 넣은 미동기화 행 (smoke_paged_library 패턴)
            p3 = str(self.root / 'raw_unsynced.png')
            with store.db:
                store.db.execute(
                    'INSERT INTO image_index VALUES(?,?,?,?)',
                    (p3, '1700000000000000000:50', 'raw_unsynced.png\n' + json.dumps({'positive': 'raw_only_prompt', 'size': [50, 50]}), b''),
                )

            # has_full_fts 플래그 확인
            self.assertEqual(store.db.execute('SELECT has_full_fts FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 1)
            self.assertEqual(store.db.execute('SELECT has_full_fts FROM image_index_meta WHERE path=?', (p2,)).fetchone()[0], 0)

            refs = [(p1, 'special.png'), (p2, 'huge_comfy.png'), (p3, 'raw_unsynced.png')]

            # 특수문자·casefold(ß->ss)·1~2글자·초대형 JSON 깊은 토큰·미동기화 행 검색
            for tok in ('foo:bar', '(1.2)', '"quoted"', '[tag]', 'a-b*c', 'sset', 'fo'):
                self.assertEqual(_run_search(db_path, refs, tok, {'scope': 'positive'}), {p1}, tok)
            self.assertEqual(_run_search(db_path, refs, 'unique_seed_999', {'scope': 'all'}), {p1})
            self.assertEqual(_run_search(db_path, refs, 'deep_hidden_node_token_777', {'scope': 'all'}), {p2})
            self.assertEqual(_run_search(db_path, refs, 'starry', {'scope': 'positive'}), {p2})
            self.assertEqual(_run_search(db_path, refs, 'raw_only_prompt', {'scope': 'positive'}), {p3})
            self.assertEqual(_run_search(db_path, refs, 'raw_only_prompt', {'scope': 'all'}), {p3})

            # 커스텀 title(파일명과 다른 r.title)도 누락 없이 검색
            custom_refs = [(p1, 'totally_custom_alias.png'), (p2, 'huge_comfy.png')]
            self.assertEqual(_run_search(db_path, custom_refs, 'custom_alias', {'scope': 'all'}), {p1})
            self.assertEqual(_run_search(db_path, custom_refs, 'custom_alias', {'scope': 'filename'}), {p1})

            # Store 메서드로 assets/tag_search 수정 시 fts_dirty=0 유지 + 즉시 검색
            store.save_asset(p1, {}, 'draft_via_store', '', 'memo_secret')
            self.assertEqual(store.db.execute('SELECT fts_dirty FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 0)
            self.assertEqual(_run_search(db_path, refs, 'draft_via_store', {'scope': 'work'}), {p1})
            self.assertEqual(_run_search(db_path, refs, 'memo_secret', {'scope': 'work'}), {p1})

            store.record_tag_run(p1, 'sig', st1, 'ck1', {'scores': [{'tag': 'silver_hair', 'category': 0, 'score': 0.9}]})
            self.assertEqual(store.db.execute('SELECT fts_dirty FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 0)
            self.assertEqual(_run_search(db_path, refs, 'silver_hair', {'scope': 'tags'}), {p1})

            # raw SQL 우회 UPDATE on assets -> 트리거가 fts_dirty=1 표시 -> 검색/자동완성 정상 반영
            with store.db:
                store.db.execute("UPDATE assets SET draft='bypass_trigger_word' WHERE path=?", (p1,))
            self.assertEqual(store.db.execute('SELECT fts_dirty FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 1)
            self.assertEqual(_run_search(db_path, refs, 'bypass_trigger_word', {'scope': 'work'}), {p1})
            self.assertIn('bypass_trigger_word', discovery.completions(db_path, 'byp', 'work'))
            # memo는 completions(scope='work')에서 제외 유지
            self.assertNotIn('memo_secret', discovery.completions(db_path, 'memo', 'work'))

            # raw SQL DELETE on image_index -> 연쇄 삭제(meta + fts)
            with store.db:
                store.db.execute('DELETE FROM image_index WHERE path=?', (p2,))
            self.assertIsNone(store.db.execute('SELECT 1 FROM image_index_meta WHERE path=?', (p2,)).fetchone())
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_fts').fetchone()[0], 1)
        finally:
            store.db.close()

    def test_zero_json_parsing_on_synced_search_timeline_and_completions(self):
        """동기화된 DB에서 SearchJob·timeline·completions가 searchable JSON 파싱을 0회 수행하는지 검증."""
        store = Store(self.root)
        db_path = store.root / 'library.sqlite3'
        try:
            p1, st1 = self._index_sample(store, 'alpha.png', {
                'positive': 'emerald forest sunlight',
                'negative': 'grainy',
                'source': 'A1111',
                'settings': {'Model': 'dreamshaper.safetensors'},
                'size': [800, 1200],
                'raw': {'Creation Time': '2026-07-10T09:00:00Z'},
            })
            p2, st2 = self._index_sample(store, 'beta.png', {
                'positive': 'emerald meadow breeze',
                'negative': 'noisy',
                'source': 'NovelAI',
                'size': [1200, 800],
                'raw': {},
            })
            store.save_asset(p1, {}, 'work_emerald', '', 'work_memo_only')
            store.record_tag_run(p1, 'sig', st1, 'k1', {'scores': [{'tag': 'emerald_eyes', 'category': 0, 'score': 0.9}]})

            refs = [(p1, 'alpha.png'), (p2, 'beta.png')]

            # metadata_record가 호출되면 실패하도록 패치해 JSON 파싱 0회 검증
            with patch('bmk_studio.organize.metadata_record', side_effect=AssertionError('JSON 파싱 발생!')), \
                 patch('bmk_studio.discovery.metadata_record', side_effect=AssertionError('JSON 파싱 발생!')):
                # timeline(generated & modified)
                months, missing = discovery.timeline(db_path, 'generated')
                self.assertEqual((months, missing), ([('2026-07', 1)], 1))
                m_months, m_missing = discovery.timeline(db_path, 'modified')
                self.assertEqual(m_missing, 0)
                self.assertEqual(sum(c for _, c in m_months), 2)

                # completions (3글자+ FTS 경로 & 2글자 파생컬럼 경로 모두)
                self.assertEqual(discovery.completions(db_path, 'eme', 'positive'), ['emerald'])
                self.assertEqual(discovery.completions(db_path, 'em', 'positive'), ['emerald'])
                self.assertEqual(discovery.completions(db_path, 'gra', 'negative'), ['grainy'])
                self.assertEqual(discovery.completions(db_path, 'alp', 'filename'), ['alpha'])
                self.assertEqual(discovery.completions(db_path, 'work_e', 'work'), ['work_emerald'])
                self.assertEqual(discovery.completions(db_path, 'eme', 'tags'), ['emerald', 'emerald_eyes'])
                self.assertIn('emerald', discovery.completions(db_path, 'eme', 'all'))

                # SearchJob (positive/negative/work/tags/filename + 모든 파생 필터)
                self.assertEqual(_run_search(db_path, refs, 'emerald', {'scope': 'positive'}), {p1, p2})
                self.assertEqual(_run_search(db_path, refs, 'sunlight', {'scope': 'positive', 'aspect': 'portrait', 'pixels': 900000}), {p1})
                self.assertEqual(_run_search(db_path, refs, '', {'source': 'novelai', 'aspect': 'landscape'}), {p2})
                self.assertEqual(_run_search(db_path, refs, '', {'models': 'dreamshaper'}), {p1})
                self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'generated', 'date_from': '2026-07-01', 'date_to': '2026-07-31'}), {p1})
                self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'generated', 'date_unknown': True}), {p2})
                self.assertEqual(_run_search(db_path, refs, 'emerald_eyes', {'scope': 'tags', 'tagged': 'yes'}), {p1})
        finally:
            store.db.close()

    def test_relink_and_copy_data_preserve_fts_and_meta(self):
        """relink_source 및 copy_data 이후에도 image_index_meta와 image_fts 검색이 정상 동작하는지 검증."""
        data = self.root / 'data'
        store = Store(data)
        try:
            clip_dir = store.root / 'clipboard'
            clip_dir.mkdir(parents=True, exist_ok=True)
            old = clip_dir / 'old_name.png'
            new = clip_dir / 'renamed_copy.png'
            Image.new('RGB', (40, 30), 'green').save(old)
            new.write_bytes(old.read_bytes())
            digest = fingerprint(old)
            store.remember_source(old, digest)
            st = file_stamp(old)
            rec = {'positive': 'golden retriever puppy', 'negative': '', 'size': [40, 30], 'raw': {}}
            store.index_image(old, st, ('old_name.png\n' + json.dumps(rec)).casefold(), b'')
            store.save_asset(old, {}, 'relink_draft', '', '')
        finally:
            store.db.close()

        relink_source(data, old, new)
        relinked_store = Store(data)
        try:
            self.assertEqual(
                _run_search(data / 'library.sqlite3', [(str(new), new.name)], 'golden', {'scope': 'positive'}),
                {str(new)},
            )
            self.assertEqual(
                _run_search(data / 'library.sqlite3', [(str(new), new.name)], 'renamed_copy', {'scope': 'all'}),
                {str(new)},
            )
            self.assertEqual(
                _run_search(data / 'library.sqlite3', [(str(new), new.name)], 'relink_draft', {'scope': 'work'}),
                {str(new)},
            )
        finally:
            relinked_store.db.close()

        copied_root = self.root / 'copied_data'
        copy_data(data, copied_root)
        copied_store = Store(copied_root)
        try:
            expected_path = str(copied_root / 'clipboard' / 'renamed_copy.png')
            self.assertEqual(copied_store.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')
            self.assertEqual(
                _run_search(copied_root / 'library.sqlite3', [(expected_path, 'renamed_copy.png')], 'golden', {'scope': 'positive'}),
                {expected_path},
            )
            self.assertEqual(
                _run_search(copied_root / 'library.sqlite3', [(expected_path, 'renamed_copy.png')], 'relink_draft', {'scope': 'work'}),
                {expected_path},
            )
        finally:
            copied_store.db.close()

    def test_inspect_image_single_open_and_no_decode_exif_orientation(self):
        """inspect_image가 Image.open 1회만 호출하고 EXIF Orientation 1~8 크기를 디코딩 없이 계산하는지 검증."""
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                p = self.root / f'orient_{orientation}.jpg'
                exif = Image.Exif()
                exif[274] = orientation
                exif[37510] = b'ASCII\0\0\0mountain view\nNegative prompt: fog\nSteps: 15, Seed: 7'
                Image.new('RGB', (80, 50), 'navy').save(p, exif=exif)
                with Image.open(p) as check_im:
                    expected_size = ImageOps.exif_transpose(check_im).size

                with patch('PIL.Image.open', wraps=Image.open) as open_spy, \
                     patch('PIL.ImageOps.exif_transpose', side_effect=AssertionError('exif_transpose 호출 금지!')), \
                     patch.object(Image.Image, 'load', side_effect=AssertionError('픽셀 디코딩 금지!')):
                    info = inspect_image(p)
                    self.assertEqual(open_spy.call_count, 1)
                    self.assertEqual(info['size'], expected_size)
                    self.assertEqual(info['positive'], 'mountain view')
                    self.assertEqual(info['negative'], 'fog')

        # PNG 메타데이터에서도 Image.open 1회 + 픽셀 디코딩 0회
        png_path = self.root / 'meta_only.png'
        meta = PngInfo()
        meta.add_text('parameters', 'cat on chair\nNegative prompt: blur\nSteps: 20, Seed: 1')
        Image.new('RGBA', (120, 90), (10, 20, 30, 255)).save(png_path, pnginfo=meta)
        with patch('PIL.Image.open', wraps=Image.open) as open_spy, \
             patch.object(Image.Image, 'load', side_effect=AssertionError('메타 있는 PNG에서 픽셀 디코딩 금지!')):
            info = inspect_image(png_path)
            self.assertEqual(open_spy.call_count, 1)
            self.assertEqual(info['size'], (120, 90))
            self.assertEqual(info['positive'], 'cat on chair')

        # IDAT 뒤 trailing tEXt 청크가 있는 PNG도 누락 없이 정상 복구
        import struct, zlib
        base_png = self.root / 'base_no_meta.png'
        Image.new('RGB', (60, 40), 'green').save(base_png)
        raw_bytes = base_png.read_bytes()
        chunk_data = b'parameters\x00trailing_prompt_after_idat\nNegative prompt: none\nSteps: 10, Seed: 2'
        chunk = struct.pack('>I', len(chunk_data)) + b'tEXt' + chunk_data + struct.pack('>I', zlib.crc32(b'tEXt' + chunk_data) & 0xffffffff)
        trailing_path = self.root / 'trailing_meta.png'
        trailing_path.write_bytes(raw_bytes[:-12] + chunk + raw_bytes[-12:])
        trailing_info = inspect_image(trailing_path)
        self.assertEqual(trailing_info['positive'], 'trailing_prompt_after_idat')
        self.assertEqual(trailing_info['size'], (60, 40))

    def test_stealth_pnginfo_column_preflight_and_recovery(self):
        """비-stealth RGBA 이미지는 앞 1열만 선검사하고, 실제 stealth_pnginfo/pngcomp 이미지는 정상 복구하는지 검증."""
        # 1) 비-stealth 대형 RGBA PNG (메타 없음): 앞 1열(0, 0, 1, 256)만 crop하고 중단
        plain = self.root / 'plain_rgba.png'
        Image.new('RGBA', (256, 256), (10, 20, 30, 254)).save(plain)
        crop_boxes = []
        orig_crop = Image.Image.crop

        def track_crop(im_self, box=None):
            crop_boxes.append(box)
            return orig_crop(im_self, box)

        with patch.object(Image.Image, 'crop', track_crop):
            info = inspect_image(plain)
        self.assertEqual(info['positive'], '')
        self.assertEqual(crop_boxes, [(0, 0, 1, 256)])

        # 2) 너무 작은 RGBA 이미지(10x10 < 152비트): crop/load 없이 즉시 None
        tiny = Image.new('RGBA', (10, 10), (1, 2, 3, 255))
        with patch.object(Image.Image, 'crop', side_effect=AssertionError('초소형 이미지 crop 금지!')):
            self.assertIsNone(_read_stealth_pnginfo(tiny))

        # 3) 실제 stealth_pnginfo (비압축, h >= 120) 및 stealth_pngcomp (gzip 압축, h < 120 다중열 헤더) 복구
        payload = json.dumps({'Description': 'stealth recovered girl', 'Comment': json.dumps({'prompt': 'stealth recovered girl', 'uc': 'bad'})})
        for magic, size in [('stealth_pnginfo', (64, 200)), ('stealth_pngcomp', (64, 48))]:
            with self.subTest(magic=magic, size=size):
                sp = self.root / f'{magic}_{size[1]}.png'
                _encode_stealth_rgba(size, magic, payload).save(sp)
                info = inspect_image(sp)
                self.assertIn('stealth_pnginfo', info['raw'])
                self.assertEqual(info['positive'], 'stealth recovered girl')

    def test_fts_match_query_helper(self):
        self.assertEqual(fts_match_query(['a', 'ab']), '')
        self.assertEqual(fts_match_query(['forest', 'sky'], 'positive'), 'positive : "forest" AND positive : "sky"')
        self.assertEqual(fts_match_query(['a"b']), '"a""b"')
        self.assertEqual(fts_match_query(['bad\x00tok']), '')
        with self.assertRaises(ValueError):
            fts_match_query(['forest'], 'invalid_col')

    def test_same_stamp_insert_or_replace_invalidates_stale_meta(self):
        """recursive_triggers=OFF에서 같은 stamp로 INSERT OR REPLACE 교체 시 낡은 파생 행이 무효화되는지 검증."""
        store = Store(self.root)
        db_path = store.root / 'library.sqlite3'
        try:
            p1, st1 = self._index_sample(store, 'same_stamp.png', {'positive': 'forest breeze', 'size': [64, 64]})
            refs = [(p1, 'same_stamp.png')]
            self.assertEqual(_run_search(db_path, refs, 'forest', {'scope': 'positive'}), {p1})

            # 구버전 연결 시뮬레이션(recursive_triggers=OFF + 같은 stamp로 raw INSERT OR REPLACE)
            legacy_conn = sqlite3.connect(db_path)
            try:
                legacy_conn.execute('PRAGMA recursive_triggers = OFF')
                with legacy_conn:
                    legacy_conn.execute(
                        'INSERT OR REPLACE INTO image_index VALUES(?,?,?,?)',
                        (p1, st1, ('same_stamp.png\n' + json.dumps({'positive': 'ocean wave', 'size': [64, 64]})).casefold(), b''),
                    )
            finally:
                legacy_conn.close()

            # AFTER INSERT 트리거가 구 파생 행을 제거했으므로 낡은 forest는 사라지고 새 ocean이 검색됨
            self.assertIsNone(store.db.execute('SELECT 1 FROM image_index_meta WHERE path=?', (p1,)).fetchone())
            self.assertTrue(store.needs_image_index_meta_backfill())
            self.assertEqual(_run_search(db_path, refs, 'forest', {'scope': 'positive'}), set())
            self.assertEqual(_run_search(db_path, refs, 'ocean', {'scope': 'positive'}), {p1})
            self.assertNotIn('forest', discovery.completions(db_path, 'for', 'positive'))
            self.assertIn('ocean', discovery.completions(db_path, 'oce', 'positive'))
        finally:
            store.db.close()

    def test_batched_resumable_backfill_and_hidden_exclusion(self):
        """200건 초과 v1/v3 DB가 기동 블로킹 없이 일부만 동기 백필되고 중단·재개 가능한지, hidden이 제외되는지 검증."""
        db_path = self.root / 'library.sqlite3'
        legacy = sqlite3.connect(db_path)
        legacy.executescript(schema.ORGANIZE_SCHEMA + schema.DISCOVERY_SCHEMA + schema.CORE_SCHEMA)
        legacy.execute('PRAGMA user_version = 1')
        now_ns = int(time.time() * 1e9)
        rows = [
            (
                str(self.root / f'img_{i:03d}.png'),
                f'{now_ns}:100',
                (f'img_{i:03d}.png\n' + json.dumps({'positive': f'batchtoken_{i:03d} sharedword', 'size': [64, 64], 'raw': {'Creation Time': '2026-06-01'}})).casefold(),
                b'',
            )
            for i in range(260)
        ]
        with legacy:
            legacy.executemany('INSERT INTO image_index VALUES(?,?,?,?)', rows)
            legacy.execute('INSERT INTO library_hidden VALUES(?)', (rows[0][0],))
        legacy.close()

        store = Store(self.root)
        try:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 4)
            # 기동 시 동기 백필은 200건 상한으로 제한되어 나머지 60건이 대기
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 200)
            self.assertTrue(store.needs_image_index_meta_backfill())

            # 미백필 60건이 남은 상태에서도 검색 정확도 100% 유지
            refs = [(r[0], Path(r[0]).name) for r in rows]
            self.assertEqual(_run_search(db_path, refs, 'batchtoken_259', {'scope': 'positive'}), {rows[259][0]})

            # 중단(cancelled) 후 재개: 첫 배치 20건만 처리 후 중단, 이어서 나머지 40건 완료
            batches = {'calls': 0}
            def cancel_after_one():
                batches['calls'] += 1
                return batches['calls'] > 2

            first_part = store.backfill_image_index_meta(batch_size=20, cancelled=cancel_after_one)
            self.assertEqual(first_part, 20)
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 220)
            self.assertTrue(store.needs_image_index_meta_backfill())

            rest = store.backfill_image_index_meta(batch_size=25)
            self.assertEqual(rest, 40)
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 260)
            self.assertFalse(store.needs_image_index_meta_backfill())

            # 동기화 완료 상태에서 library_hidden 경로(rows[0])가 timeline/completions에서 제외됨
            months, missing = discovery.timeline(db_path, 'generated')
            self.assertEqual((months, missing), ([('2026-06', 259)], 0))
            self.assertNotIn('batchtoken_000', discovery.completions(db_path, 'batchtoken_000', 'positive'))
            self.assertIn('batchtoken_001', discovery.completions(db_path, 'batchtoken_001', 'positive'))
        finally:
            store.db.close()

    def test_out_of_int64_range_stamp_does_not_crash_migration_or_dates(self):
        """64비트 정수 범위를 벗어난 NTFS 1601년·2300년 stamp가 마이그레이션·날짜 조회를 깨뜨리지 않는지 검증."""
        db_path = self.root / 'library.sqlite3'
        legacy = sqlite3.connect(db_path)
        legacy.executescript(schema.ORGANIZE_SCHEMA + schema.DISCOVERY_SCHEMA + schema.CORE_SCHEMA + schema.INDEX_SCHEMA)
        legacy.execute('PRAGMA user_version = 3')
        p_old = str(self.root / 'ntfs_1601.png')
        p_future = str(self.root / 'future_2300.png')
        stamp_1601 = '-11644473600000000000:100'
        stamp_2300 = '10413792000000000000:100'
        with legacy:
            legacy.execute('INSERT INTO image_index VALUES(?,?,?,?)', (p_old, stamp_1601, 'ntfs_1601.png\n{"positive":"old"}', b''))
            legacy.execute('INSERT INTO image_index VALUES(?,?,?,?)', (p_future, stamp_2300, 'future_2300.png\n{"positive":"future"}', b''))
        legacy.close()

        store = Store(self.root)
        try:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 4)
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 2)
            # 둘 다 SQLite int64 범위 밖이므로 mtime_ns=NULL, 원본 stamp 보존
            self.assertEqual(store.db.execute('SELECT mtime_ns FROM image_index_meta WHERE path=?', (p_old,)).fetchone()[0], None)
            self.assertEqual(store.db.execute('SELECT mtime_ns FROM image_index_meta WHERE path=?', (p_future,)).fetchone()[0], None)

            refs = [(p_old, 'ntfs_1601.png'), (p_future, 'future_2300.png')]
            # 1601년(OS date_value='') -> date_unknown, 2300년 -> date_value 폴백 일치
            expected_future = discovery.date_value('', stamp_2300, 'modified')
            if expected_future:
                self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'modified', 'date_from': expected_future, 'date_to': expected_future}), {p_future})
                self.assertEqual(_run_search(db_path, refs, '', {'date_kind': 'modified', 'date_unknown': True}), {p_old})
                months, missing = discovery.timeline(db_path, 'modified')
                self.assertEqual(missing, 1)
                self.assertEqual(months, [(expected_future[:7], 1)])
            self.assertEqual(_run_search(db_path, refs, '', {'days': 7}), {p_future})
        finally:
            store.db.close()

    def test_apng_no_decode_without_trailing_and_reads_trailing(self):
        """후행 메타 없는 APNG는 프레임 디코딩 없이, 후행 tEXt 있는 APNG는 정상 추출되는지 검증."""
        import struct, zlib
        apng_path = self.root / 'anim_front.png'
        meta = PngInfo()
        meta.add_text('parameters', 'apng_front_prompt\nNegative prompt: none\nSteps: 10, Seed: 1')
        f1 = Image.new('RGBA', (32, 32), (255, 0, 0, 255))
        f2 = Image.new('RGBA', (32, 32), (0, 255, 0, 255))
        f1.save(apng_path, format='PNG', save_all=True, append_images=[f2], duration=100, pnginfo=meta)

        with patch('PIL.Image.open', wraps=Image.open) as open_spy, \
             patch.object(Image.Image, 'load', side_effect=AssertionError('후행 메타 없는 APNG 프레임 디코딩 금지!')):
            info = inspect_image(apng_path)
            self.assertEqual(open_spy.call_count, 1)
            self.assertEqual(info['positive'], 'apng_front_prompt')
            self.assertEqual(info['size'], (32, 32))

        # 후행 tEXt가 붙은 APNG
        raw_apng = self.root / 'anim_bare.png'
        f1.save(raw_apng, format='PNG', save_all=True, append_images=[f2], duration=100)
        raw_bytes = raw_apng.read_bytes()
        chunk_data = b'parameters\x00apng_trailing_prompt\nNegative prompt: none\nSteps: 5, Seed: 2'
        chunk = struct.pack('>I', len(chunk_data)) + b'tEXt' + chunk_data + struct.pack('>I', zlib.crc32(b'tEXt' + chunk_data) & 0xffffffff)
        trailing_apng = self.root / 'anim_trailing.png'
        trailing_apng.write_bytes(raw_bytes[:-12] + chunk + raw_bytes[-12:])
        t_info = inspect_image(trailing_apng)
        self.assertEqual(t_info['positive'], 'apng_trailing_prompt')

    def test_fts_disabled_to_enabled_transition_never_drops_rows(self):
        """FTS 미지원 환경에서 저장한 메타(fts_dirty=1)를 FTS 지원 환경에서 열어도 백필 전·후 모두 검색되는지 검증."""
        store = Store(self.root)
        db_path = store.root / 'library.sqlite3'
        try:
            # FTS 없는 환경 시뮬레이션: image_fts와 삭제 트리거 제거 후 색인 저장
            with store.db:
                store.db.execute('DROP TRIGGER IF EXISTS trg_image_index_meta_ad')
                store.db.execute('DROP TABLE IF EXISTS image_fts')
            p1, st1 = self._index_sample(store, 'nofts.png', {'positive': 'mountain forest snow', 'size': [128, 128]})
            # FTS 없이 저장된 행은 fts_dirty=1 유지, save_asset도 크래시 없이 성공
            self.assertEqual(store.db.execute('SELECT fts_dirty FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 1)
            store.save_asset(p1, {}, 'mountain draft', '', '')
        finally:
            store.db.close()

        # FTS 지원 환경에서 다시 열면 빈 image_fts가 생성되지만 fts_dirty=1 덕분에 백필 전에도 검색 누락 0건
        reopened = Store(self.root)
        try:
            refs = [(p1, 'nofts.png')]
            self.assertTrue(reopened.needs_image_index_meta_backfill())
            self.assertEqual(_run_search(db_path, refs, 'forest', {'scope': 'positive'}), {p1})
            self.assertIn('forest', discovery.completions(db_path, 'for', 'positive'))

            # 백필 후 fts_dirty=0, image_fts에 정상 색인됨
            self.assertEqual(reopened.backfill_image_index_meta(), 1)
            self.assertFalse(reopened.needs_image_index_meta_backfill())
            self.assertEqual(reopened.db.execute('SELECT fts_dirty FROM image_index_meta WHERE path=?', (p1,)).fetchone()[0], 0)
            self.assertEqual(_run_search(db_path, refs, 'forest', {'scope': 'positive'}), {p1})

            # 반대로 FTS 테이블·트리거가 이미 존재하는 DB를 FTS 미지원 런타임에서 열면 삭제 트리거를 자동 제거해야 함
            self.assertIsNotNone(reopened.db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='trg_image_index_meta_ad'").fetchone())
        finally:
            reopened.db.close()

        with patch('bmk_studio.core.has_image_fts', return_value=False):
            fallback_store = Store(self.root)
            try:
                self.assertIsNone(
                    fallback_store.db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='trg_image_index_meta_ad'").fetchone()
                )
            finally:
                fallback_store.db.close()

    def test_timeline_and_completions_snapshot_consistent_during_backfill(self):
        """백필이 1차·2차 쿼리 사이에 커밋돼도 timeline/completions가 단일 스냅샷으로 260건 전체를 집계하는지 검증."""
        db_path = self.root / 'library.sqlite3'
        legacy = sqlite3.connect(db_path)
        legacy.executescript(schema.ORGANIZE_SCHEMA + schema.DISCOVERY_SCHEMA + schema.CORE_SCHEMA + schema.INDEX_SCHEMA)
        legacy.execute('PRAGMA user_version = 3')
        now_ns = int(time.time() * 1e9)
        rows = [
            (
                str(self.root / f'snap_{i:03d}.png'),
                f'{now_ns}:100',
                (f'snap_{i:03d}.png\n' + json.dumps({'positive': f'snaptoken_{i:03d}', 'size': [64, 64], 'raw': {'Creation Time': '2026-05-10'}})).casefold(),
                b'',
            )
            for i in range(260)
        ]
        with legacy:
            legacy.executemany('INSERT INTO image_index VALUES(?,?,?,?)', rows)
        legacy.close()

        store = Store(self.root)
        try:
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM image_index_meta').fetchone()[0], 200)
            # timeline 첫 쿼리 후, 미동기화 폴백 쿼리 직전에 별도 연결이 나머지 60건을 백필 커밋하는 레이스 강제 주입
            triggered = {'done': False}
            real_connect = discovery.connect_db

            class RaceConn:
                def __init__(self, inner):
                    self._inner = inner
                def __getattr__(self, name):
                    return getattr(self._inner, name)
                def execute(self, sql, *args, **kwargs):
                    if 'WHERE m.path IS NULL' in sql and not triggered['done']:
                        triggered['done'] = True
                        store.backfill_image_index_meta()
                    return self._inner.execute(sql, *args, **kwargs)

            with patch('bmk_studio.discovery.connect_db', side_effect=lambda *a, **kw: RaceConn(real_connect(*a, **kw))):
                months, missing = discovery.timeline(db_path, 'generated')
            self.assertTrue(triggered['done'])
            # 스냅샷 고정이 없으면 200건만 나와야 하지만, BEGIN 스냅샷으로 260건 전체 일치
            self.assertEqual((months, missing), ([('2026-05', 260)], 0))
        finally:
            store.db.close()


if __name__ == '__main__':
    unittest.main()
