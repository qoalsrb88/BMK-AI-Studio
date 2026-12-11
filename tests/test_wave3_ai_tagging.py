"""Wave 3-2 회귀 테스트: semantic 세션 캐싱·벌크 SQL·벡터화·썸네일/점수순 갤러리, batch saved_tags·compact JSON·단일 워커 스트리밍, tagger VRAM 해제."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import io
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton, QTreeWidget

from bmk_studio import app as app_mod
from bmk_studio import batch as batch_mod
from bmk_studio import semantic
from bmk_studio.batch import BatchTagJob
from bmk_studio.core import Store, compact_json_text, file_stamp, json_text
from bmk_studio.tagger import Tagger, inference_signature


def _ensure_app():
    return QApplication.instance() or QApplication([])


class _FakeSemanticEncoder:
    key = 'fake-sem-v1'
    calls = 0
    inits = 0

    def __init__(self, folder):
        type(self).inits += 1
        self.folder = str(folder)

    def encode(self, texts):
        type(self).calls += len(texts)
        vecs = []
        for t in texts:
            if 'forest' in t:
                vecs.append([1.0, 0.0, 0.0])
            elif 'ocean' in t:
                vecs.append([0.0, 1.0, 0.0])
            else:
                vecs.append([0.5, 0.5, 0.0])
        arr = np.asarray(vecs, dtype=np.float32)
        norms = np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)
        return arr / norms


class _FakeTagger:
    def __init__(self, precision='fp32'):
        self.precision = precision
        self.loaded = None
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def run_many(self, paths, model_dir):
        self.calls.append(list(paths))
        self.started.set()
        self.release.wait(10)
        return [
            {
                'device': 'cpu',
                'model': Path(model_dir).name,
                'precision': self.precision,
                'scores': [
                    {'tag': f'tag_{Path(p).stem}', 'category': 0, 'score': 0.92},
                    {'tag': 'general_tag', 'category': 0, 'score': 0.51},
                ],
            }
            for p in paths
        ]

    def unload(self):
        self.loaded = None


class Wave3AiTaggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.model = self.root / 'wd_model'
        self.model.mkdir()
        for name in ('config.json', 'model.safetensors', 'selected_tags.csv'):
            (self.model / name).write_text('fixture', encoding='utf-8')
        semantic.clear_encoder_cache()

    def tearDown(self):
        semantic.clear_encoder_cache()
        self.temp.cleanup()

    def _make_semantic_model_dir(self, name='sem_model'):
        folder = self.root / name
        (folder / 'onnx').mkdir(parents=True, exist_ok=True)
        for rel in ('install_manifest.json', *sorted(semantic.FILES)):
            (folder / rel).write_text(f'data-{name}-{rel}', encoding='utf-8')
        return folder

    def _make_png(self, name, color='blue', size=(48, 48)):
        p = self.root / name
        Image.new('RGB', size, color).save(p)
        return str(p)

    def test_semantic_encoder_cache_reuse_invalidation_and_lru(self):
        """get_encoder가 동일 폴더 재사용, 파일 변경 무효화, LRU 상한(2) 퇴출을 수행하는지 검증."""
        m1 = self._make_semantic_model_dir('m1')
        m2 = self._make_semantic_model_dir('m2')
        m3 = self._make_semantic_model_dir('m3')
        _FakeSemanticEncoder.inits = 0

        with patch.object(semantic, 'Encoder', _FakeSemanticEncoder):
            e1a = semantic.get_encoder(m1)
            e1b = semantic.get_encoder(m1)
            self.assertIs(e1a, e1b)
            self.assertEqual(_FakeSemanticEncoder.inits, 1)

            # 모델 파일 변경 시 스탬프 변화 감지 -> 재초기화
            (m1 / 'tokenizer.json').write_text('modified-tokenizer-content', encoding='utf-8')
            e1c = semantic.get_encoder(m1)
            self.assertIsNot(e1a, e1c)
            self.assertEqual(_FakeSemanticEncoder.inits, 2)

            # LRU max=2: m1 -> m2 -> m3 삽입 시 m1 퇴출
            _ = semantic.get_encoder(m2)
            _ = semantic.get_encoder(m3)
            self.assertEqual(_FakeSemanticEncoder.inits, 4)
            e1d = semantic.get_encoder(m1)
            self.assertIsNot(e1c, e1d)
            self.assertEqual(_FakeSemanticEncoder.inits, 5)

    def test_semantic_bulk_sql_zero_json_parse_and_vectorized_scoring(self):
        """semantic.search가 벌크 SQL·파생 컬럼(JSON 파싱 0회)·NumPy 행렬곱으로 정확히 순위 매기는지 검증."""
        store = Store(self.root / 'data')
        db_path = store.root / 'library.sqlite3'
        try:
            paths = []
            for i in range(25):
                p = self._make_png(f's_{i:02d}.png', (i * 9, 40, 100))
                pos = 'forest magic' if i == 17 else ('ocean wave' if i == 3 else 'meadow clouds')
                rec = {'positive': pos, 'negative': '', 'size': [48, 48], 'raw': {}}
                store.index_image(p, file_stamp(p), (Path(p).name + '\n' + json.dumps(rec)).casefold(), b'')
                paths.append(p)
        finally:
            store.db.close()

        _FakeSemanticEncoder.calls = 0
        # 동기화된 DB에서 positive 의미 검색 시 organize.field(JSON 파싱) 호출 0회
        with patch('bmk_studio.semantic.field', side_effect=AssertionError('JSON 파싱 발생!')):
            first = semantic.search(db_path, paths + [paths[17]], 'forest', 'unused', encoder_factory=_FakeSemanticEncoder)
        self.assertFalse(first['cancelled'])
        self.assertEqual(first['skipped'], 0)
        self.assertEqual(first['matches'][0][1], paths[17])
        # 중복 경로 paths[17]가 재인코딩되지 않아 query(1) + 고유 25개 = 26회
        self.assertEqual(_FakeSemanticEncoder.calls, 26)

        # 2회차는 전체 캐시 히트 -> query(1)만 인코딩, 행렬곱 순위 동일
        second = semantic.search(db_path, paths, 'forest', 'unused', encoder_factory=_FakeSemanticEncoder)
        self.assertEqual(_FakeSemanticEncoder.calls, 27)
        self.assertEqual(second['matches'][0][1], paths[17])
        self.assertAlmostEqual(second['matches'][0][0], first['matches'][0][0], places=5)

    def test_saved_tags_preflight_compact_json_and_legacy_pretty_compat(self):
        """saved_tags 선조회로 해시·DB 재쓰기 생략, compact JSON 크기 절감 및 구 pretty JSON 하위 호환 검증."""
        store = Store(self.root / 'data')
        p1 = self._make_png('img1.png', 'red')
        p2 = self._make_png('img2.png', 'green')
        p1_copy = str(self.root / 'img1_copy.png')
        shutil.copy2(p1, p1_copy)
        store.db.close()

        # 1회차: 실제 추론 후 compact JSON 저장 확인
        tagger = _FakeTagger()
        job1 = BatchTagJob([p1, p2], str(self.model), tagger, self.root / 'data', batch_size=2)
        job1.run()
        self.assertEqual(job1.stats['completed'], 2)
        self.assertEqual(job1.stats['cached'], 0)
        self.assertEqual(len(tagger.calls), 1)

        store = Store(self.root / 'data')
        try:
            raw_scores = [r[0] for r in store.db.execute('SELECT scores FROM tags').fetchall()]
            self.assertEqual(len(raw_scores), 2)
            for s in raw_scores:
                self.assertNotIn('\n', s)
                self.assertLess(len(s), len(json_text(json.loads(s))))

            # 구 pretty JSON을 직접 넣어도 하위 호환으로 정상 읽기 가능
            legacy_payload = {'device': 'cpu', 'model': 'old', 'precision': 'fp32', 'scores': [{'tag': 'legacy_tag', 'category': 0, 'score': 0.88}]}
            with store.db:
                store.db.execute('INSERT OR REPLACE INTO tags VALUES(?,?)', ('legacy_key', json_text(legacy_payload)))
            self.assertEqual(store.cache('legacy_key'), legacy_payload)
        finally:
            store.db.close()

        # 2회차(동일 경로·스탬프): saved_tags 히트로 fingerprint 0회, record_tag_run 0회
        with patch.object(batch_mod, 'fingerprint', side_effect=AssertionError('saved_tags 히트 시 해시 금지!')), \
             patch.object(Store, 'record_tag_run', side_effect=AssertionError('saved_tags 히트 시 DB 재쓰기 금지!')):
            job2 = BatchTagJob([p1, p2], str(self.model), tagger, self.root / 'data', batch_size=2)
            job2.run()
        self.assertEqual(job2.stats['completed'], 2)
        self.assertEqual(job2.stats['cached'], 2)
        self.assertEqual(len(tagger.calls), 1)

        # 3회차(동일 콘텐츠 복사본 p1_copy): saved_tags 미스 -> fingerprint 1회 -> tags 캐시 히트 -> link_tag_run(record_tag_run 0회)
        with patch.object(Store, 'record_tag_run', side_effect=AssertionError('콘텐츠 캐시 히트 시 tags 재쓰기 금지!')), \
             patch.object(Store, 'link_tag_run', wraps=Store.link_tag_run, autospec=True) as link_spy:
            job3 = BatchTagJob([p1_copy], str(self.model), tagger, self.root / 'data', batch_size=2)
            job3.run()
        self.assertEqual(job3.stats['completed'], 1)
        self.assertEqual(job3.stats['cached'], 1)
        self.assertEqual(link_spy.call_count, 1)

    def test_tagger_unload_releases_vram_before_model_or_precision_switch(self):
        """모델/정밀도 전환 시 새 모델 생성 전에 기존 모델 .to('cpu') 및 torch.cuda.empty_cache()가 호출되는지 검증."""
        events = []

        class _FakeCudaModel:
            def __init__(self, tag):
                self.tag = tag
                self.pretrained_cfg = {}
                self.num_classes = 1
            def eval(self):
                return self
            def load_state_dict(self, state):
                events.append(('load_state', self.tag))
            def to(self, device, **kwargs):
                events.append(('to', self.tag, str(device)))
                return self

        (self.model / 'selected_tags.csv').write_text('tag_id,name,category,count\n1,girl,0,100\n', encoding='utf-8')
        model_b = self.root / 'wd_model_b'
        model_b.mkdir()
        for name in ('config.json', 'model.safetensors', 'selected_tags.csv'):
            (model_b / name).write_text((self.model / name).read_text(encoding='utf-8'), encoding='utf-8')

        fake_torch = MagicMock()
        fake_torch.device.side_effect = lambda d: MagicMock(type=d, __str__=lambda s: d)
        fake_torch.cuda.is_available.return_value = True
        fake_torch.cuda.is_bf16_supported.return_value = True
        fake_torch.cuda.empty_cache.side_effect = lambda: events.append(('empty_cache',))
        fake_timm = MagicMock()
        created = []
        def _create(spec, pretrained=False):
            tag = Path(spec.split('local-dir:', 1)[1]).name
            events.append(('create', tag))
            m = _FakeCudaModel(tag)
            created.append(m)
            return m
        fake_timm.create_model.side_effect = _create
        fake_timm.data.resolve_data_config.return_value = {'input_size': (3, 448, 448), 'mean': (0.5, 0.5, 0.5), 'std': (0.5, 0.5, 0.5)}
        fake_st = MagicMock()
        fake_st.load_file.return_value = {}

        with patch.dict('sys.modules', {'torch': fake_torch, 'timm': fake_timm, 'safetensors.torch': fake_st}):
            tagger = Tagger(precision='fp32')
            tagger._load_model(self.model)
            events.clear()
            # 모델 A -> 모델 B 전환 시 새 모델 create 전에 기존 모델 cpu 이동 + empty_cache가 먼저 실행돼야 함
            tagger._load_model(model_b)
            self.assertLess(events.index(('to', 'wd_model', 'cpu')), events.index(('create', 'wd_model_b')))
            self.assertLess(events.index(('empty_cache',)), events.index(('create', 'wd_model_b')))

            events.clear()
            # 정밀도 전환(fp32 -> fp16)도 기존 VRAM 해제 후 재로드
            tagger.precision = 'fp16'
            tagger._load_model(model_b)
            self.assertLess(events.index(('empty_cache',)), events.index(('create', 'wd_model_b')))

            events.clear()
            tagger.unload()
            self.assertIsNone(tagger.loaded)
            self.assertIsNone(tagger.model)
            self.assertIn(('empty_cache',), events)

    def test_single_worker_streaming_queue_and_discovery_gallery_order_icons(self):
        """대기열 단일 BatchTagJob 스트리밍 및 의미/유사 검색 썸네일·유사도 점수순 갤러리 연동을 검증."""
        app = _ensure_app()
        app_mod.configure_app(app)
        paths = [self._make_png(f'q_{i}.png', (i * 40, 80, 140)) for i in range(5)]

        with patch('bmk_studio.app.QSettings', side_effect=lambda *a: QSettings(str(self.root / 's.ini'), QSettings.Format.IniFormat)):
            w = app_mod.Studio(self.root / 'studio')
            try:
                w.add_paths(paths, open_first=False)
                deadline = time.monotonic() + 15
                while (w.jobs or w.pending_index) and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.01)

                # 1) 대기열 단일 워커 스트리밍: 5장 / batch_size=2 -> BatchTagJob 생성 정확히 1회
                w.model_path.setText(str(self.model))
                fake_tagger = _FakeTagger()
                w.tagger = fake_tagger
                w.batch_size.setValue(2)
                w.tag_queue = list(paths)

                spawn_count = {'n': 0}
                orig_lazy = app_mod._lazy
                def count_batch_cls(name):
                    cls = orig_lazy(name)
                    if name == 'BatchTagJob':
                        class CountingJob(cls):
                            def __init__(self, *a, **kw):
                                spawn_count['n'] += 1
                                super().__init__(*a, **kw)
                        return CountingJob
                    return cls

                with patch.object(app_mod, '_lazy', side_effect=count_batch_cls):
                    w.run_queue()
                    deadline = time.monotonic() + 15
                    while (w.queue_running or w.tag_busy) and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(0.01)

                self.assertEqual(spawn_count['n'], 1, '대기열은 단일 BatchTagJob 워커로 스트리밍되어야 함')
                self.assertEqual([len(c) for c in fake_tagger.calls], [2, 2, 1])
                self.assertEqual(w.tag_queue, [])
                self.assertEqual(w.last_batch_summary['completed'], 5)

                # 2) 의미 검색 결과: 썸네일 아이콘 표시 + 갤러리에서 보기 시 유사도 점수순 유지
                ranked = [(0.95, paths[4]), (0.81, paths[1]), (0.42, paths[3])]
                seen_icons = []
                def drive_semantic_dialog():
                    dlg = app.activeModalWidget()
                    if dlg and dlg.windowTitle() == '의미 검색 결과':
                        lw = dlg.findChild(QListWidget)
                        for idx in range(lw.count()):
                            seen_icons.append(not lw.item(idx).icon().isNull())
                        next(b for b in dlg.findChildren(QPushButton) if b.text() == '결과를 갤러리에서 보기').click()
                QTimer.singleShot(30, drive_semantic_dialog)
                w.semantic_results({'matches': ranked, 'skipped': 2, 'cancelled': False, 'source': 'positive'}, '테스트')
                app.processEvents()

                self.assertEqual(seen_icons, [True, True, True])
                self.assertEqual(w.visible_paths(), [paths[4], paths[1], paths[3]])

                # 정렬 키 변경 시 임시 유사도순 해제 -> 이름 오름차순 적용
                w.library.proxy.set_sort_key('name_asc')
                app.processEvents()
                self.assertEqual(w.visible_paths(), [paths[1], paths[3], paths[4]])

                # 모두 해제 시 전체 5개 복구
                w.clear_browser_filters()
                app.processEvents()
                self.assertEqual(len(w.visible_paths()), 5)
                self.assertIsNone(w.library.transient_order)

                # 3) 유사 이미지 결과: 그룹 대표 아이콘 + 펼침 시 자식 썸네일 지연 로드
                sim_checks = {}
                def drive_similar_dialog():
                    dlg = app.activeModalWidget()
                    if dlg and dlg.windowTitle() == '시각적으로 비슷한 후보':
                        tree = dlg.findChild(QTreeWidget)
                        parent = tree.topLevelItem(0)
                        sim_checks['parent_icon'] = not parent.icon(0).isNull()
                        sim_checks['child_before_expand'] = parent.child(0).icon(0).isNull()
                        tree.expandItem(parent)
                        app.processEvents()
                        sim_checks['child_after_expand'] = not parent.child(0).icon(0).isNull()
                        dlg.accept()
                QTimer.singleShot(30, drive_similar_dialog)
                w.similar_results({'groups': [[paths[2], paths[0]]], 'failed': [], 'cancelled': False})
                app.processEvents()
                self.assertEqual(sim_checks, {'parent_icon': True, 'child_before_expand': True, 'child_after_expand': True})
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
