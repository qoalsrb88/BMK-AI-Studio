"""Phase 3~5 UI/UX 대개편 회귀 스모크 (플로팅 바 · 빠른 필터 · 비율 필 · Space 퀵룩 · Ctrl+K 팔레트)."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bmk_studio.app import Studio, configure_app
from bmk_studio.ui.command_palette import CommandPaletteDialog


app = QApplication([])
configure_app(app)
root = Path(tempfile.mkdtemp(prefix='bmk-ui-redesign-')).resolve()
imgs = []
for idx, (size, color) in enumerate([((320, 480), '#3b82f6'), ((480, 320), '#10b981'), ((320, 320), '#a855f7')], start=1):
    p = root / f'sample_{idx}.png'
    Image.new('RGB', size, color).save(p)
    imgs.append(p)

w = Studio(root / 'data')
try:
    w.show()
    w.add_paths(imgs)
    deadline = time.monotonic() + 15
    while w.jobs and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert not w.jobs and w.library.count() == 3

    # 1. FloatingBatchBar: 1장 숨김 -> 2장 표시(A/B 비교 활성) -> 3장 표시(A/B 비교 숨김) -> 해제 시 숨김
    assert not w.floating_batch_bar.isVisible()
    sel = w.library.selectionModel()
    sel.clear()
    sel.select(w.library.proxy.index(0, 0), QItemSelectionModel.SelectionFlag.Select)
    app.processEvents()
    assert not w.floating_batch_bar.isVisible()

    sel.select(w.library.proxy.index(1, 0), QItemSelectionModel.SelectionFlag.Select)
    app.processEvents()
    assert w.floating_batch_bar.isVisible()
    assert '2장 선택' in w.floating_batch_bar.count_label.text()
    assert w.floating_batch_bar.compare_btn.isVisible()

    sel.select(w.library.proxy.index(2, 0), QItemSelectionModel.SelectionFlag.Select)
    app.processEvents()
    assert w.floating_batch_bar.isVisible()
    assert '3장 선택' in w.floating_batch_bar.count_label.text()
    assert not w.floating_batch_bar.compare_btn.isVisible()

    w.floating_batch_bar.clear_btn.click()
    app.processEvents()
    assert not w.floating_batch_bar.isVisible()

    # 2. 좌측 1클릭 빠른 필터 필 <-> 상세 필터 양방향 동기화
    w._quick_fav_pill.click()
    app.processEvents()
    assert w.favorite_filter.isChecked()
    w.favorite_filter.setChecked(False)
    app.processEvents()
    assert not w._quick_fav_pill.isChecked()

    w._quick_portrait_pill.click()
    app.processEvents()
    assert w.aspect_filter.currentData() == 'portrait'
    assert not w._quick_landscape_pill.isChecked()
    w._quick_landscape_pill.click()
    app.processEvents()
    assert w.aspect_filter.currentData() == 'landscape'
    assert not w._quick_portrait_pill.isChecked()
    w.clear_browser_filters()
    app.processEvents()
    assert w.aspect_filter.currentData() == '' and not w._quick_landscape_pill.isChecked()

    # 3. 편집 탭 크롭 비율 필 그리드 <-> self.ratio 양방향 동기화 + 재클릭 유지
    w._ratio_pills['2:3'].click()
    app.processEvents()
    assert w.ratio.currentText() == '2:3' and w._ratio_pills['2:3'].isChecked()
    w._ratio_pills['2:3'].click()
    app.processEvents()
    assert w.ratio.currentText() == '2:3' and w._ratio_pills['2:3'].isChecked()
    w.swap_crop_ratio()
    app.processEvents()
    assert w.ratio.currentText() == '3:2' and w._ratio_pills['3:2'].isChecked() and not w._ratio_pills['2:3'].isChecked()

    # 4. 좌/우 사이드바 토글 숨김 -> 화면 전환 -> 재표시 시 0폭 고착 방지
    w.workspace_mode.setCurrentIndex(0)
    app.processEvents()
    w.sidebar_toggle.setChecked(False)
    app.processEvents()
    assert not w.sidebar.isVisible()
    w.workspace_mode.setCurrentIndex(1)
    app.processEvents()
    w.workspace_mode.setCurrentIndex(0)
    app.processEvents()
    w.sidebar_toggle.setChecked(True)
    app.processEvents()
    assert w.sidebar.isVisible() and w.main_splitter.sizes()[0] > 0
    assert all(n > 0 for n in w.workspace_sizes.get('browse', [1, 1, 1]))

    # 5. Space 퀵룩: 다중 선택 시 현재 인덱스 우선, load() 실패 시 미전환, 텍스트/크롭 비간섭
    w.workspace_mode.setCurrentIndex(0)
    app.processEvents()
    assert w.active_workspace == 'browse'
    idx0 = w.library.proxy.index(0, 0)
    idx1 = w.library.proxy.index(1, 0)
    p0 = idx0.data(Qt.ItemDataRole.UserRole)
    p1 = idx1.data(Qt.ItemDataRole.UserRole)
    w.load(p0)
    sel.clear()
    sel.select(idx0, QItemSelectionModel.SelectionFlag.Select)
    sel.select(idx1, QItemSelectionModel.SelectionFlag.Select)
    w.library.setCurrentIndex(idx1)
    w.library.setFocus()
    app.processEvents()
    QTest.keyClick(w.library, Qt.Key.Key_Space)
    app.processEvents()
    assert w.active_workspace == 'work' and str(w.path) == p1

    # 텍스트 입력 포커스 중에는 Space 퀵룩 비간섭
    w.search.setFocus()
    app.processEvents()
    assert w.toggle_quick_look() is False
    assert w.active_workspace == 'work'

    # 크롭 모드 중에는 Space 퀵룩 비간섭 (Space+드래그 패닝 보호)
    w.crop_toggle.setChecked(True)
    w.viewer.setFocus()
    app.processEvents()
    assert w.toggle_quick_look() is False
    assert w.active_workspace == 'work'
    w.crop_toggle.setChecked(False)

    # 큰 미리보기에서 Space로 갤러리 복귀
    w.viewer.setFocus()
    app.processEvents()
    QTest.keyClick(w.viewer, Qt.Key.Key_Space)
    app.processEvents()
    assert w.active_workspace == 'browse'

    # load()가 False를 반환하면 이전 이미지로 큰 미리보기에 진입하지 않음
    orig_load = w.load
    try:
        sel.select(idx0, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        w.library.setCurrentIndex(idx0)
        w.load = lambda *_a, **_kw: False
        assert w.toggle_quick_look() is False
        assert w.active_workspace == 'browse'
    finally:
        w.load = orig_load

    # 6. Ctrl+K 커맨드 팔레트: 파일 탐색 탭에서는 라이브러리 VLM/내보내기 비활성, 라이브러리 탭에서는 정상 검색·실행
    w.main_tabs.setCurrentIndex(0)
    app.processEvents()
    dlg_disk = CommandPaletteDialog(w)
    disk_cmds = {c.id: c for c in dlg_disk._all_commands}
    assert not disk_cmds['run-vlm'].enabled and not disk_cmds['quick-export'].enabled and not disk_cmds['run-wd-tag'].enabled
    dlg_disk.close()

    w.main_tabs.setCurrentIndex(1)
    app.processEvents()
    dlg = CommandPaletteDialog(w)
    dlg.show()
    app.processEvents()
    dlg.search_input.setText('graphite')
    app.processEvents()
    assert dlg.command_list.count() >= 1
    assert dlg.execute_current() is True
    app.processEvents()
    assert w.appearance['theme'] == 'graphite'

    # 7. SettingsHubDialog: 미복호화 DPAPI 키 보존, 원격 Custom 안내, VLM 가중치 변경 시 프리뷰(document) 즉시 갱신
    import json as _json
    from bmk_studio.ui.settings_hub import SettingsHubDialog
    from bmk_studio.vlm_secrets import secrets_path

    sec_file = secrets_path(w.store.root)
    sec_file.write_text(
        _json.dumps({'schema': 1, 'keys': {'openai': {'enc': 'dpapi', 'data': 'INVALID_OTHER_USER_BLOB=='}}}, ensure_ascii=False),
        encoding='utf-8',
    )
    w.vlm_result = {
        'provider': 'gemini',
        'model': 'gemini-2.5-flash',
        'style': 'phrases',
        'depth': 'standard',
        'elapsed_ms': 300,
        'items': [{'id': 'v1', 'category': 'lighting', 'text': 'soft rim light'}],
    }
    w.render_tags()
    hub = SettingsHubDialog(w, initial_tab='vlm')
    hub.show()
    app.processEvents()
    # Custom에 원격 HTTPS 입력 시 로컬 실행 문구가 아닌 원격 전송 안내 표시
    hub.vlm_provider_combo.setCurrentIndex(hub.vlm_provider_combo.findData('custom'))
    hub.vlm_base_url_edit.setText('https://api.example.com/v1')
    app.processEvents()
    assert '원격' in hub.vlm_fallback_hint.text()
    hub.vlm_base_url_edit.setText('http://127.0.0.1:8080/v1')
    app.processEvents()
    assert '로컬' in hub.vlm_fallback_hint.text()
    # 가중치 + gemini 키를 함께 변경해 저장 -> merge_providers가 미복호화 openai DPAPI 원문을 보존 + tag_preview 렌더링 즉시 반영
    hub.vlm_provider_combo.setCurrentIndex(hub.vlm_provider_combo.findData('gemini'))
    hub.vlm_api_key_edit.setText('AIzaSyTestKeyForMergeCheck1234567890')
    hub.vlm_weight_slider.set_value(1.4, emit=True)
    assert hub._save_vlm_changes() is True
    hub.close()
    raw_after = _json.loads(sec_file.read_text(encoding='utf-8'))
    assert raw_after['keys']['openai']['data'] == 'INVALID_OTHER_USER_BLOB=='
    assert 'gemini' in raw_after['keys']
    assert '1.4::soft rim light' in w.tag_preview.document().toPlainText()
    assert w.tag_preview.toPlainText() == w.tag_preview.document().toPlainText()

    # 로컬 Ollama 설정이 있어도 Custom 원격 HTTPS 입력 시 원격 전송 안내와 로컬 폴백 안내가 함께 표시됨
    hub2 = SettingsHubDialog(w, initial_tab='vlm')
    hub2.vlm_provider_combo.setCurrentIndex(hub2.vlm_provider_combo.findData('ollama'))
    hub2.vlm_model_edit.setText('qwen2.5vl:7b')
    hub2.vlm_provider_combo.setCurrentIndex(hub2.vlm_provider_combo.findData('custom'))
    hub2.vlm_base_url_edit.setText('https://remote.example.com/v1')
    app.processEvents()
    assert '원격' in hub2.vlm_fallback_hint.text() and '로컬 폴백' in hub2.vlm_fallback_hint.text()
    hub2.close()

    # 손상된 비밀 파일에 merge_providers 저장 시 기존 파일을 덮어쓰지 않고 예외로 중단
    from bmk_studio.vlm_secrets import save_vlm_secrets
    corrupted_root = root / 'corrupted-secrets-test'
    corrupted_root.mkdir(parents=True, exist_ok=True)
    corrupted_file = secrets_path(corrupted_root)
    corrupted_file.write_text('{broken-json', encoding='utf-8')
    failed_merge = False
    try:
        save_vlm_secrets(corrupted_root, {'gemini': 'AIzaSyTestKey1234567890'}, merge_providers={'gemini'})
    except RuntimeError:
        failed_merge = True
    assert failed_merge and corrupted_file.read_text(encoding='utf-8') == '{broken-json'

    # 3종 테마 전환 후 구문 하이라이트 재실행 오류 없음 확인
    w.draft.setPlainText('// comment\n1.2::silver hair::, (cinematic:1.1), <lora:style:0.8>, {glow}')
    for theme in ('dark', 'light', 'graphite'):
        w.appearance['theme'] = theme
        w.apply_appearance()
        app.processEvents()

    # 8. DirectWrite 안티앨리어싱·기본 14px·13~16px 설정 전환·★ 즐겨찾기 필 정렬 일관성 검증
    from PySide6.QtGui import QFont
    from bmk_studio.appearance import font_size as current_font_size
    assert current_font_size() == 14
    assert app.font().hintingPreference() == QFont.HintingPreference.PreferNoHinting
    assert bool(app.font().styleStrategy() & QFont.StyleStrategy.PreferAntialias)
    assert 'font-size: 11px' not in app.styleSheet()
    assert abs(w._quick_fav_pill.sizeHint().height() - w._quick_tagged_pill.sizeHint().height()) <= 2

    hub_font = SettingsHubDialog(w, initial_tab='display')
    hub_font.font_size_combo.setCurrentIndex(hub_font.font_size_combo.findData(16))
    hub_font._accept_all()
    app.processEvents()
    assert w.appearance['font_size'] == 16 and current_font_size() == 16 and app.font().pixelSize() == 16
    assert 'font-size: 16px;' in app.styleSheet()
    w.appearance['font_size'] = 14
    w.apply_appearance()
    app.processEvents()
    assert current_font_size() == 14

    # 9. 공용 레이아웃·여백·정렬 마감 회귀 검증 (keepGrid · Flow 수직 중앙 정렬 · bar() 정렬 · 노트 탭 세로 균형)
    for seg in (w.preset_seg, w.syntax_seg, w.lang_seg):
        m = seg.layout().contentsMargins()
        assert (m.left(), m.top(), m.right(), m.bottom()) == (3, 3, 3, 3)
        assert seg.layout().spacing() == 2
    bm = w.disk_browser.breadcrumbs.layout().contentsMargins()
    assert (bm.left(), bm.top(), bm.right(), bm.bottom()) == (2, 0, 2, 0)
    assert w.disk_browser.breadcrumbs.layout().spacing() == 2
    assert w.general_slider.layout().spacing() == 6
    tm = w.toast.layout().contentsMargins()
    assert (tm.left(), tm.top(), tm.right(), tm.bottom()) == (12, 8, 10, 8)
    assert 'padding: 0px;' in app.styleSheet()

    # Flow 2패스 수직 중앙 정렬 + 선택 복원 우측 정렬 확인
    w.resize(1500, 960)
    w.main_tabs.setCurrentIndex(1)
    w.tabs.setCurrentIndex(2)
    w.preset_combo.setCurrentIndex(w.preset_combo.findData('character-design'))
    app.processEvents()
    w.options_flow.arrange()
    app.processEvents()
    seg_geo = w.syntax_seg.geometry()
    chk_geo = w.design_props_check.geometry()
    if seg_geo.top() <= chk_geo.bottom() and chk_geo.top() <= seg_geo.bottom():
        seg_cy = seg_geo.top() + seg_geo.height() / 2.0
        chk_cy = chk_geo.top() + chk_geo.height() / 2.0
        assert abs(seg_cy - chk_cy) <= 2.0, f'Flow vertical center mismatch: {seg_cy} vs {chk_cy}'

    # 노트 탭 1500x960에서 LoRA + 비활성 LoRA가 열린 상태에서도 하단 메모·노트 저장 바가 스크롤 없이 노출
    lora_nid = w.store.save_note(
        '레이아웃 균형 확인',
        {
            'prompt': 'masterpiece, 1girl, silver hair, moonlight',
            'negative': 'lowres, bad anatomy',
            'notes': '세로 균형 회귀 검증용 메모',
            'loras': [
                {'name': 'styles/knight_v2.safetensors', 'strength': 0.85, 'enabled': True},
                {'name': 'experimental/old.safetensors', 'strength': 0.4, 'enabled': False},
            ],
        },
        category='캐릭터/의상',
    )
    w.main_tabs.setCurrentIndex(2)
    w.open_note_id(lora_nid)
    app.processEvents()
    assert not w.note_editor_host.hasHeightForWidth()
    assert w.memo.maximumHeight() > 10000
    vp_h = w.note_editor_scroll.viewport().height()
    assert w.note_editor_host.height() <= vp_h, f'note_editor_host ({w.note_editor_host.height()}) > viewport ({vp_h})'
    save_bottom = w.note_save_button.mapTo(w.note_editor_scroll.viewport(), w.note_save_button.rect().bottomLeft()).y()
    assert save_bottom <= vp_h, f'note_save_button bottom ({save_bottom}) clipped below viewport ({vp_h})'
finally:
    w.close()
    app.processEvents()

print('PASS: FloatingBatchBar, quick filter pills, crop ratio pills, Space quick-look guards, Ctrl+K command palette, 3-theme prompt highlight, layout polish')
