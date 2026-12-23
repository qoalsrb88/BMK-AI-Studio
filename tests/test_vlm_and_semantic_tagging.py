"""VLM 6종 백엔드, DPAPI 비밀 저장소, TagOrganizer 시맨틱 포맷팅, SQLite v5 검색/이전 단위 테스트."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from PIL import Image

from bmk_studio.core import Store, file_stamp, fingerprint
from bmk_studio.data_location import copy_data
from bmk_studio.library_disk import SearchJob
from bmk_studio.maintenance import reset_user_data
from bmk_studio.model_download import MODELS
from bmk_studio.relink import relink_source
from bmk_studio.semantic import search as semantic_search
from bmk_studio.tag_format import (
    TagItem,
    TagSemanticInfo,
    build_combined_copy_text,
    build_vlm_only_copy_text,
    build_vlm_output_segments,
    classify_tags,
    compare_source_and_ai_tags,
    compute_vlm_anchor_tags,
    default_tag_format_settings,
    format_copy_groups_to_text,
    format_single_tag,
    load_bundled_tag_pack,
    normalize_vlm_weight,
    parse_prompt_tags,
    partition_tags_for_ui,
    resolve_effective_vlm_weight,
    wd_scores_to_tag_items,
)
from bmk_studio.vlm import (
    HttpResponseData,
    VlmError,
    build_vlm_cache_key,
    build_vlm_prompts,
    call_vlm_multimodal,
    clear_provider_capability_cache,
    default_vlm_settings,
    enrich_image_with_vlm,
    find_configured_local_fallback_provider,
    is_insecure_remote_http_url,
    is_loopback_url,
    list_vlm_models,
    merge_vlm_settings,
    normalize_vlm_base_url,
    parse_vlm_details_response,
    prepare_image_for_vlm,
    searchable_vlm_text,
    test_vlm_connection,
    validate_vlm_api_key_format,
    vlm_url_origin,
)
from bmk_studio.vlm_batch import VlmSingleJob
from bmk_studio.vlm_secrets import load_vlm_secrets, sanitize_error_snippet, save_vlm_secrets, secrets_path


class ModelAndTagFormatTests(unittest.TestCase):
    def test_convnext_model_in_official_list(self):
        self.assertIn('WD ConvNeXt v3', MODELS)
        self.assertEqual(MODELS['WD ConvNeXt v3'], 'SmilingWolf/wd-convnext-tagger-v3')

    def test_syntax_modes_and_kaomoji_protection(self):
        self.assertEqual(format_single_tag('hatsune_miku_(append)', 'character', 'nai', True), 'hatsune miku (append)')
        self.assertEqual(format_single_tag('hatsune_miku_(append)', 'character', 'local', True), r'hatsune miku \(append\)')
        self.assertEqual(format_single_tag('artist:naga_u', 'artist', 'anima', True), '@naga u')
        self.assertEqual(format_single_tag('foo_(bar)', 'general', 'anima', True), r'foo \(bar\)')
        self.assertEqual(format_single_tag('^_^', 'general', 'nai', True), '^_^')
        self.assertEqual(format_single_tag('>_<', 'general', 'local', True), '>_<')

    def test_semantic_presets_and_exception_include(self):
        tags = [
            TagItem('1girl', 'general', 0.99),
            TagItem('long_hair', 'general', 0.95),
            TagItem('pleated_skirt', 'general', 0.88),
            TagItem('sword', 'general', 0.82),
            TagItem('standing', 'general', 0.90),
            TagItem('outdoors', 'general', 0.85),
            TagItem('masterpiece', 'meta', 0.92),
        ]
        cls = {
            'general:1girl': TagSemanticInfo('subject/count', 'subject'),
            'general:long_hair': TagSemanticInfo('body/hair', 'body'),
            'general:pleated_skirt': TagSemanticInfo('clothes/bottom', 'clothes'),
            'general:sword': TagSemanticInfo('object/weapon', 'object'),
            'general:standing': TagSemanticInfo('action/posture', 'action'),
            'general:outdoors': TagSemanticInfo('background/location', 'background'),
            'meta:masterpiece': TagSemanticInfo('meta/quality', 'meta'),
        }

        cfg = default_tag_format_settings()
        cfg['extraction_preset'] = 'character-design'
        cfg['include_design_props'] = False
        part = partition_tags_for_ui(tags, cfg, classifications=cls, pack_available=True)
        selected_names = [t.name for t in part['selected']]
        self.assertEqual(selected_names, ['pleated_skirt', 'long_hair'])
        self.assertIn('sword', [t.name for t in part['excluded_by_preset']])

        # 소품·무기 토글 ON 시 sword 포함
        cfg['include_design_props'] = True
        part_props = partition_tags_for_ui(tags, cfg, classifications=cls, pack_available=True)
        self.assertIn('sword', [t.name for t in part_props['selected']])

        # 제외된 태그 클릭 예외 포함
        part_inc = partition_tags_for_ui(
            tags, cfg, included_names={'outdoors'}, classifications=cls, pack_available=True
        )
        self.assertIn('outdoors', [t.name for t in part_inc['selected']])

        # 포즈·구도 프리셋
        cfg['extraction_preset'] = 'pose-composition'
        part_pose = partition_tags_for_ui(tags, cfg, classifications=cls, pack_available=True)
        self.assertEqual([t.name for t in part_pose['selected']], ['1girl', 'standing', 'outdoors'])

    def test_vlm_weight_formatting_by_syntax(self):
        cfg = default_tag_format_settings()
        cfg['syntax_mode'] = 'nai'
        cfg['trailing_comma'] = True
        self.assertEqual(
            build_vlm_only_copy_text(['soft rim light', 'lace trim'], cfg, 'phrases', 1.0),
            'soft rim light, lace trim,',
        )
        self.assertEqual(
            build_vlm_only_copy_text(['soft rim light', 'lace trim'], cfg, 'phrases', 0.7),
            '0.7::soft rim light, lace trim ::,',
        )
        cfg['syntax_mode'] = 'local'
        self.assertEqual(
            build_vlm_only_copy_text(['soft rim light (warm)'], cfg, 'phrases', 1.2),
            r'(soft rim light \(warm\):1.2),',
        )
        cfg['syntax_mode'] = 'anima'
        self.assertEqual(
            build_vlm_only_copy_text(['Warm light'], cfg, 'sentences', 0.8),
            '(Warm light.:0.8)',
        )
        self.assertEqual(normalize_vlm_weight(9.9), 2.0)
        self.assertEqual(normalize_vlm_weight(-1), 0.1)

    def test_combined_copy_text_preserves_line_breaks(self):
        cfg = default_tag_format_settings()
        cfg['extraction_preset'] = 'raw-all'
        cfg['line_break_by_category'] = True
        cfg['trailing_comma'] = True
        tags = wd_scores_to_tag_items({
            'scores': [
                {'tag': 'long_hair', 'category': 0, 'score': 0.9},
                {'tag': 'amiya', 'category': 4, 'score': 0.95},
                {'tag': 'general', 'category': 9, 'score': 0.99},
            ]
        })
        part = partition_tags_for_ui(tags, cfg, pack_available=False)
        combined = build_combined_copy_text(part['copy_groups'], ['soft silk sheen'], cfg, 'phrases', 1.0)
        self.assertEqual(combined, 'amiya,\nlong hair,\nsoft silk sheen,')

    def test_real_tagpack_classification_and_release_path_policy(self):
        from scripts.package_release import _is_private_path

        self.assertFalse(_is_private_path(Path('_internal/bmk_studio/tagpack/tagpack.json.gz')))
        self.assertTrue(_is_private_path(Path('_internal/vlm-secrets.private.json')))

        pack = load_bundled_tag_pack()
        if pack is not None:
            cls = classify_tags([
                TagItem('long_hair', 'general', 0.9),
                TagItem('pleated_skirt', 'general', 0.9),
                TagItem('my_custom_long_ribbon_hair', 'general', 0.8),
            ], pack)
            self.assertEqual(cls['general:long_hair'].primary, 'body/hair')
            self.assertTrue(cls['general:pleated_skirt'].primary.startswith('clothes/'))
            # organize(key, pack, options) guess 경로 정상 호출 검증
            self.assertIn('general:my_custom_long_ribbon_hair', cls)

    def test_compute_vlm_anchor_tags_matches_preset_and_blacklist(self):
        scores = {
            'scores': [
                {'tag': 'long_hair', 'category': 0, 'score': 0.95},
                {'tag': 'outdoors', 'category': 0, 'score': 0.90},
                {'tag': 'bad_tag', 'category': 0, 'score': 0.92},
            ]
        }
        cfg = default_tag_format_settings()
        cfg['extraction_preset'] = 'raw-all'
        cfg['blacklist'] = ['bad_tag']
        anchors = compute_vlm_anchor_tags(scores, cfg, pack=None)
        self.assertEqual(anchors, ['long_hair', 'outdoors'])


class VlmSecretsAndEngineTests(unittest.TestCase):
    def setUp(self):
        clear_provider_capability_cache()

    def test_dpapi_secret_roundtrip_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret_val = 'sk-test-secret-value-1234567890'
            save_vlm_secrets(tmp, {'openai': secret_val, 'ollama': ''})
            raw_file = secrets_path(tmp).read_text(encoding='utf-8')
            if os.name == 'nt':
                self.assertNotIn(secret_val, raw_file)
                self.assertIn('"dpapi"', raw_file)
            loaded = load_vlm_secrets(tmp)
            self.assertEqual(loaded, {'openai': secret_val})
            self.assertEqual(
                sanitize_error_snippet(f'auth error for {secret_val}', secret_val),
                'auth error for [REDACTED]',
            )
            if os.name == 'nt':
                with patch('bmk_studio.vlm_secrets._dpapi_protect', return_value=None):
                    with self.assertRaises(RuntimeError):
                        save_vlm_secrets(tmp, {'openai': 'new-key-should-not-write'})
                # 기존 비밀 파일이 보존되었는지 확인
                self.assertEqual(load_vlm_secrets(tmp), {'openai': secret_val})

    def test_api_key_newline_rejected_and_truncated_json_rejected(self):
        with self.assertRaises(VlmError) as ctx:
            validate_vlm_api_key_format('sk-abc\ndef', 'openai')
        self.assertEqual(ctx.exception.code, 'auth')
        self.assertNotIn('sk-abc', str(ctx.exception))

        # 비활성 프로필 쿼리 포함 URL은 기본 서버로 되돌리지 않고 빈 문자열로 정화됨
        merged = merge_vlm_settings({
            'active_provider': 'ollama',
            'profiles': {'gemini': {'base_url': 'https://generativelanguage.googleapis.com/v1beta?key=LEAK', 'model': 'gemini-2.5-flash'}},
        })
        self.assertEqual(merged['profiles']['gemini']['base_url'], '')

        # 대괄호 분류 라벨 줄바꿈 폴백([lighting]: ...)은 잘린 JSON으로 오탐하지 않고 정상 파싱됨
        bracket_plain = '[lighting]: warm rim light\n[pose]: fingers gently curled'
        parsed_bracket = parse_vlm_details_response(bracket_plain, style='phrases')
        self.assertTrue(parsed_bracket['fallback_parsed'])
        self.assertEqual([it['category'] for it in parsed_bracket['items']], ['lighting', 'pose'])

        # 잘린 JSON / 닫히지 않은 <think> 거부
        with self.assertRaises(VlmError) as ctx_json:
            parse_vlm_details_response('{"details":[{"category":"outfit","text":"silk', style='phrases')
        self.assertEqual(ctx_json.exception.code, 'invalid_response')

        with self.assertRaises(VlmError) as ctx_think:
            parse_vlm_details_response('<think>still thinking without close tag', style='phrases')
        self.assertEqual(ctx_think.exception.code, 'invalid_response')

        # finish_reason='length' 및 Gemini MAX_TOKENS 거부
        im = Image.new('RGB', (64, 64), (10, 20, 30))
        cfg = default_vlm_settings()
        cfg['active_provider'] = 'openai'
        with self.assertRaises(VlmError) as ctx_len:
            enrich_image_with_vlm(
                image_source=im,
                anchor_tags=[],
                settings=cfg,
                secrets={'openai': 'sk-valid'},
                transport=lambda *a: HttpResponseData(200, json.dumps({'choices': [{'finish_reason': 'length', 'message': {'content': '{"details":['}}]})),
            )
        self.assertEqual(ctx_len.exception.code, 'invalid_response')

        cfg['active_provider'] = 'gemini'
        with self.assertRaises(VlmError) as ctx_max:
            enrich_image_with_vlm(
                image_source=im,
                anchor_tags=[],
                settings=cfg,
                secrets={'gemini': 'valid-key'},
                transport=lambda *a: HttpResponseData(200, json.dumps({'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': '{"details":['}]}}]})),
            )
        self.assertEqual(ctx_max.exception.code, 'invalid_response')

    def test_url_validation_and_fallback_detection(self):
        self.assertEqual(normalize_vlm_base_url('https://api.openai.com/v1///'), 'https://api.openai.com/v1')
        self.assertIsNone(normalize_vlm_base_url('https://api.openai.com/v1?key=abc'))
        self.assertIsNone(normalize_vlm_base_url('https://user:pass@example.com/v1'))
        self.assertIsNone(normalize_vlm_base_url('file:///etc/passwd'))
        self.assertTrue(is_loopback_url('http://127.0.0.1:11434/v1'))
        self.assertFalse(is_insecure_remote_http_url('http://localhost:1234/v1'))
        self.assertTrue(is_insecure_remote_http_url('http://10.0.0.5:8000/v1'))

        cfg = default_vlm_settings()
        cfg['profiles']['ollama']['model'] = 'qwen2.5vl:7b'
        self.assertEqual(find_configured_local_fallback_provider('gemini', cfg, {'gemini': 'k'}), 'ollama')
        self.assertIsNone(find_configured_local_fallback_provider('ollama', cfg, {}))

    def test_prepare_image_from_pil_and_file_with_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            im = Image.new('RGBA', (2000, 1000), (255, 0, 0, 128))
            p = Path(tmp) / 'sample.png'
            im.save(p)
            prep_file = prepare_image_for_vlm(p, max_dimension=1024)
            self.assertEqual((prep_file.width, prep_file.height), (1024, 512))
            self.assertEqual(prep_file.mime_type, 'image/jpeg')
            prep_crop = prepare_image_for_vlm(im.crop((0, 0, 600, 600)), max_dimension=1024)
            self.assertEqual((prep_crop.width, prep_crop.height), (600, 600))
            self.assertNotEqual(prep_file.content_sha256, prep_crop.content_sha256)

    def test_prompt_builder_and_parser_edge_cases(self):
        prompts = build_vlm_prompts(
            anchor_tags=['long_hair', 'long hair', 'blue_eyes'],
            extraction_preset='character-design',
            include_design_props=False,
            style='phrases',
            depth='concise',
            custom_instruction='focus on embroidery',
        )
        self.assertIn('CHARACTER DESIGN', prompts['system_prompt'])
        self.assertIn('2 to 4', prompts['system_prompt'])
        self.assertIn('focus on embroidery', prompts['user_prompt'])

        # <think> + 코드펜스 + 앵커 중복 제거 + 별칭 매핑
        raw = '<think>reasoning...</think>\n```json\n{"details":[{"category":"clothes","text":"long hair"},{"category":"fabric","text":"delicate gold lace trim."}]}\n```'
        parsed = parse_vlm_details_response(raw, style='phrases', anchor_tags=['long_hair'])
        self.assertFalse(parsed['fallback_parsed'])
        self.assertEqual(len(parsed['items']), 1)
        self.assertEqual(parsed['items'][0]['category'], 'outfit')
        self.assertEqual(parsed['items'][0]['text'], 'delicate gold lace trim')

        # 폴백 줄바꿈 파싱
        plain = '- lighting: warm golden rim light along hair edges\n- hands: fingers lightly resting on hilt'
        parsed_plain = parse_vlm_details_response(plain, style='phrases')
        self.assertTrue(parsed_plain['fallback_parsed'])
        self.assertEqual([it['category'] for it in parsed_plain['items']], ['lighting', 'pose'])

        # 거절 문구 판별
        with self.assertRaises(VlmError) as ctx:
            parse_vlm_details_response("I'm sorry, I cannot assist with describing this image.", style='phrases')
        self.assertEqual(ctx.exception.code, 'refusal')

    def test_gemini_and_openai_retry_and_refusal(self):
        im = Image.new('RGB', (320, 240), (30, 60, 90))
        cfg = default_vlm_settings()
        cfg['reasoning_effort'] = 'low'

        # Gemini thinkingConfig 400 -> 자동 제거 후 성공
        calls = []

        def gemini_transport(url, method, headers, body, timeout):
            payload = json.loads(body.decode('utf-8'))
            calls.append(payload)
            if 'thinkingConfig' in payload.get('generationConfig', {}):
                return HttpResponseData(400, json.dumps({'error': {'message': 'thinkingConfig unsupported'}}))
            return HttpResponseData(
                200,
                json.dumps({
                    'candidates': [{
                        'finishReason': 'STOP',
                        'content': {'parts': [{'text': json.dumps({'details': [{'category': 'lighting', 'text': 'cool twilight glow'}]})}]},
                    }]
                }),
            )

        res = enrich_image_with_vlm(
            image_source=im,
            anchor_tags=['1girl'],
            settings=cfg,
            secrets={'gemini': 'test-gemini-key'},
            transport=gemini_transport,
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(res['items'][0]['text'], 'cool twilight glow')

        # OpenAI content_filter -> refusal
        cfg['active_provider'] = 'openai'
        def openai_refusal(url, method, headers, body, timeout):
            return HttpResponseData(200, json.dumps({'choices': [{'finish_reason': 'content_filter', 'message': {'content': ''}}]}))

        with self.assertRaises(VlmError) as ctx:
            enrich_image_with_vlm(
                image_source=im,
                anchor_tags=[],
                settings=cfg,
                secrets={'openai': 'test-openai-key'},
                transport=openai_refusal,
            )
        self.assertEqual(ctx.exception.code, 'refusal')

        # Ollama 모델 조회 & 테스트
        def ollama_transport(url, method, headers, body, timeout):
            if url.endswith('/api/tags'):
                return HttpResponseData(200, json.dumps({'models': [{'name': 'gemma4:26b'}]}))
            return HttpResponseData(200, json.dumps({'choices': [{'message': {'content': 'OK'}}]}))

        models = list_vlm_models(provider='ollama', base_url='http://localhost:11434/v1', transport=ollama_transport)
        self.assertEqual(models, ['gemma4:26b'])
        ping = test_vlm_connection(provider='ollama', base_url='http://localhost:11434/v1', model='gemma4:26b', transport=ollama_transport)
        self.assertTrue(ping['ok'])


class VlmPersistenceSearchAndMaintenanceTests(unittest.TestCase):
    def test_sqlite_v5_search_semantic_copy_and_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / 'data'
            img_path = root / 'exports' / 'hero.png'
            img_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (128, 128), (120, 80, 60)).save(img_path)
            stamp = file_stamp(img_path)

            store = Store(root)
            try:
                store.index_image(img_path, stamp, 'hero.png\n{}', b'')
                vlm_res = {
                    'items': [{
                        'id': 'vlm-0-aaa',
                        'category': 'lighting',
                        'text': 'iridescent amber rim light',
                        'ko': '무지갯빛 호박색 역광',
                    }],
                    'provider': 'ollama',
                    'model': 'gemma4:26b',
                    'style': 'phrases',
                    'depth': 'standard',
                    'extraction_preset': 'full-scene',
                }
                store.record_vlm_run(img_path, 'source', stamp, 'ck-1', vlm_res, update_search=True)
                self.assertEqual(store.saved_vlm_run(img_path, 'source', stamp)['model'], 'gemma4:26b')
                vlm_idx_text = store.search_extras(img_path)[str(img_path)]['vlm']
                self.assertIn('iridescent amber rim light', vlm_idx_text)
                self.assertIn('호박색 역광', vlm_idx_text)

                # SearchJob: scope='vlm' 및 scope='all' (영문 + 한글 번역 검색)
                db_path = str(root / 'library.sqlite3')
                for scope in ('vlm', 'all'):
                    for query in ('iridescent', '호박색 역광'):
                        job = SearchJob(db_path, [(str(img_path), img_path.name)], query, 1, filters={'scope': scope})
                        captured = []
                        job.result.connect(lambda payload: captured.append(payload))
                        job.run()
                        self.assertTrue(captured and str(img_path) in captured[0][1], f'scope={scope} query={query} failed')

                # semantic.search source='vlm'
                class DummyEncoder:
                    key = 'dummy-v1'
                    def __init__(self, _folder): pass
                    def encode(self, texts):
                        import numpy as np
                        return np.asarray([[1.0, 0.0] if 'amber' in t else [0.0, 1.0] for t in texts], dtype=np.float32)

                sem = semantic_search(db_path, [str(img_path)], 'amber glow', str(root), source='vlm', encoder_factory=DummyEncoder)
                self.assertEqual(len(sem['matches']), 1)
                self.assertEqual(sem['matches'][0][1], str(img_path))
            finally:
                store.db.close()

            # 비밀 파일 저장 + 데이터 폴더 복사 경로 재매핑 검증
            save_vlm_secrets(root, {'gemini': 'my-copy-key-9999'})
            target = base / 'copied'
            copy_data(root, target)
            self.assertEqual(load_vlm_secrets(target), {'gemini': 'my-copy-key-9999'})
            copied_store = Store(target)
            try:
                remapped_img = str(target / 'exports' / 'hero.png')
                row = copied_store.db.execute('SELECT path FROM vlm_search').fetchone()
                self.assertEqual(row[0], remapped_img)
            finally:
                copied_store.db.close()

            # 사용자 데이터 초기화 시 비밀 파일이 영구 삭제 대신 백업 폴더로 이동됨
            reset_summary = reset_user_data(root)
            self.assertIn('vlm-secrets.private.json', reset_summary['moved'])
            self.assertFalse((root / 'vlm-secrets.private.json').exists())
            self.assertTrue((Path(reset_summary['backup_dir']) / 'vlm-secrets.private.json').is_file())

    def test_relink_preserves_vlm_and_preflight_blocks_changed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / 'data'
            old_img = base / 'old.png'
            new_img = base / 'moved.png'
            Image.new('RGB', (96, 96), (70, 90, 110)).save(old_img)
            new_img.write_bytes(old_img.read_bytes())
            old_stamp = file_stamp(old_img)
            digest = fingerprint(old_img)

            store = Store(root)
            try:
                store.remember_source(old_img, digest)
                store.index_image(old_img, old_stamp, 'old.png\n{}', b'')
                ck = f'vlm-v1|source|{digest}|ollama|http://localhost:11434/v1|gemma4|raw-all|0|phrases|standard|1024|auto|h1|h2'
                vlm_res = {'items': [{'id': 'vlm-0-x', 'category': 'lighting', 'text': 'soft moonlight glow', 'ko': '은은한 달빛 광채'}]}
                store.record_vlm_run(old_img, 'source', old_stamp, ck, vlm_res, update_search=True)
            finally:
                store.db.close()

            relink_source(root, old_img, new_img)
            store2 = Store(root)
            try:
                restored = store2.saved_vlm_run(new_img, 'source', file_stamp(new_img))
                self.assertIsNotNone(restored)
                self.assertEqual(restored['items'][0]['text'], 'soft moonlight glow')
                relinked_vlm = store2.search_extras(new_img)[str(new_img.resolve())]['vlm']
                self.assertIn('soft moonlight glow', relinked_vlm)
                self.assertIn('은은한 달빛 광채', relinked_vlm)
            finally:
                store2.db.close()

            # 화면에 열린 원본 해시/스탬프가 디스크에서 교체된 경우 API 호출 자체를 차단
            replaced_img = base / 'replaced.png'
            Image.new('RGB', (96, 96), (200, 10, 10)).save(replaced_img)
            orig_stamp = file_stamp(replaced_img)
            orig_hash = fingerprint(replaced_img)
            # 디스크 내용을 다른 이미지로 교체
            Image.new('RGB', (120, 120), (10, 200, 10)).save(replaced_img)

            called = [0]
            def should_not_be_called(**kwargs):
                called[0] += 1
                return {'items': [{'id': 'x', 'category': 'general', 'text': 'nope'}]}

            failed_events = []
            cfg = default_vlm_settings()
            cfg['active_provider'] = 'ollama'
            cfg['profiles']['ollama']['model'] = 'gemma4:26b'
            job = VlmSingleJob(
                root=root,
                path=str(replaced_img),
                stamp=orig_stamp,
                image_source=str(replaced_img),
                anchor_tags=[],
                settings=cfg,
                secrets={},
                extraction_preset='raw-all',
                include_design_props=False,
                source_scope='source',
                expected_hash=orig_hash,
            )
            job.failed.connect(lambda code, msg, prov: failed_events.append((code, msg, prov)))
            with patch('bmk_studio.vlm_batch.enrich_image_with_vlm', side_effect=should_not_be_called):
                job.run()
            self.assertEqual(called[0], 0)
            self.assertTrue(failed_events and failed_events[0][0] == 'aborted')

    def test_vlm_multimodal_text_only_and_multi_image(self):
        captured: list[dict] = []

        def fake_openai(url, method, headers, body, timeout):
            payload = json.loads(body.decode('utf-8'))
            captured.append(payload)
            return HttpResponseData(200, json.dumps({'choices': [{'message': {'content': '{"ok":true}'}}]}))

        # 1) 이미지 0장(텍스트 전용): OpenAI user content는 순수 문자열이어야 함
        out_txt = call_vlm_multimodal(
            provider='openai',
            base_url='https://api.openai.com/v1',
            model='gpt-4o-mini',
            api_key='sk-test-key',
            system_prompt='sys',
            user_prompt='remix prompt',
            images=(),
            temperature=0.8,
            expect_json=True,
            transport=fake_openai,
        )
        self.assertEqual(out_txt, '{"ok":true}')
        self.assertIsInstance(captured[-1]['messages'][1]['content'], str)
        self.assertEqual(captured[-1]['temperature'], 0.8)

        # 2) 이미지 2장(멀티모달): OpenAI content 배열 + Gemini parts 순서 검증
        im1 = prepare_image_for_vlm(Image.new('RGB', (120, 120), (10, 20, 30)), 768)
        im2 = prepare_image_for_vlm(Image.new('RGB', (120, 120), (40, 50, 60)), 768)
        call_vlm_multimodal(
            provider='openai',
            base_url='https://api.openai.com/v1',
            model='gpt-4o-mini',
            api_key='sk-test-key',
            system_prompt='sys',
            user_prompt='merge 2 images',
            images=(im1, im2),
            temperature=0.55,
            transport=fake_openai,
        )
        user_content = captured[-1]['messages'][1]['content']
        self.assertIsInstance(user_content, list)
        self.assertEqual(len(user_content), 3)  # text + 2 images

        gem_payloads: list[dict] = []

        def fake_gemini(url, method, headers, body, timeout):
            payload = json.loads(body.decode('utf-8'))
            gem_payloads.append(payload)
            return HttpResponseData(
                200,
                json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '{"variants":[]}'}]}}]}),
            )

        custom_schema = {'type': 'OBJECT', 'properties': {'variants': {'type': 'ARRAY'}}}
        call_vlm_multimodal(
            provider='gemini',
            base_url='https://generativelanguage.googleapis.com/v1beta',
            model='gemini-2.5-flash',
            api_key='gem-key',
            system_prompt='sys',
            user_prompt='merge in gemini',
            images=(im1, im2),
            temperature=1.0,
            expect_json=True,
            gemini_response_schema=custom_schema,
            transport=fake_gemini,
        )
        parts = gem_payloads[-1]['contents'][0]['parts']
        self.assertEqual(len(parts), 3)
        self.assertIn('inlineData', parts[0])
        self.assertIn('inlineData', parts[1])
        self.assertEqual(parts[2]['text'], 'merge in gemini')
        self.assertEqual(gem_payloads[-1]['generationConfig']['responseSchema'], custom_schema)

    def test_vlm_korean_translation_and_cache_key_separation(self):
        p_ko = build_vlm_prompts(anchor_tags=['1girl'], include_korean=True)
        self.assertTrue(p_ko['include_korean'])
        self.assertIn('"ko"', p_ko['system_prompt'])

        raw = json.dumps({
            'details': [
                {'category': 'lighting', 'text': 'warm rim light along hair', 'ko': '머리카락을 따라 흐르는 따뜻한 역광'},
                {'category': 'outfit', 'text': 'gold embroidery on cuffs'},
            ]
        })
        parsed = parse_vlm_details_response(raw, style='phrases')
        self.assertEqual(parsed['items'][0]['ko'], '머리카락을 따라 흐르는 따뜻한 역광')
        self.assertNotIn('ko', parsed['items'][1])
        self.assertIn('따뜻한 역광', searchable_vlm_text({'items': parsed['items']}))

        ck_en = build_vlm_cache_key(
            image_digest='abc', provider='gemini', base_url='https://x', model='m',
            extraction_preset='raw-all', include_design_props=False, style='phrases',
            depth='standard', max_dimension=1024, reasoning_effort='auto',
            custom_instruction='', anchor_tags=['1girl'], include_korean=False,
        )
        ck_ko = build_vlm_cache_key(
            image_digest='abc', provider='gemini', base_url='https://x', model='m',
            extraction_preset='raw-all', include_design_props=False, style='phrases',
            depth='standard', max_dimension=1024, reasoning_effort='auto',
            custom_instruction='', anchor_tags=['1girl'], include_korean=True,
        )
        self.assertNotEqual(ck_en, ck_ko)

    def test_vlm_per_item_weights_merge_and_line_breaks(self):
        cfg = default_tag_format_settings()
        cfg['syntax_mode'] = 'nai'
        cfg['trailing_comma'] = True
        cfg['line_break_by_category'] = True

        entries = [
            {'text': 'warm rim light', 'weight': None},       # 1.0 (global)
            {'text': 'soft dust motes', 'weight': None},      # 1.0 (merged with prev)
            {'text': 'lace collar trim', 'weight': 1.2},      # 1.2 override
            {'text': 'metallic buttons', 'weight': 1.2},      # 1.2 merged
            {'text': 'subtle bokeh', 'weight': 0.8},          # 0.8 override
        ]
        segs = build_vlm_output_segments(entries, cfg, 'phrases', global_weight=1.0, line_break_mode='weight')
        self.assertEqual(len(segs), 3)
        self.assertEqual([s.count for s in segs], [2, 2, 1])
        self.assertEqual(segs[0].text, 'warm rim light, soft dust motes')
        self.assertEqual(segs[1].text, '1.2::lace collar trim, metallic buttons ::')
        self.assertEqual(segs[2].text, '0.8::subtle bokeh ::')

        txt_weight = build_vlm_only_copy_text(entries, cfg, 'phrases', 1.0, 'weight')
        self.assertEqual(
            txt_weight,
            'warm rim light, soft dust motes,\n1.2::lace collar trim, metallic buttons ::,\n0.8::subtle bokeh ::,',
        )
        txt_sentence = build_vlm_only_copy_text(entries[:3], cfg, 'phrases', 1.0, 'sentence')
        self.assertEqual(
            txt_sentence,
            'warm rim light,\nsoft dust motes,\n1.2::lace collar trim ::,',
        )
        txt_block = build_vlm_only_copy_text(entries[:3], cfg, 'phrases', 1.0, 'block')
        self.assertEqual(txt_block, 'warm rim light, soft dust motes, 1.2::lace collar trim ::,')

        # 로컬 문법에서도 개별 오버라이드 정상 변환 + 1.0은 래핑 없음
        cfg['syntax_mode'] = 'local'
        w, ov = resolve_effective_vlm_weight(1.2, 1.0)
        self.assertEqual((w, ov), (1.2, True))
        self.assertEqual(
            build_vlm_only_copy_text(entries[:3], cfg, 'phrases', 1.0, 'weight'),
            'warm rim light, soft dust motes,\n(lace collar trim:1.2),',
        )

    def test_parse_prompt_tags_and_source_ai_compare(self):
        prompt = (
            '1.2::1girl::0.8::solo::, 1.2::score 9::, {[blue_ribbon], silver hair}, {{{{{masterpiece}}}}}, '
            '(white shirt, pleated skirt:1.15), hatsune miku \\(append\\), '
            'artist:wlop, @naga_u, ^_^, <o>_<o>, ._., @_@, ;), >_>, <_>, <_>, T_T, >:), '
            'artoria pendragon (alter swimsuit rider) (fate), '
            'best quality <lora:a:0.8> <lora:b:0.6>, // ignored comment\n'
        )
        src = parse_prompt_tags(prompt)
        names = [t.name for t in src]
        for expected in (
            '1girl', 'solo', 'score_9', 'blue_ribbon', 'silver_hair', 'masterpiece',
            'white_shirt', 'pleated_skirt', 'hatsune_miku_(append)', 'wlop', 'naga_u',
            '^_^', '<o>_<o>', '._.', '@_@', ';)', '>_>', 'T_T', '>:)',
            'artoria_pendragon_(alter_swimsuit_rider)_(fate)', 'best_quality',
        ):
            self.assertIn(expected, names)
        self.assertFalse(any('lora:' in n for n in names))
        self.assertFalse(any('ignored' in n for n in names))
        # NAI/로컬 문법에서 artist 카테고리 접두사 보존, Anima는 @ 변환, 이모티콘 밑줄 보존
        self.assertEqual(format_single_tag('wlop', 'artist', 'nai', True), 'artist:wlop')
        self.assertEqual(format_single_tag('wlop', 'artist', 'anima', True), '@wlop')
        self.assertEqual(format_single_tag('>_>', 'general', 'nai', True), '>_>')
        self.assertEqual(format_single_tag('T_T', 'general', 'nai', True), 'T_T')
        self.assertEqual(format_single_tag('>:)', 'general', 'nai', True), '>:)')
        # 타 계정 미복호화 키 보호: https -> http 스킴 다운그레이드 및 포트 변경 구분
        self.assertNotEqual(
            vlm_url_origin('https://api.example.com/v1'),
            vlm_url_origin('http://api.example.com/v1'),
        )
        self.assertEqual(
            vlm_url_origin('https://api.example.com:443/v1'),
            vlm_url_origin('https://api.example.com/v1'),
        )
        self.assertNotEqual(
            vlm_url_origin('https://api.example.com:8443/v1'),
            vlm_url_origin('https://api.example.com/v1'),
        )

        ai = [
            TagItem('1girl', 'general', 0.99),
            TagItem('silver_hair', 'general', 0.95),
            TagItem('blue_eyes', 'general', 0.88),
        ]
        cmp = compare_source_and_ai_tags(src, ai)
        self.assertEqual({t.name for t in cmp['both']}, {'1girl', 'silver_hair'})
        self.assertIn('pleated_skirt', {t.name for t in cmp['source_only']})
        self.assertEqual({t.name for t in cmp['ai_only']}, {'blue_eyes'})
        self.assertTrue({'1girl', 'silver_hair', 'pleated_skirt', 'blue_eyes'}.issubset({t.name for t in cmp['union']}))

    def test_openai_prompt_json_word_400_does_not_poison_capability_cache(self):
        clear_provider_capability_cache()
        calls: list[dict] = []

        def fake_transport(url, method, headers, body, timeout):
            payload = json.loads(body.decode('utf-8'))
            calls.append(payload)
            if len(calls) == 1 and 'response_format' in payload:
                return HttpResponseData(
                    400,
                    json.dumps({'error': {'message': "'messages' must contain the word 'json' in some form, to use 'response_format' of type 'json_object'."}}),
                )
            return HttpResponseData(200, json.dumps({'choices': [{'message': {'content': '{"ok":true}'}}]}))

        call_vlm_multimodal(
            provider='openai',
            base_url='https://api.openai.com/v1',
            model='gpt-4o-mini',
            api_key='sk-test',
            system_prompt='sys',
            user_prompt='no keyword here',
            transport=fake_transport,
        )
        # 두 번째 정상 호출에서는 여전히 response_format이 전송되어야 함(캐시 오염 없음)
        call_vlm_multimodal(
            provider='openai',
            base_url='https://api.openai.com/v1',
            model='gpt-4o-mini',
            api_key='sk-test',
            system_prompt='Return JSON',
            user_prompt='valid json prompt',
            transport=fake_transport,
        )
        self.assertIn('response_format', calls[-1])


if __name__ == '__main__':
    unittest.main()
