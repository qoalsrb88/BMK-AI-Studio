"""Qt 오프스크린 스모크 테스트: 시맨틱 태그 프리셋/칩/문법 전환 + VLM 단일·일괄·폴백·노트 연동."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from bmk_studio.app import Studio, configure_app
from bmk_studio.tagging_ui import VlmSettingsDialog
from bmk_studio.vlm import VlmError
from bmk_studio.vlm_secrets import save_vlm_secrets


def pump(app: QApplication, predicate, timeout_ms: int = 8000):
    import time
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    app.processEvents()
    return predicate()


def main() -> int:
    app = QApplication.instance() or QApplication([])
    configure_app(app)

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        data_root = base / 'data'
        img1 = base / 'girl_01.png'
        img2 = base / 'girl_02.png'
        Image.new('RGB', (512, 768), (40, 80, 120)).save(img1)
        Image.new('RGB', (512, 512), (120, 60, 40)).save(img2)

        w = Studio(root=data_root)
        try:
            w.show()
            app.processEvents()

            # 1. 이미지 로드 및 합성 WD 점수 주입 -> 프리셋/문법/칩/예외포함 검증
            assert w.load(img1)
            w.scores = {
                'device': 'cpu',
                'model': 'wd-test',
                'precision': 'fp32',
                'scores': [
                    {'tag': '1girl', 'category': 0, 'score': 0.99},
                    {'tag': 'long_hair', 'category': 0, 'score': 0.96},
                    {'tag': 'pleated_skirt', 'category': 0, 'score': 0.89},
                    {'tag': 'hatsune_miku_(append)', 'category': 4, 'score': 0.91},
                    {'tag': '^_^', 'category': 0, 'score': 0.80},
                    {'tag': 'general', 'category': 9, 'score': 0.98},
                ],
            }
            w.render_tags()
            assert w.tag_list.count() >= 4
            assert '^_^' in w.tag_preview.toPlainText()

            # 문법 전환: 로컬 \( \)
            w.syntax_combo.setCurrentIndex(w.syntax_combo.findData('local'))
            app.processEvents()
            assert r'hatsune miku \(append\)' in w.tag_preview.toPlainText()

            # 칩 개별 토글 OFF -> 미리보기에서 즉시 제외
            w._toggle_tag_chip('long_hair')
            assert 'long hair' not in w.tag_preview.toPlainText()
            w._reset_tag_toggles()
            assert 'long hair' in w.tag_preview.toPlainText()

            # 영구 블랙리스트 추가
            w._add_tag_to_blacklist('pleated_skirt')
            assert 'pleated skirt' not in w.tag_preview.toPlainText()

            # 2. VLM 설정 대화상자: 비활성 백엔드 URL에 ?key=... 포함 시 저장 차단 확인 후 정상 저장
            dlg = VlmSettingsDialog(w)
            dlg.provider_combo.setCurrentIndex(dlg.provider_combo.findData('gemini'))
            dlg.base_url_edit.setText('https://generativelanguage.googleapis.com/v1beta?key=LEAK')
            dlg.provider_combo.setCurrentIndex(dlg.provider_combo.findData('ollama'))
            dlg.model_edit.setText('gemma4:26b')
            with patch('bmk_studio.tagging_ui.QMessageBox.warning') as warn_mock:
                dlg._save_and_accept()
                assert warn_mock.called
            assert w.vlm_settings['active_provider'] != 'ollama'

            dlg.provider_combo.setCurrentIndex(dlg.provider_combo.findData('gemini'))
            dlg.base_url_edit.setText('https://generativelanguage.googleapis.com/v1beta')
            dlg.api_key_edit.setText('test-gemini-key-xyz')
            dlg._save_and_accept()
            assert w.vlm_settings['active_provider'] == 'gemini'
            assert w.vlm_settings['profiles']['ollama']['model'] == 'gemma4:26b'

            # 3. 클라우드 VLM 거절(refusal) -> 로컬 폴백 배너 노출 검증
            def fake_refusal(**kwargs):
                raise VlmError('refusal', 'blocked by safety filter', provider=kwargs.get('provider_override') or 'gemini')

            with patch('bmk_studio.vlm_batch.enrich_image_with_vlm', side_effect=fake_refusal):
                w.run_vlm()
                assert pump(app, lambda: not w.vlm_busy)
            assert not w.vlm_refusal_banner.isHidden()
            assert w.vlm_fallback_btn.property('fallback_provider') == 'ollama'

            # 4. 로컬 폴백 재시도 -> 성공 + VLM 카드·가중치 슬라이더·캐시 복원 검증
            call_count = [0]

            def fake_ok(**kwargs):
                call_count[0] += 1
                return {
                    'items': [
                        {'id': 'vlm-0-a1', 'category': 'lighting', 'text': 'warm rim lighting along hair strands', 'ko': '머리카락을 따라 흐르는 따뜻한 역광'},
                        {'id': 'vlm-1-b2', 'category': 'outfit', 'text': 'delicate lace collar trim', 'ko': '섬세한 레이스 칼라 장식'},
                    ],
                    'provider': kwargs.get('provider_override') or 'ollama',
                    'model': 'gemma4:26b',
                    'style': 'phrases',
                    'depth': 'standard',
                    'extraction_preset': kwargs.get('extraction_preset', 'raw-all'),
                    'include_design_props': False,
                    'source_scope': kwargs.get('source_scope', 'source'),
                    'elapsed_ms': 420,
                    'from_cache': False,
                }

            with patch('bmk_studio.vlm_batch.enrich_image_with_vlm', side_effect=fake_ok):
                w._retry_vlm_with_local_fallback()
                assert pump(app, lambda: not w.vlm_busy)
            assert call_count[0] == 1
            assert not w.vlm_card.isHidden()
            assert 'warm rim lighting along hair strands' in w.tag_preview.toPlainText()

            # 가중치 슬라이더(0.7) -> 로컬 문법 (…:0.7) 자동 적용
            w.vlm_weight_slider.setValue(7)
            app.processEvents()
            assert ':0.7)' in w.vlm_only_text()

            # 개별 문장 가중치 드로어(1.2 오버라이드) + 줄바꿈 3단 순환 + HTML 렌더링 줄바꿈 일치 검증
            w._open_vlm_item_drawer('vlm-0-a1')
            assert not w.vlm_item_weight_drawer.isHidden()
            w._apply_vlm_item_preset(1.2)
            app.processEvents()
            assert ':1.2)' in w.vlm_only_text() and ':0.7)' in w.vlm_only_text()
            assert '\n' in w.vlm_only_text()
            # RichPromptPreview 실제 렌더 문서에도 줄바꿈이 그대로 보존되어야 함
            rendered_doc = w.tag_preview.document().toPlainText()
            assert ':1.2)' in rendered_doc and '\n' in rendered_doc
            # 줄바꿈: weight -> sentence -> block (한 줄 붙임)
            w._cycle_vlm_line_break_mode()
            assert w.vlm_settings['line_break_mode'] == 'sentence'
            assert '\n' in w.tag_preview.document().toPlainText()
            # 카테고리 줄바꿈 OFF 시 미리보기 VLM도 block 강제 규칙과 일치해야 함
            w.line_break_check.setChecked(False)
            app.processEvents()
            assert w.tag_preview.document().toPlainText() == w.combined_tag_prompt_text()
            w.line_break_check.setChecked(True)
            app.processEvents()
            w._cycle_vlm_line_break_mode()
            assert w.vlm_settings['line_break_mode'] == 'block'
            assert '\n' not in w.vlm_only_text()
            w._cycle_vlm_line_break_mode()
            assert w.vlm_settings['line_break_mode'] == 'weight'
            w._reset_vlm_item_weights()
            assert not w.vlm_item_weights

            # 하단 영↔한 호버 대조 바 동작 + 원본(NAI V4 캐릭터 긍정 캡션 포함, 네거티브 제외) ↔ AI 비교 검증
            w._set_hover_compare_text('[조명] warm rim lighting ↔ 따뜻한 역광')
            assert '따뜻한 역광' in w.tag_hover_label.text()
            w._set_hover_compare_text(None)
            w.info = {
                'positive': '1girl, long hair, blue eyes',
                'characters': [
                    {'field': 'v4_prompt', 'characters': [{'char_caption': 'silver ribbon'}, 'golden brooch']},
                    {'field': 'v4_negative_prompt', 'characters': [{'char_caption': 'bad_neg_tag'}]},
                ],
            }
            w.render_tags()
            assert not w.tag_compare_seg.isHidden()
            w._on_tag_compare_mode_changed('source_only')
            assert 'blue eyes' in w.tag_preview.toPlainText()
            assert 'silver ribbon' in w.tag_preview.toPlainText()
            assert 'golden brooch' in w.tag_preview.toPlainText()
            assert 'bad neg tag' not in w.tag_preview.toPlainText()
            # 비교 보기 모드('source_only')라도 추정 태그(tag_text(False))와 VLM 앵커는 순수 AI 기준 유지
            assert 'blue eyes' not in w.tag_text(False)
            assert 'blue_eyes' not in w._current_anchor_tags_for_vlm()
            w._on_tag_compare_mode_changed('ai')

            # 모든 AI 칩을 껐을 때 VLM 앵커가 전체 AI 태그로 되돌아가지 않고 빈 리스트 유지
            prev_disabled = set(w.disabled_tag_names)
            for tag_item in (w._last_ai_partition or {}).get('selected') or ():
                w.disabled_tag_names.add(tag_item.name)
            w.render_tags()
            assert w._current_anchor_tags_for_vlm() == []
            w.disabled_tag_names = prev_disabled
            w.render_tags()

            # VLM 칩 개별 토글
            w._toggle_vlm_chip('vlm-0-a1')
            assert 'warm rim lighting' not in w.vlm_only_text()
            assert 'delicate lace collar trim' in w.vlm_only_text()

            # 이미지 전환 후 복귀 -> SQLite에서 VLM 결과 자동 복원
            assert w.load(img2)
            assert w.vlm_result is None
            assert w.load(img1)
            assert w.vlm_result is not None and len(w.vlm_result['items']) == 2

            # 5. 일괄 VLM 보강 (로컬 ollama로 2장 실행 + 실행 중 다른 이미지 클릭 전환 시 취소되지 않고, img1은 캐시 히트 검증)
            w.vlm_settings['active_provider'] = 'ollama'
            w.store.state('vlm_settings', w.vlm_settings)
            w.add_paths([img1, img2], open_first=False)
            assert pump(app, lambda: w.index_job is None)

            # 현재 열린 이미지(img1)에 WD 점수 + 칩 개별 토글 OFF 상태에서 단일 보강 -> 일괄 실행 시 캐시 히트 검증
            assert w.load(img1)
            w.scores = {
                'device': 'cpu',
                'model': 'wd-test',
                'precision': 'fp32',
                'scores': [
                    {'tag': '1girl', 'category': 0, 'score': 0.99},
                    {'tag': 'long_hair', 'category': 0, 'score': 0.95},
                ],
            }
            w.render_tags()
            w._toggle_tag_chip('long_hair')
            before_single = call_count[0]
            with patch('bmk_studio.vlm_batch.enrich_image_with_vlm', side_effect=fake_ok):
                w.run_vlm()
                assert pump(app, lambda: not w.vlm_busy)
            after_single = call_count[0]
            assert after_single == before_single + 1

            def slow_ok(**kwargs):
                import time
                time.sleep(0.15)
                return fake_ok(**kwargs)

            with patch.object(w, '_selected_library_paths', return_value=[str(img1), str(img2)]), \
                    patch('bmk_studio.vlm_batch.enrich_image_with_vlm', side_effect=slow_ok):
                w.run_selected_vlm()
                # 일괄 VLM 진행 중 다른 이미지로 화면 전환해도 일괄 작업이 중단되지 않아야 함
                assert w.load(img2)
                assert pump(app, lambda: not w.vlm_busy)
            assert call_count[0] == after_single + 1, f'expected 1 new call (img1 cache hit), got {call_count[0] - after_single}'
            assert w.store.saved_vlm_run(img2, 'source', f'{os.stat(img2).st_mtime_ns}:{os.stat(img2).st_size}') is not None

            # 6. 노트 저장 다이얼로그에 'VLM 보강' 섹션 노출 확인
            captured_sections = []
            def fake_transfer(owner, source, sections):
                captured_sections.extend(sections)
                class _Dummy(QDialog):
                    def exec(self): return QDialog.DialogCode.Rejected
                return _Dummy(owner)
            with patch('bmk_studio.note_transfer.NoteTransferDialog', side_effect=fake_transfer):
                w.save_image_to_note()
            assert any(label == 'VLM 보강' for label, _, _, _ in captured_sections)
        finally:
            w.close()
            pump(app, lambda: not w.jobs)
            w.deleteLater()
            app.processEvents()

    print('smoke_vlm_tagging PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
