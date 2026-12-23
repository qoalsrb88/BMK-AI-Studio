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

    # 3. 편집 탭 크롭 비율 필 그리드 <-> self.ratio 양방향 동기화
    w._ratio_pills['2:3'].click()
    app.processEvents()
    assert w.ratio.currentText() == '2:3' and w._ratio_pills['2:3'].isChecked()
    w.swap_crop_ratio()
    app.processEvents()
    assert w.ratio.currentText() == '3:2' and w._ratio_pills['3:2'].isChecked() and not w._ratio_pills['2:3'].isChecked()

    # 4. Space 퀵룩: 갤러리 <-> 큰 미리보기 토글 및 텍스트/크롭 비간섭 검증
    w.workspace_mode.setCurrentIndex(0)
    app.processEvents()
    assert w.active_workspace == 'browse'
    sel.select(w.library.proxy.index(0, 0), QItemSelectionModel.SelectionFlag.ClearAndSelect)
    w.library.setCurrentIndex(w.library.proxy.index(0, 0))
    w.library.setFocus()
    app.processEvents()
    QTest.keyClick(w.library, Qt.Key.Key_Space)
    app.processEvents()
    assert w.active_workspace == 'work'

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

    # 5. Ctrl+K 커맨드 팔레트 검색 및 즉시 실행
    dlg = CommandPaletteDialog(w)
    dlg.show()
    app.processEvents()
    dlg.search_input.setText('graphite')
    app.processEvents()
    assert dlg.command_list.count() >= 1
    assert dlg.execute_current() is True
    app.processEvents()
    assert w.appearance['theme'] == 'graphite'

    # 3종 테마 전환 후 구문 하이라이트 재실행 오류 없음 확인
    w.draft.setPlainText('// comment\n1.2::silver hair::, (cinematic:1.1), <lora:style:0.8>, {glow}')
    for theme in ('dark', 'light', 'graphite'):
        w.appearance['theme'] = theme
        w.apply_appearance()
        app.processEvents()
finally:
    w.close()
    app.processEvents()

print('PASS: FloatingBatchBar, quick filter pills, crop ratio pills, Space quick-look guards, Ctrl+K command palette, 3-theme prompt highlight')
