"""Ctrl+K 빠른 명령 팔레트 (Raycast / Linear 패턴 키보드 즉시 실행 다이얼로그)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from ..appearance import caption
from ..ui_helpers import fit_to_screen


@dataclass(frozen=True)
class CommandItem:
    id: str
    category: str
    title: str
    callback: Callable[[], object]
    shortcut: str = ''
    keywords: str = ''
    enabled: bool = True


def _set_theme(studio, theme_id: str) -> None:
    studio.appearance['theme'] = theme_id
    studio.store.state('appearance', studio.appearance)
    studio.apply_appearance()
    studio.show_toast(f'테마를 변경했습니다: {theme_id}')


def _toggle_canvas_bg(studio) -> None:
    cur = studio.appearance.get('canvas_bg', 'neutral')
    nxt = 'dark' if cur != 'dark' else 'neutral'
    studio.appearance['canvas_bg'] = nxt
    studio.store.state('appearance', studio.appearance)
    studio.apply_appearance(refresh_notes=False)
    studio.show_toast('미리보기 캔버스 매트를 전환했습니다: ' + ('다크 매트' if nxt == 'dark' else '중립 회색'))


def _jump_inspector_tab(studio, index: int) -> None:
    studio.main_tabs.setCurrentIndex(1)
    if not studio.inspector_toggle.isChecked():
        studio.inspector_toggle.setChecked(True)
    studio.tabs.setCurrentIndex(index)


def _run_in_library(studio, fn, *, inspector_tab: int | None = None) -> None:
    """라이브러리 탭이 활성일 때만 이미지 대상 명령을 실행합니다(타 탭 오작동·외부 전송 방지)."""
    if not hasattr(studio, 'main_tabs') or studio.main_tabs.currentIndex() != 1:
        studio.statusBar().showMessage('이미지 라이브러리 탭에서만 실행할 수 있는 명령입니다.', 4000)
        return
    if inspector_tab is not None:
        _jump_inspector_tab(studio, inspector_tab)
    fn()


def build_studio_commands(studio) -> list[CommandItem]:
    """현재 Studio 상태에 맞는 빠른 실행 명령 목록을 구성합니다."""
    in_library = hasattr(studio, 'main_tabs') and studio.main_tabs.currentIndex() == 1
    has_lib_image = in_library and (studio.current is not None)
    can_quick_export = has_lib_image and not getattr(studio, 'note_mode', False)
    sel_count = len(studio.library.selectionModel().selectedIndexes()) if (in_library and hasattr(studio, 'library')) else 0
    sync_on = hasattr(studio, 'note_sync_enabled') and studio.note_sync_enabled()

    items = [
        # 이미지 · 파일
        CommandItem('open-file', '파일', '이미지 추가…', studio.open_file, 'Ctrl+O', 'open image add 열기 불러오기'),
        CommandItem('open-folder', '파일', '폴더 추가…', studio.open_folder, '', 'folder add directory 디렉토리'),
        CommandItem('paste-image', '파일', '클립보드 이미지 붙여넣기', studio.paste, 'Ctrl+Shift+V', 'paste clipboard'),
        CommandItem('quick-look', '보기', '퀵룩 토글 (갤러리 ↔ 큰 미리보기)', studio.toggle_quick_look, 'Space', 'quicklook preview gallery 미리보기', enabled=bool(in_library and (has_lib_image or sel_count > 0))),
        CommandItem('quick-export', '내보내기', '빠른 내보내기 (기본 형식 즉시 저장)', studio.quick_export_shortcut, 'Ctrl+Shift+E', 'export save 저장', enabled=can_quick_export),
        CommandItem('export-as', '내보내기', '작업본 다른 이름으로 내보내기…', lambda: _run_in_library(studio, studio.export_image), '', 'export dialog 저장', enabled=has_lib_image),
        CommandItem('compare-ab', '보기', 'A/B 나란히 비교', lambda: _run_in_library(studio, studio.compare_selection), '', 'compare diff 비교', enabled=bool(in_library and (sel_count == 2 or (getattr(studio, 'compare_path', None) and has_lib_image)))),
        # 화면 · 이동
        CommandItem('tab-disk', '이동', '파일 탐색 탭으로 이동', lambda: studio.main_tabs.setCurrentIndex(0), 'Ctrl+1', 'disk explorer browser'),
        CommandItem('tab-library', '이동', '이미지 라이브러리 탭으로 이동', lambda: studio.main_tabs.setCurrentIndex(1), 'Ctrl+2', 'library gallery'),
        CommandItem('tab-notes', '이동', '노트 탭으로 이동', lambda: studio.main_tabs.setCurrentIndex(2), 'Ctrl+3', 'notes prompt'),
        CommandItem('toggle-sidebar', '보기', '좌측 필터 사이드바 표시 / 숨기기', lambda: (studio.main_tabs.setCurrentIndex(1), studio.sidebar_toggle.toggle()), 'Ctrl+B', 'sidebar filter left'),
        CommandItem('toggle-inspector', '보기', '우측 인스펙터 패널 표시 / 숨기기', lambda: (studio.main_tabs.setCurrentIndex(1), studio.inspector_toggle.toggle()), 'Ctrl+I', 'inspector right panel'),
        CommandItem('insp-original', '인스펙터', '원본 탭 열기', lambda: _jump_inspector_tab(studio, 0), '', 'original metadata'),
        CommandItem('insp-work', '인스펙터', '작업 프롬프트 탭 열기', lambda: _jump_inspector_tab(studio, 1), '', 'work prompt draft'),
        CommandItem('insp-tagging', '인스펙터', '태깅 & VLM 탭 열기', lambda: _jump_inspector_tab(studio, 2), '', 'tag wd vlm'),
        CommandItem('insp-edit', '인스펙터', '이미지 편집 탭 열기', lambda: _jump_inspector_tab(studio, 3), '', 'crop resize stitch tone'),
        CommandItem('insp-meta', '인스펙터', '메타정보 탭 열기', lambda: _jump_inspector_tab(studio, 4), '', 'info exif png'),
        # AI 태깅 · VLM
        CommandItem('run-wd-tag', 'AI 태깅', '현재 이미지 원본 태깅 (WD v3)', lambda: _run_in_library(studio, studio.run_tags, inspector_tab=2), '', 'wd tagger inference', enabled=has_lib_image),
        CommandItem('run-vlm', 'VLM 보강', '현재 이미지 V5 심층 보강 실행', lambda: _run_in_library(studio, studio.run_vlm, inspector_tab=2), '', 'v5 vlm enrich ai', enabled=has_lib_image),
        CommandItem('batch-wd-tag', 'AI 태깅', f'선택 이미지 일괄 태깅 ({sel_count}장)', lambda: _run_in_library(studio, studio.run_selected_tags), '', 'batch tag', enabled=sel_count > 0),
        CommandItem('batch-vlm', 'VLM 보강', f'선택 이미지 일괄 V5 보강 ({sel_count}장)', lambda: _run_in_library(studio, studio.run_selected_vlm), '', 'batch vlm v5', enabled=sel_count > 0),
        CommandItem('tag-queue', 'AI 태깅', '태깅 대기열 관리…', studio.open_queue, '', 'queue batch'),
        CommandItem('unload-tagger', 'AI 태깅', '태깅 모델 GPU/RAM 메모리 해제', studio.unload_tagger, '', 'vram memory free unload'),
        # 노트 · 프롬프트
        CommandItem('new-note', '노트', '새 프롬프트 노트 만들기', lambda: studio.from_notes_tab(studio.new_note), 'Ctrl+N', 'note create'),
        CommandItem('find-replace', '프롬프트', '본문 찾기 / 바꾸기 열기', lambda: studio.open_find_replace(True), 'Ctrl+H', 'find replace search'),
        CommandItem('prompt-snippets', '프롬프트', '프롬프트 조각 보관함 열기…', studio.prompt_snippets, '', 'snippets template'),
        CommandItem('note-sync-now', '노트', 'ComfyUI 노트 폴더 지금 동기화', lambda: studio.run_note_sync(manual=True), '', 'comfyui sync', enabled=sync_on),
        # 테마 · 외관
        CommandItem('theme-dark', '테마', '테마 전환: 다크 (Midnight Slate · 추천)', lambda: _set_theme(studio, 'dark'), '', 'dark midnight slate theme'),
        CommandItem('theme-graphite', '테마', '테마 전환: 중립 다크 (Neutral Graphite · 색보정용)', lambda: _set_theme(studio, 'graphite'), '', 'graphite neutral dark color'),
        CommandItem('theme-light', '테마', '테마 전환: 라이트 (Crisp Light)', lambda: _set_theme(studio, 'light'), '', 'light crisp theme'),
        CommandItem('toggle-canvas', '테마', '미리보기 캔버스 매트 전환 (중립 회색 ↔ 다크)', lambda: _toggle_canvas_bg(studio), '', 'canvas matte background'),
        # 통합 설정 허브 점프
        CommandItem('settings-all', '설정', '통합 설정 열기', lambda: studio.open_settings(), '', 'preferences settings config'),
        CommandItem('settings-appearance', '설정', '설정: 화면 · 테마 · 미리보기', lambda: studio.open_settings('appearance'), '', 'theme dpi font'),
        CommandItem('settings-tagging', '설정', '설정: AI 태깅 (WD v3 모델)', lambda: studio.open_settings('tagging'), '', 'wd model onnx'),
        CommandItem('settings-vlm', '설정', '설정: VLM 심층 보강 (API 키 · 모델)', lambda: studio.open_settings('vlm'), '', 'openai gemini claude ollama'),
        CommandItem('settings-export', '설정', '설정: 편집 · 내보내기 형식', lambda: studio.open_settings('export'), '', 'png webp jpeg quality'),
        CommandItem('settings-notes', '설정', '설정: 노트 · ComfyUI 폴더 동기화', lambda: studio.open_settings('notes'), '', 'sync comfyui tabs'),
        CommandItem('settings-data', '설정', '설정: 데이터 위치 · 캐시 · 업데이트', lambda: studio.open_settings('data'), '', 'cache update reset folder'),
        # 탐색 · 유지보수
        CommandItem('tool-timeline', '탐색', '날짜 / 월별 타임라인 필터…', studio.date_dialog, '', 'date timeline calendar'),
        CommandItem('tool-similar', '탐색', '시각적 유사 이미지 묶기…', studio.find_similar, '', 'similar phash duplicate'),
        CommandItem('tool-semantic', '탐색', '로컬 프롬프트 의미 검색…', studio.semantic_dialog, '', 'semantic vector search'),
        CommandItem('cleanup-cache', '유지보수', '캐시 · 임시 데이터 정리…', studio.cleanup_cache_dialog, '', 'cache clean vacuum'),
    ]
    return items


class CommandPaletteDialog(QDialog):
    """키보드 중심 빠른 명령 검색·실행 다이얼로그 (`Ctrl+K`)."""

    def __init__(self, studio, parent=None):
        super().__init__(parent or studio)
        self.studio = studio
        self.setObjectName('commandPalette')
        self.setWindowTitle('명령 팔레트 · Ctrl+K')
        self._all_commands = build_studio_commands(studio)
        self._filtered: list[CommandItem] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName('paletteSearch')
        self.search_input.setPlaceholderText('명령 검색… (예: 태깅, VLM, 다크 테마, 설정, 노트, 사이드바)')
        self.search_input.setAccessibleName('명령 팔레트 검색')
        self.search_input.installEventFilter(self)
        layout.addWidget(self.search_input)

        self.command_list = QListWidget()
        self.command_list.setObjectName('paletteList')
        self.command_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.command_list.itemActivated.connect(lambda _item: self.execute_current())
        self.command_list.itemClicked.connect(lambda _item: self.execute_current())
        layout.addWidget(self.command_list, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        self.count_label = caption('', 'micro')
        hint = caption('↑/↓ 이동 · Enter 실행 · Esc 닫기', 'micro')
        footer.addWidget(self.count_label)
        footer.addStretch(1)
        footer.addWidget(hint)
        layout.addLayout(footer)

        self.search_input.textChanged.connect(self._apply_filter)
        self._apply_filter('')
        fit_to_screen(self, 560, 440, margin_y=80)
        self.search_input.setFocus()

    def _matches(self, cmd: CommandItem, terms: list[str]) -> bool:
        if not terms:
            return True
        hay = f'{cmd.category} {cmd.title} {cmd.shortcut} {cmd.keywords}'.casefold()
        return all(term in hay for term in terms)

    def _apply_filter(self, query: str) -> None:
        terms = (query or '').casefold().split()
        matched = [c for c in self._all_commands if self._matches(c, terms)]
        # 실행 가능한 항목을 먼저 보여주고 비활성 항목은 뒤로 정렬
        matched.sort(key=lambda c: (not c.enabled,))
        self._filtered = matched
        self.command_list.clear()
        for cmd in matched:
            shortcut_part = f'   [{cmd.shortcut}]' if cmd.shortcut else ''
            text = f'[{cmd.category}]  {cmd.title}{shortcut_part}'
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, cmd.id)
            if not cmd.enabled:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.command_list.addItem(item)
        # 첫 번째 활성 항목을 자동 선택
        first_enabled = next((i for i, c in enumerate(matched) if c.enabled), -1)
        if first_enabled >= 0:
            self.command_list.setCurrentRow(first_enabled)
        self.count_label.setText(f'{len(matched)}개 명령' if matched else '일치하는 명령 없음')

    def _move_selection(self, delta: int) -> None:
        count = self.command_list.count()
        if count <= 0:
            return
        cur = self.command_list.currentRow()
        start = cur if cur >= 0 else (0 if delta > 0 else count - 1)
        for step in range(1, count + 1):
            nxt = (start + delta * step) % count
            if self._filtered[nxt].enabled:
                self.command_list.setCurrentRow(nxt)
                return

    def execute_current(self) -> bool:
        row = self.command_list.currentRow()
        if row < 0 or row >= len(self._filtered):
            return False
        cmd = self._filtered[row]
        if not cmd.enabled:
            return False
        self.accept()
        cmd.callback()
        return True

    def eventFilter(self, watched, event) -> bool:
        if watched is self.search_input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                self._move_selection(1)
                return True
            if key == Qt.Key.Key_Up:
                self._move_selection(-1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.execute_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(watched, event)
