"""통합 설정 허브 — 좌측 카테고리 레일(상태 점) + 우측 2열 카드형 폼 (전역 · WD v3 · VLM · 편집 · 노트 · 데이터)."""
from __future__ import annotations

import copy
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import data_location
from ..appearance import CANVAS, CANVAS_DARK, FONT_SIZE_CHOICES, FONT_SIZE_DEFAULT, THEME_LABELS, caption, normalize_font_size, on_grid
from ..tag_format import normalize_vlm_weight
from ..ui_helpers import button, fit_to_screen
from ..vlm import (
    VLM_PROVIDER_METAS,
    VLM_PROVIDER_ORDER,
    VLM_PROVIDER_SET,
    VlmError,
    find_configured_local_fallback_provider,
    is_insecure_remote_http_url,
    is_loopback_url,
    is_provider_configured,
    merge_vlm_settings,
    normalize_vlm_base_url,
    validate_vlm_api_key_format,
)
from ..vlm_secrets import list_undecryptable_providers, load_vlm_secrets, save_vlm_secrets, secrets_path
from ..workspace import bar
from .widgets import CardFrame, SliderField, StatusPill

TAB_KEYS = ('display', 'tagging', 'vlm', 'export', 'notes', 'data')


def _note(text: str) -> QLabel:
    lbl = caption(text, 'muted')
    lbl.setWordWrap(True)
    return lbl


def _field_block(title: str, widget: QWidget) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(caption(title, 'field'))
    lay.addWidget(widget)
    return box


def _card_header(title: str, pill: QWidget | None = None, subtitle: str = '') -> QWidget:
    wrap = QWidget()
    outer = QVBoxLayout(wrap)
    outer.setContentsMargins(0, 0, 0, 2)
    outer.setSpacing(3)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    lbl = QLabel(title)
    lbl.setProperty('role', 'cardTitle')
    row.addWidget(lbl, 1)
    if pill is not None:
        row.addWidget(pill, 0, Qt.AlignmentFlag.AlignRight)
    outer.addLayout(row)
    if subtitle:
        outer.addWidget(_note(subtitle))
    return wrap


def _wrap_scroll(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


class SettingsHubDialog(QDialog):
    """6개 카테고리 통합 설정 창.

    기존 회귀 테스트 호환 계약:
    - 첫 번째 QComboBox: 화면 테마 (`light`, `dark`, `graphite`)
    - 첫 번째 QSpinBox: 가장자리 이동 여유 (`overscroll`)
    - QSpinBox(accessibleName='열린 노트 탭 최대 개수'): 노트 탭 상한
    - QPushButton(text='사용자 데이터 폴더 변경…'): 데이터 폴더 이동 진입
    """

    def __init__(self, owner, initial_tab: str | None = None, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setWindowTitle('BMK AI Studio 설정')
        self.setMinimumSize(780, 560)

        # VLM 초안 상태 (열기 시 1회 로드, 저장 시에만 DPAPI 암호화 반영)
        self._orig_vlm_settings = merge_vlm_settings(getattr(owner, 'vlm_settings', None))
        self._orig_vlm_secrets = load_vlm_secrets(owner.store.root, valid_providers=set(VLM_PROVIDER_SET))
        self._undecryptable_providers = list_undecryptable_providers(owner.store.root, valid_providers=set(VLM_PROVIDER_SET))
        self._draft_profiles = copy.deepcopy(self._orig_vlm_settings['profiles'])
        self._draft_secrets = dict(self._orig_vlm_secrets)
        self._dirty_secret_providers: set[str] = set()
        self._current_provider = self._orig_vlm_settings['active_provider']
        self._probe_job = None
        self._probe_seq = 0
        self._vlm_dirty = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        self.nav = QListWidget()
        self.nav.setObjectName('settingsNav')
        self.nav.setFixedWidth(210)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.page_host = QWidget()
        self.page_layout = QVBoxLayout(self.page_host)
        self.page_layout.setContentsMargins(0, 0, 0, 0)
        self.page_layout.setSpacing(0)
        self._pages: list[QScrollArea] = []

        body.addWidget(self.nav, 0)
        body.addWidget(self.page_host, 1)
        outer.addLayout(body, 1)

        # 페이지 0~5 순서 고정: children() 순서를 보존하기 위해 QStackedWidget 대신 show/hide 전환 사용
        self._build_display_page()
        self._build_tagging_page()
        self._build_vlm_page()
        self._build_export_page()
        self._build_notes_page()
        self._build_data_page()
        self._refresh_nav_labels()

        self.nav.currentRowChanged.connect(self._switch_page)
        start_idx = TAB_KEYS.index(initial_tab) if initial_tab in TAB_KEYS else 0
        self.nav.setCurrentRow(start_idx)
        self._switch_page(start_idx)

        self.controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_btn = self.controls.button(QDialogButtonBox.StandardButton.Save)
        save_btn.setText('저장')
        save_btn.setProperty('primary', True)
        self.controls.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        self.controls.accepted.connect(self._accept_all)
        self.controls.rejected.connect(self.reject)
        outer.addWidget(self.controls)

        on_grid(self)
        for combo in self.findChildren(QComboBox):
            combo.setMinimumWidth(120)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        fit_to_screen(self, 960, 680, margin_y=64)

    def _add_page(self, content: QWidget) -> None:
        area = _wrap_scroll(content)
        area.hide()
        self.page_layout.addWidget(area)
        self._pages.append(area)

    def _switch_page(self, index: int) -> None:
        for idx, page in enumerate(self._pages):
            page.setVisible(idx == index)

    def _add_nav_item(self, label: str) -> QListWidgetItem:
        item = QListWidgetItem(label)
        self.nav.addItem(item)
        return item

    def _refresh_nav_labels(self) -> None:
        wd_ok = bool(self.wd_model_edit.text().strip()) and Path(self.wd_model_edit.text().strip()).is_dir()
        tmp_vlm = self._collect_preview_vlm_settings()
        vlm_ok = is_provider_configured(self._current_provider, tmp_vlm, self._draft_secrets)
        sync_state = self.owner.store.state('note_sync') or {}
        sync_ok = bool(sync_state.get('enabled') and sync_state.get('folder'))

        labels = [
            '화면 · 테마',
            'AI 태깅 (WD v3)' + ('  ●' if wd_ok else ''),
            'VLM 심층 보강' + ('  ●' if vlm_ok else ''),
            '편집 · 내보내기',
            '노트 · 동기화' + ('  ●' if sync_ok else ''),
            '데이터 · 캐시 · 업데이트',
        ]
        if self.nav.count() == 0:
            for lbl in labels:
                self._add_nav_item(lbl)
        else:
            for idx, lbl in enumerate(labels):
                self.nav.item(idx).setText(lbl)

    # ── 페이지 0: 화면 · 테마 ────────────────────────────────────────────────
    def _build_display_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        card_theme = CardFrame()
        card_theme.add(_card_header(
            '화면 테마 & 표시',
            subtitle='Midnight Slate 다크는 시맨틱 태그와 프롬프트 가독성에 최적화되어 있으며, 중립 다크는 색보정 시 색 편향을 줄입니다.',
        ))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        # 첫 QComboBox = theme (smoke_ux.py index 1 = dark 계약 유지)
        self.theme_combo = QComboBox()
        for key, label in THEME_LABELS:
            self.theme_combo.addItem(label, key)
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.owner.appearance.get('theme', 'light'))))

        self.interpolation_combo = QComboBox()
        self.interpolation_combo.addItem('부드럽게 · 일반 이미지', 'smooth')
        self.interpolation_combo.addItem('필터 적용 안 함 · 도트 이미지', 'nearest')
        self.interpolation_combo.setCurrentIndex(max(0, self.interpolation_combo.findData(self.owner.viewer.interpolation)))

        # 첫 QSpinBox = overscroll (smoke_ux.py 계약 유지)
        self.margin_spin = QSpinBox()
        self.margin_spin.setRange(0, 50)
        self.margin_spin.setSuffix(' %')
        self.margin_spin.setValue(self.owner.viewer.overscroll)

        self.canvas_bg_combo = QComboBox()
        self.canvas_bg_combo.addItem(f'중립 회색 ({CANVAS} · 색감 표준)', 'neutral')
        self.canvas_bg_combo.addItem(f'어두운 중립 매트 ({CANVAS_DARK})', 'dark')
        self.canvas_bg_combo.setCurrentIndex(max(0, self.canvas_bg_combo.findData(self.owner.appearance.get('canvas_bg', 'neutral'))))

        # 글꼴 크기 선택 (theme_combo 뒤에 배치해 smoke_ux.py findChildren(QComboBox)[0] == theme 계약 유지)
        self.font_size_combo = QComboBox()
        self.font_size_combo.setAccessibleName('UI 글꼴 크기')
        for px, label in FONT_SIZE_CHOICES:
            self.font_size_combo.addItem(label, px)
        cur_px = normalize_font_size(self.owner.appearance.get('font_size', FONT_SIZE_DEFAULT))
        self.font_size_combo.setCurrentIndex(max(0, self.font_size_combo.findData(cur_px)))

        grid.addWidget(_field_block('화면 테마', self.theme_combo), 0, 0)
        grid.addWidget(_field_block('글꼴 크기 (전체 비례 · DirectWrite AA)', self.font_size_combo), 0, 1)
        grid.addWidget(_field_block('미리보기 보간', self.interpolation_combo), 1, 0)
        grid.addWidget(_field_block('가장자리 이동 여유', self.margin_spin), 1, 1)
        grid.addWidget(_field_block('큰 미리보기 캔버스 배경', self.canvas_bg_combo), 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        box = QWidget()
        box.setLayout(grid)
        card_theme.add(box)
        card_theme.add(_note(
            '글꼴 크기를 바꾸면 메뉴·버튼·프롬프트 입력창·태그 칩·카드 파일명이 함께 비례 조절됩니다. '
            '이동 여유는 화면 크기 기준이며 이미지 크기의 절반을 넘지 않습니다.'
        ))

        lay.addWidget(card_theme)
        lay.addStretch(1)
        self._add_page(page)

    # ── 페이지 1: AI 태깅 (WD v3) ────────────────────────────────────────────
    def _build_tagging_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        self.wd_status_pill = StatusPill('', 'idle')
        card_wd = CardFrame()
        card_wd.add(_card_header(
            '로컬 태깅 모델 (WD v3)',
            pill=self.wd_status_pill,
            subtitle='로컬 ONNX/PyTorch WD v3 태거 폴더와 추론 정밀도·배치 크기를 관리합니다. 추정 태그는 원본 프롬프트와 별도로 보관됩니다.',
        ))

        self.wd_model_edit = QLineEdit(self.owner.model_path.text())
        self.wd_model_edit.setPlaceholderText('WD v3 모델 폴더 경로 (예: wd-eva02-large-tagger-v3)')
        self.wd_model_edit.textChanged.connect(self._sync_wd_status)
        browse_btn = button('찾기…', self._browse_wd_model)
        download_btn = button('다운로드…', self._download_wd_model)
        card_wd.add(_field_block('WD v3 모델 폴더', bar((self.wd_model_edit, 1), browse_btn, download_btn)))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.wd_precision_combo = QComboBox()
        self.wd_precision_combo.addItem('FP32 · 기본 / CPU·CUDA', 'fp32')
        self.wd_precision_combo.addItem('FP16 · CUDA 혼합 정밀도', 'fp16')
        self.wd_precision_combo.addItem('BF16 · 지원 CUDA GPU', 'bf16')
        self.wd_precision_combo.setCurrentIndex(max(0, self.wd_precision_combo.findData(self.owner.precision.currentData())))

        self.wd_batch_spin = QSpinBox()
        self.wd_batch_spin.setRange(1, 16)
        self.wd_batch_spin.setValue(self.owner.batch_size.value())

        grid.addWidget(_field_block('추론 정밀도', self.wd_precision_combo), 0, 0)
        grid.addWidget(_field_block('일괄 추론 배치 크기', self.wd_batch_spin), 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid_host = QWidget()
        grid_host.setLayout(grid)
        card_wd.add(grid_host)

        unload_btn = button('태깅 모델 메모리 해제', self.owner.unload_tagger)
        card_wd.add(bar(unload_btn, None, _note('임계값·프리셋·문법 변경은 재추론 없이 즉시 반영됩니다.')))

        lay.addWidget(card_wd)
        lay.addStretch(1)
        self._sync_wd_status()
        self._add_page(page)

    def _sync_wd_status(self) -> None:
        raw = self.wd_model_edit.text().strip()
        if raw and Path(raw).is_dir():
            self.wd_status_pill.set_state('모델 폴더 준비됨', 'ok', raw)
        elif raw:
            self.wd_status_pill.set_state('폴더 확인 필요', 'warn', raw)
        else:
            self.wd_status_pill.set_state('미설정', 'idle')
        if self.nav.count():
            self._refresh_nav_labels()

    def _browse_wd_model(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, 'WD v3 모델 폴더 선택', self.wd_model_edit.text().strip())
        if folder:
            self.wd_model_edit.setText(folder)

    def _download_wd_model(self) -> None:
        self.owner.download_model()
        if self.owner.model_path.text().strip():
            self.wd_model_edit.setText(self.owner.model_path.text().strip())

    # ── 페이지 2: VLM 심층 보강 (booru-tag-extractor VLM 탭 2카드 2열 진화) ───
    def _build_vlm_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        self.vlm_ready_pill = StatusPill('', 'idle')
        card_conn = CardFrame(variant='vlm')
        card_conn.add(_card_header(
            'VLM 연결 설정 (클라우드 · 로컬)',
            pill=self.vlm_ready_pill,
            subtitle='기존 태그를 앵커로 삼아 태그만으로 잡기 어려운 재질·조명·손동작·표정·배경 디테일을 자연어로 보강합니다. API 키는 Windows DPAPI로 암호화된 별도 파일에만 보관합니다.',
        ))

        self.vlm_provider_combo = QComboBox()
        for pid in VLM_PROVIDER_ORDER:
            self.vlm_provider_combo.addItem(VLM_PROVIDER_METAS[pid]['label'], pid)
        self.vlm_provider_combo.setCurrentIndex(max(0, self.vlm_provider_combo.findData(self._current_provider)))
        card_conn.add(_field_block('활성 VLM 백엔드 (프로바이더별 설정 자동 보존)', self.vlm_provider_combo))

        self.vlm_provider_desc = _note('')
        card_conn.add(self.vlm_provider_desc)

        self.vlm_base_url_edit = QLineEdit()
        self.vlm_base_url_edit.setPlaceholderText('https://... 또는 http://localhost:11434/v1')
        card_conn.add(_field_block('API Base URL', self.vlm_base_url_edit))

        self.vlm_http_warn = _note('주의: 원격 서버에 암호화되지 않은 http:// 연결을 사용 중입니다. API 키 전송 시 https://를 권장합니다.')
        self.vlm_http_warn.setStyleSheet('color: #f59e0b;')
        self.vlm_http_warn.hide()
        card_conn.add(self.vlm_http_warn)

        self.vlm_model_edit = QLineEdit()
        self.vlm_fetch_btn = button('목록 조회', lambda: self._start_vlm_probe('models'))
        card_conn.add(_field_block('모델 ID', bar((self.vlm_model_edit, 1), self.vlm_fetch_btn)))

        self.vlm_model_list = QComboBox()
        self.vlm_model_list.hide()
        self.vlm_model_list.activated.connect(self._apply_vlm_fetched_model)
        card_conn.add(self.vlm_model_list)

        self.vlm_api_key_edit = QLineEdit()
        self.vlm_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.vlm_api_key_edit.setPlaceholderText('API 키 입력 (로컬 Ollama/LM Studio는 비워도 됩니다)')
        self.vlm_toggle_key_btn = button('보기', self._toggle_vlm_key)
        self.vlm_clear_key_btn = button('삭제', self._clear_vlm_key)
        card_conn.add(_field_block('API 키 (로컬 DPAPI 암호화 전용)', bar((self.vlm_api_key_edit, 1), self.vlm_toggle_key_btn, self.vlm_clear_key_btn)))

        self.vlm_test_btn = button('연결 테스트', lambda: self._start_vlm_probe('test'))
        self.vlm_probe_status = _note('')
        card_conn.add(bar(self.vlm_test_btn, (self.vlm_probe_status, 1)))

        # 카드 2: V5 보강 생성 옵션 (2열 그리드 + 보라 가중치 슬라이더)
        card_opts = CardFrame()
        card_opts.add(_card_header('V5 보강 생성 옵션', pill=StatusPill('문체 · 강도 · 가중치', 'idle')))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.vlm_style_combo = QComboBox()
        self.vlm_style_combo.addItem('간결한 구문형 (추천 · 하이브리드)', 'phrases')
        self.vlm_style_combo.addItem('자연어 문장형 (서술형)', 'sentences')
        self.vlm_style_combo.setCurrentIndex(max(0, self.vlm_style_combo.findData(self._orig_vlm_settings['style'])))

        self.vlm_depth_combo = QComboBox()
        self.vlm_depth_combo.addItem('간결 (2~4개)', 'concise')
        self.vlm_depth_combo.addItem('표준 (4~7개 · 추천)', 'standard')
        self.vlm_depth_combo.addItem('심층 (7~12개)', 'detailed')
        self.vlm_depth_combo.setCurrentIndex(max(0, self.vlm_depth_combo.findData(self._orig_vlm_settings['depth'])))

        self.vlm_max_dim_combo = QComboBox()
        self.vlm_max_dim_combo.addItem('768px (빠름 · 절약)', 768)
        self.vlm_max_dim_combo.addItem('1024px (균형 · 추천)', 1024)
        self.vlm_max_dim_combo.addItem('1536px (고세부 디테일)', 1536)
        self.vlm_max_dim_combo.setCurrentIndex(max(0, self.vlm_max_dim_combo.findData(self._orig_vlm_settings['max_dimension'])))

        self.vlm_reasoning_combo = QComboBox()
        self.vlm_reasoning_combo.addItem('자동 (모델 기본값)', 'auto')
        self.vlm_reasoning_combo.addItem('낮음 (low · 빠름/절약)', 'low')
        self.vlm_reasoning_combo.addItem('보통 (medium · 균형)', 'medium')
        self.vlm_reasoning_combo.addItem('높음 (high · 심층)', 'high')
        self.vlm_reasoning_combo.setCurrentIndex(max(0, self.vlm_reasoning_combo.findData(self._orig_vlm_settings['reasoning_effort'])))

        grid.addWidget(_field_block('자연어 문체', self.vlm_style_combo), 0, 0)
        grid.addWidget(_field_block('보강 강도', self.vlm_depth_combo), 0, 1)
        grid.addWidget(_field_block('전송 최대 해상도', self.vlm_max_dim_combo), 1, 0)
        grid.addWidget(_field_block('추론 강도 (Reasoning)', self.vlm_reasoning_combo), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid_host = QWidget()
        grid_host.setLayout(grid)
        card_opts.add(grid_host)

        self.vlm_weight_slider = SliderField(
            '기본 전체 가중치',
            0.1,
            2.0,
            0.1,
            normalize_vlm_weight(self._orig_vlm_settings['weight']),
            decimals=1,
            default_value=1.0,
            accent='vlm',
            show_stepper=True,
        )
        card_opts.add(self.vlm_weight_slider)

        self.vlm_include_korean_check = QCheckBox('V5 보강 시 한글 번역(ko) 동시 수신')
        self.vlm_include_korean_check.setChecked(bool(self._orig_vlm_settings.get('include_korean', True)))
        self.vlm_include_korean_check.setToolTip(
            'VLM 보강 결과에 자연스러운 한글 번역을 함께 수신해 칩 표시·하단 대조 바·한글 검색에 활용합니다.'
        )
        card_opts.add(self.vlm_include_korean_check)

        self.vlm_custom_edit = QPlainTextEdit(self._orig_vlm_settings.get('custom_instruction', ''))
        self.vlm_custom_edit.setPlaceholderText('예: 의상 원단 질감, 반사광, 손가락 위치 디테일에 특히 집중해 줘 (최대 600자)')
        self.vlm_custom_edit.setFixedHeight(68)
        card_opts.add(_field_block('추가 지시문 (선택 · 최대 600자)', self.vlm_custom_edit))

        self.vlm_fallback_hint = _note('')
        card_opts.add(self.vlm_fallback_hint)

        clear_cache_btn = button('VLM 영구 캐시 비우기…', self._clear_vlm_cache)
        card_opts.add(bar(clear_cache_btn, None))

        lay.addWidget(card_conn)
        lay.addWidget(card_opts)
        lay.addStretch(1)

        self.vlm_provider_combo.currentIndexChanged.connect(self._on_vlm_provider_changed)
        self.vlm_base_url_edit.textChanged.connect(self._on_vlm_field_edited)
        self.vlm_model_edit.textChanged.connect(self._on_vlm_model_edited)
        self.vlm_api_key_edit.textChanged.connect(self._on_vlm_key_edited)
        self.vlm_style_combo.currentIndexChanged.connect(self._mark_vlm_dirty)
        self.vlm_depth_combo.currentIndexChanged.connect(self._mark_vlm_dirty)
        self.vlm_max_dim_combo.currentIndexChanged.connect(self._mark_vlm_dirty)
        self.vlm_reasoning_combo.currentIndexChanged.connect(self._mark_vlm_dirty)
        self.vlm_weight_slider.valueChanged.connect(lambda _v: self._mark_vlm_dirty())
        self.vlm_include_korean_check.toggled.connect(lambda _v: self._mark_vlm_dirty())
        self.vlm_custom_edit.textChanged.connect(self._mark_vlm_dirty)

        self._load_vlm_provider_fields(self._current_provider)
        self._vlm_dirty = False
        self._add_page(page)

    def _mark_vlm_dirty(self) -> None:
        self._vlm_dirty = True

    def _stash_vlm_provider(self) -> None:
        pid = self._current_provider
        self._draft_profiles[pid] = {
            'base_url': self.vlm_base_url_edit.text().strip(),
            'model': self.vlm_model_edit.text().strip(),
        }
        key_val = self.vlm_api_key_edit.text().strip()
        if key_val:
            self._draft_secrets[pid] = key_val
        else:
            self._draft_secrets.pop(pid, None)

    def _collect_preview_vlm_settings(self) -> dict:
        profiles = copy.deepcopy(self._draft_profiles)
        if hasattr(self, 'vlm_base_url_edit'):
            profiles[self._current_provider] = {
                'base_url': self.vlm_base_url_edit.text().strip(),
                'model': self.vlm_model_edit.text().strip(),
            }
        return {**self._orig_vlm_settings, 'active_provider': self._current_provider, 'profiles': profiles}

    def _load_vlm_provider_fields(self, pid: str) -> None:
        meta = VLM_PROVIDER_METAS[pid]
        prof = self._draft_profiles.get(pid) or {'base_url': meta['default_base_url'], 'model': meta['default_model']}
        for w in (self.vlm_base_url_edit, self.vlm_model_edit, self.vlm_api_key_edit):
            w.blockSignals(True)
        try:
            self.vlm_provider_desc.setText(meta['description'])
            self.vlm_base_url_edit.setText(prof.get('base_url', ''))
            self.vlm_model_edit.setText(prof.get('model', ''))
            self.vlm_model_edit.setPlaceholderText(meta['model_placeholder'])
            self.vlm_api_key_edit.setText(self._draft_secrets.get(pid, ''))
            self.vlm_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.vlm_toggle_key_btn.setText('보기')
            self.vlm_model_list.hide()
            self.vlm_model_list.clear()
            self.vlm_probe_status.setText('')
        finally:
            for w in (self.vlm_base_url_edit, self.vlm_model_edit, self.vlm_api_key_edit):
                w.blockSignals(False)
        self._sync_vlm_status()

    def _on_vlm_provider_changed(self) -> None:
        self._stash_vlm_provider()
        self._vlm_dirty = True
        self._stop_vlm_probe()
        self._current_provider = self.vlm_provider_combo.currentData()
        self._load_vlm_provider_fields(self._current_provider)

    def _invalidate_vlm_probe(self, *, clear_models: bool = True) -> None:
        self._stop_vlm_probe()
        if clear_models and hasattr(self, 'vlm_model_list'):
            self.vlm_model_list.hide()
            self.vlm_model_list.clear()
        if hasattr(self, 'vlm_probe_status'):
            self.vlm_probe_status.setText('')

    def _on_vlm_field_edited(self) -> None:
        self._vlm_dirty = True
        self._invalidate_vlm_probe(clear_models=True)
        self._stash_vlm_provider()
        self._sync_vlm_status()

    def _on_vlm_model_edited(self) -> None:
        self._vlm_dirty = True
        self._invalidate_vlm_probe(clear_models=False)
        self._stash_vlm_provider()
        self._sync_vlm_status()

    def _on_vlm_key_edited(self) -> None:
        self._vlm_dirty = True
        self._dirty_secret_providers.add(self._current_provider)
        self._invalidate_vlm_probe(clear_models=True)
        self._stash_vlm_provider()
        self._sync_vlm_status()

    def _sync_vlm_status(self) -> None:
        cur_url = self.vlm_base_url_edit.text().strip()
        self.vlm_http_warn.setVisible(is_insecure_remote_http_url(cur_url))
        tmp = self._collect_preview_vlm_settings()
        pid = self._current_provider
        meta = VLM_PROVIDER_METAS[pid]
        if is_provider_configured(pid, tmp, self._draft_secrets):
            self.vlm_ready_pill.set_state(f"{meta['short_label'].upper()} 준비됨", 'vlm')
        else:
            self.vlm_ready_pill.set_state('설정 필요', 'idle')
        fb = find_configured_local_fallback_provider(pid, tmp, self._draft_secrets)
        is_local_url = bool(cur_url and is_loopback_url(cur_url))
        is_remote = (meta['kind'] == 'cloud' and not is_local_url) or (bool(cur_url) and not is_local_url)
        parts: list[str] = []
        if is_remote:
            parts.append('원격 서버 전송: V5 보강 실행 시 이미지와 입력한 API 키가 지정한 원격 주소로 전송됩니다.')
        elif is_local_url:
            parts.append('로컬 백엔드(localhost/루프백)는 외부 업로드 없이 내 PC에서 직접 실행됩니다.')
        else:
            parts.append('로컬 주소(localhost)를 입력하면 외부 업로드 없이 내 PC에서 직접 실행됩니다.')
        if fb:
            parts.append(f"로컬 폴백 준비됨: 거절 시 {VLM_PROVIDER_METAS[fb]['short_label']}로 1클릭 재시도 가능.")
        elif is_remote:
            parts.append('로컬 Ollama/LM Studio도 설정해 두면 거절 시 1클릭 폴백이 가능합니다.')
        self.vlm_fallback_hint.setText(' '.join(parts))
        if self.nav.count():
            self._refresh_nav_labels()

    def _toggle_vlm_key(self) -> None:
        hidden = self.vlm_api_key_edit.echoMode() == QLineEdit.EchoMode.Password
        self.vlm_api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.vlm_toggle_key_btn.setText('숨기기' if hidden else '보기')

    def _clear_vlm_key(self) -> None:
        self.vlm_api_key_edit.blockSignals(True)
        self.vlm_api_key_edit.clear()
        self.vlm_api_key_edit.blockSignals(False)
        self._draft_secrets.pop(self._current_provider, None)
        self._dirty_secret_providers.add(self._current_provider)
        self._vlm_dirty = True
        self._invalidate_vlm_probe(clear_models=True)
        self.vlm_probe_status.setText('현재 백엔드 API 키 입력을 비웠습니다(저장 시 반영).')
        self._sync_vlm_status()

    def _apply_vlm_fetched_model(self) -> None:
        model_id = self.vlm_model_list.currentData()
        if isinstance(model_id, str) and model_id:
            self.vlm_model_edit.setText(model_id)

    def _start_vlm_probe(self, action_kind: str) -> None:
        if self._probe_job and self._probe_job.isRunning():
            return
        self._stash_vlm_provider()
        pid = self._current_provider
        prof = dict(self._draft_profiles[pid])
        api_key = self._draft_secrets.get(pid, '')
        req_snapshot = (pid, prof['base_url'], prof['model'], api_key)
        self._probe_seq += 1
        req_seq = self._probe_seq
        self.vlm_fetch_btn.setEnabled(False)
        self.vlm_test_btn.setEnabled(False)
        self.vlm_probe_status.setText('모델 목록을 조회하는 중…' if action_kind == 'models' else '연결을 테스트하는 중…')
        from ..vlm_batch import VlmProbeJob

        job = VlmProbeJob(
            action=action_kind,
            provider=pid,
            base_url=prof['base_url'],
            model=prof['model'],
            api_key=api_key,
            parent=self.owner,
        )
        self._probe_job = job
        if hasattr(self.owner, 'jobs'):
            self.owner.jobs.append(job)

        def _is_still_current() -> bool:
            if req_seq != self._probe_seq or pid != self._current_provider or not self.isVisible():
                return False
            cur_snapshot = (
                self._current_provider,
                self.vlm_base_url_edit.text().strip(),
                self.vlm_model_edit.text().strip(),
                self.vlm_api_key_edit.text().strip(),
            )
            return cur_snapshot == req_snapshot

        def on_done(payload):
            if not _is_still_current():
                return
            if action_kind == 'models':
                models = payload if isinstance(payload, list) else []
                self.vlm_model_list.clear()
                if not models:
                    self.vlm_model_list.hide()
                    self.vlm_probe_status.setText('사용 가능한 모델을 찾지 못했습니다. 모델 ID를 직접 입력하세요.')
                    return
                self.vlm_model_list.addItem(f'조회된 모델 {len(models)}개 중 선택…', '')
                for name in models:
                    self.vlm_model_list.addItem(name, name)
                self.vlm_model_list.show()
                if not self.vlm_model_edit.text().strip():
                    self.vlm_model_edit.blockSignals(True)
                    self.vlm_model_edit.setText(models[0])
                    self.vlm_model_edit.blockSignals(False)
                    self._stash_vlm_provider()
                    self._vlm_dirty = True
                    self._sync_vlm_status()
                self.vlm_probe_status.setText(f'모델 {len(models)}개 조회 완료.')
            else:
                elapsed = payload.get('elapsed_ms', 0) if isinstance(payload, dict) else 0
                model_name = payload.get('model', prof['model']) if isinstance(payload, dict) else prof['model']
                self.vlm_probe_status.setText(f'연결 성공 · {model_name} ({elapsed} ms)')

        def on_fail(msg: str):
            if not _is_still_current():
                return
            self.vlm_probe_status.setText(f'실패: {msg}')

        def on_finish():
            if hasattr(self.owner, 'jobs') and job in self.owner.jobs:
                self.owner.jobs.remove(job)
            if self._probe_job is job:
                self._probe_job = None
            try:
                self.vlm_fetch_btn.setEnabled(True)
                self.vlm_test_btn.setEnabled(True)
            except RuntimeError:
                pass
            job.deleteLater()

        job.done.connect(on_done)
        job.failed.connect(on_fail)
        job.finished.connect(on_finish)
        job.start()

    def _clear_vlm_cache(self) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle('VLM 영구 캐시 비우기')
        box.setText('저장된 VLM 보강 결과 캐시와 VLM 검색 인덱스를 모두 비울까요?\n(원본 이미지·노트·WD 추정 태그는 유지됩니다.)')
        ok_btn = box.addButton('비우기', QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = box.addButton('취소', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        if box.clickedButton() is not ok_btn:
            return
        removed = self.owner.store.clear_vlm_cache()
        self.owner.vlm_result = None
        self.owner.disabled_vlm_ids.clear()
        if hasattr(self.owner, 'vlm_item_weights'):
            self.owner.vlm_item_weights.clear()
        self.owner._vlm_drawer_item_id = None
        self.owner.render_tags()
        self.vlm_probe_status.setText(f'VLM 영구 캐시 {removed}건을 비웠습니다.')

    def _save_vlm_changes(self) -> bool:
        if not self._vlm_dirty:
            return True
        self._stash_vlm_provider()
        validated_profiles = {}
        for prov_id in VLM_PROVIDER_ORDER:
            prof = self._draft_profiles.get(prov_id) or {}
            raw_url = str(prof.get('base_url', '')).strip()
            if raw_url:
                norm_url = normalize_vlm_base_url(raw_url)
                if not norm_url:
                    QMessageBox.warning(
                        self,
                        'VLM 설정 확인',
                        f"{VLM_PROVIDER_METAS[prov_id]['short_label']} API Base URL 형식이 올바르지 않습니다"
                        '(http:// 또는 https://만 허용, 쿼리·프래그먼트·자격증명 URL 불가).',
                    )
                    self.nav.setCurrentRow(TAB_KEYS.index('vlm'))
                    return False
            else:
                norm_url = ''
            validated_profiles[prov_id] = {
                'base_url': norm_url,
                'model': str(prof.get('model', '')).strip(),
            }
            if prov_id in self._undecryptable_providers and prov_id not in self._dirty_secret_providers:
                from urllib.parse import urlsplit
                orig_url = str((self._orig_vlm_settings.get('profiles') or {}).get(prov_id, {}).get('base_url', '')).strip()
                orig_host = (urlsplit(orig_url).netloc or '').casefold()
                new_host = (urlsplit(norm_url).netloc or '').casefold()
                if new_host != orig_host:
                    QMessageBox.warning(
                        self,
                        '다른 계정의 API 키 보호',
                        f"{VLM_PROVIDER_METAS[prov_id]['short_label']}에는 다른 Windows 계정으로 암호화된 API 키가 남아 있습니다.\n"
                        '서버 주소를 변경하면 해당 키가 새 서버로 전송될 수 있으므로, 먼저 키를 삭제하거나 새 키를 입력한 뒤 저장하세요.',
                    )
                    self.nav.setCurrentRow(TAB_KEYS.index('vlm'))
                    return False
            raw_key = self._draft_secrets.get(prov_id, '')
            if raw_key:
                try:
                    validate_vlm_api_key_format(raw_key, prov_id)
                except VlmError as exc:
                    QMessageBox.warning(self, 'VLM API 키 확인', f"{VLM_PROVIDER_METAS[prov_id]['short_label']}: {exc}")
                    self.nav.setCurrentRow(TAB_KEYS.index('vlm'))
                    return False

        next_settings = merge_vlm_settings({
            'active_provider': self._current_provider,
            'profiles': validated_profiles,
            'style': self.vlm_style_combo.currentData(),
            'depth': self.vlm_depth_combo.currentData(),
            'max_dimension': self.vlm_max_dim_combo.currentData(),
            'reasoning_effort': self.vlm_reasoning_combo.currentData(),
            'weight': self.vlm_weight_slider.value(),
            'line_break_mode': self._orig_vlm_settings.get('line_break_mode', 'weight'),
            'include_korean': self.vlm_include_korean_check.isChecked(),
            'custom_instruction': self.vlm_custom_edit.toPlainText()[:600],
        })
        sec_file = secrets_path(self.owner.store.root)
        sec_file_existed = sec_file.exists()
        prev_sec_bytes: bytes | None = None
        wrote_secrets = False
        if self._dirty_secret_providers:
            if sec_file_existed:
                try:
                    prev_sec_bytes = sec_file.read_bytes()
                except OSError as exc:
                    QMessageBox.critical(self, 'API 키 파일 읽기 실패', f'기존 비밀 파일을 읽을 수 없어 저장을 중단했습니다: {exc}')
                    return False
            try:
                save_vlm_secrets(
                    self.owner.store.root,
                    self._draft_secrets,
                    valid_providers=set(VLM_PROVIDER_SET),
                    merge_providers=set(self._dirty_secret_providers),
                )
                wrote_secrets = True
            except Exception as exc:
                QMessageBox.critical(self, 'API 키 암호화 저장 실패', str(exc))
                return False
        try:
            self.owner.store.state('vlm_settings', next_settings)
        except Exception as exc:
            if wrote_secrets:
                try:
                    if prev_sec_bytes is not None:
                        import uuid as _uuid
                        tmp_rb = sec_file.with_name(f'.{sec_file.name}.{_uuid.uuid4().hex}.rb')
                        try:
                            tmp_rb.write_bytes(prev_sec_bytes)
                            os.replace(tmp_rb, sec_file)
                        finally:
                            tmp_rb.unlink(missing_ok=True)
                    elif not sec_file_existed:
                        sec_file.unlink(missing_ok=True)
                except Exception:
                    pass
            QMessageBox.critical(self, 'VLM 설정 저장 실패', str(exc))
            return False
        self.owner.vlm_settings = next_settings
        self.owner._sync_vlm_weight_controls()
        self.owner._update_vlm_controls_state()
        self.owner._render_vlm_card()
        self.owner._refresh_tag_preview()
        return True

    # ── 페이지 3: 편집 · 내보내기 ────────────────────────────────────────────
    def _build_export_page(self) -> None:
        from ..app import _lazy
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        card_export = CardFrame()
        card_export.add(_card_header('기본 내보내기 형식 & 복구'))

        self.recovery_check = QCheckBox('10초마다 편집 복구본 자동 저장')
        self.recovery_check.setToolTip('10초마다 변경된 편집을 백그라운드 복구본으로 저장합니다.')
        self.recovery_check.setChecked(self.owner.appearance.get('auto_checkpoint', True))
        card_export.add(self.recovery_check)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.export_fmt_combo = QComboBox()
        self.export_fmt_combo.addItem('PNG · 무손실 (알파 보존)', 'PNG')
        self.export_fmt_combo.addItem('WebP · 고압축 (알파 보존)', 'WEBP')
        self.export_fmt_combo.addItem('JPEG · 범용 손실', 'JPEG')
        self.export_fmt_combo.setCurrentIndex(
            max(0, self.export_fmt_combo.findData(str(self.owner.appearance.get('export_format', 'PNG')).upper()))
        )

        self.export_quality_spin = QSpinBox()
        self.export_quality_spin.setRange(1, 100)
        self.export_quality_spin.setSuffix(' %')
        try:
            self.export_quality_spin.setValue(max(1, min(100, int(self.owner.appearance.get('export_quality', 92)))))
        except (TypeError, ValueError):
            self.export_quality_spin.setValue(92)

        self.export_lossless_check = QCheckBox('WebP 무손실 모드')
        self.export_lossless_check.setChecked(bool(self.owner.appearance.get('export_lossless', False)))

        grid.addWidget(_field_block('기본 내보내기 형식', self.export_fmt_combo), 0, 0)
        grid.addWidget(_field_block('내보내기 품질', self.export_quality_spin), 0, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        gh = QWidget()
        gh.setLayout(grid)
        card_export.add(gh)
        card_export.add(self.export_lossless_check)

        card_name = CardFrame()
        card_name.add(_card_header('내보내기 이름 규칙', subtitle='{source} {date} {time} {width} {height} {note} · 금지 문자는 자동 정리됩니다.'))
        self.naming_edit = QLineEdit(self.owner.appearance.get('export_pattern', '{source}_edited'))
        self.name_preview = QLabel('')
        self.name_preview.setProperty('role', 'summary')
        self.name_preview.setWordWrap(True)
        card_name.add(_field_block('이름 패턴', self.naming_edit))
        card_name.add(bar(caption('이름 미리보기', 'muted'), (self.name_preview, 1)))

        def _preview_name():
            ext = {'PNG': '.png', 'WEBP': '.webp', 'JPEG': '.jpg'}.get(self.export_fmt_combo.currentData(), '.png')
            try:
                stem = _lazy('export_stem')(
                    self.naming_edit.text(),
                    self.owner.path or 'image.png',
                    self.owner.current.size if self.owner.current else (1024, 1024),
                    self.owner.note_title.text(),
                )
                self.name_preview.setText(stem + ext)
            except ValueError as exc:
                self.name_preview.setText(str(exc))

        def _sync_export_fmt():
            cur = self.export_fmt_combo.currentData()
            self.export_lossless_check.setEnabled(cur == 'WEBP')
            self.export_quality_spin.setEnabled(cur != 'PNG' and not (cur == 'WEBP' and self.export_lossless_check.isChecked()))
            _preview_name()

        self.naming_edit.textChanged.connect(_preview_name)
        self.export_fmt_combo.currentIndexChanged.connect(_sync_export_fmt)
        self.export_lossless_check.toggled.connect(_sync_export_fmt)
        _sync_export_fmt()

        lay.addWidget(card_export)
        lay.addWidget(card_name)
        lay.addStretch(1)
        self._add_page(page)

    # ── 페이지 4: 노트 · 동기화 ──────────────────────────────────────────────
    def _build_notes_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        card_tabs = CardFrame()
        card_tabs.add(_card_header('노트 탭 관리'))
        self.tab_limit_spin = QSpinBox()
        self.tab_limit_spin.setRange(0, 50)
        self.tab_limit_spin.setSpecialValueText('제한 없음')
        self.tab_limit_spin.setSuffix('개')
        # smoke_documents.py 호환 계약
        self.tab_limit_spin.setAccessibleName('열린 노트 탭 최대 개수')
        try:
            self.tab_limit_spin.setValue(int(self.owner.appearance.get('note_tab_limit', 0)))
        except (TypeError, ValueError):
            pass
        self.tab_limit_spin.setToolTip('넘치면 오래 사용하지 않은 노트 탭부터 닫습니다. Ctrl+Shift+T로 다시 열 수 있습니다.')
        card_tabs.add(_field_block('열린 노트 탭 최대 개수', self.tab_limit_spin))

        card_sync = CardFrame()
        card_sync.add(_card_header('ComfyUI 노트 폴더 동기화 (양방향)'))
        sync_host = QWidget()
        sync_form = QFormLayout(sync_host)
        sync_form.setContentsMargins(0, 0, 0, 0)
        self._sync_values, self._sync_problem = self.owner.note_sync_settings_rows(sync_form, self)
        card_sync.add(sync_host)

        lay.addWidget(card_tabs)
        lay.addWidget(card_sync)
        lay.addStretch(1)
        self._add_page(page)

    # ── 페이지 5: 데이터 · 캐시 · 업데이트 ───────────────────────────────────
    def _build_data_page(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)

        card_loc = CardFrame()
        card_loc.add(_card_header('사용자 데이터 폴더'))
        current_data = QLineEdit(str(self.owner.store.root))
        current_data.setReadOnly(True)
        # smoke_data_location.py 호환 계약: 버튼 텍스트 그대로 유지
        change_data_btn = button('사용자 데이터 폴더 변경…', lambda: self.reject() if self.owner.change_data_directory() else None)
        card_loc.add(bar((current_data, 1), change_data_btn))
        if data_location.session_directory or os.environ.get('BMK_STUDIO_DATA', '').strip():
            change_data_btn.setEnabled(False)
            card_loc.add(_note('실행 옵션 또는 BMK_STUDIO_DATA로 경로를 지정했습니다. 설정에서 변경하려면 해당 경로 지정을 해제하고 실행하세요.'))

        card_cache = CardFrame()
        card_cache.add(_card_header(
            '썸네일 · 캐시 & 업데이트',
            subtitle='캐시 정리는 노트·설정·라이브러리를 유지하며, 썸네일은 화면에 표시될 때 원본에서 자동 재생성됩니다.',
        ))
        self.clear_thumbs_check = QCheckBox('종료 시 썸네일 캐시 초기화')
        self.clear_thumbs_check.setChecked(bool(self.owner.appearance.get('clear_thumbnails_on_exit', False)))
        self.clear_thumbs_check.setToolTip(
            '프로그램을 종료할 때 모든 썸네일(탐색·라이브러리 160px/512px)을 비우고 DB를 압축합니다.'
        )
        card_cache.add(self.clear_thumbs_check)

        cleanup_btn = button('캐시·임시 데이터 정리…', lambda: self.owner.cleanup_cache_dialog(self))

        def _open_updates():
            from ..update_dialog import UpdateDialog
            UpdateDialog(self).exec()

        updates_btn = button('업데이트 확인 / 배포 페이지…', _open_updates)
        card_cache.add(bar(cleanup_btn, updates_btn, None))

        card_danger = CardFrame(variant='danger')
        card_danger.add(_card_header(
            '사용자 데이터 초기화',
            subtitle='기존 데이터를 영구 삭제하지 않고 .reset-backup-<시각> 폴더로 안전하게 백업 이동한 뒤 앱을 종료합니다.',
        ))
        reset_btn = button('사용자 데이터 초기화…', lambda: self.reject() if self.owner.reset_data_dialog(self) else None)
        reset_btn.setProperty('danger', True)
        card_danger.add(bar(reset_btn, None))

        lay.addWidget(card_loc)
        lay.addWidget(card_cache)
        lay.addWidget(card_danger)
        lay.addStretch(1)
        self._add_page(page)

    # ── 저장 · 정리 ──────────────────────────────────────────────────────────
    def _accept_all(self) -> None:
        from ..app import _lazy
        try:
            _lazy('export_stem')(self.naming_edit.text(), 'image.png', (1024, 1024))
        except ValueError as exc:
            self.owner.error(str(exc))
            self.nav.setCurrentRow(TAB_KEYS.index('export'))
            return
        problem = self._sync_problem()
        if problem:
            self.owner.error(problem)
            self.nav.setCurrentRow(TAB_KEYS.index('notes'))
            return
        if not self._save_vlm_changes():
            return

        # WD v3 모델 설정 반영
        new_model = self.wd_model_edit.text().strip()
        if self.owner.model_path.text() != new_model:
            self.owner.model_path.setText(new_model)
            self.owner.save_window_state()
        prec_idx = self.owner.precision.findData(self.wd_precision_combo.currentData())
        if prec_idx >= 0 and self.owner.precision.currentIndex() != prec_idx:
            self.owner.precision.setCurrentIndex(prec_idx)
        if self.owner.batch_size.value() != self.wd_batch_spin.value():
            self.owner.batch_size.setValue(self.wd_batch_spin.value())

        # 전역 appearance 반영
        self.owner.appearance.update(
            theme=self.theme_combo.currentData(),
            font_size=self.font_size_combo.currentData(),
            interpolation=self.interpolation_combo.currentData(),
            overscroll=self.margin_spin.value(),
            canvas_bg=self.canvas_bg_combo.currentData(),
        )
        self.owner.appearance['auto_checkpoint'] = self.recovery_check.isChecked()
        self.owner.appearance['export_pattern'] = self.naming_edit.text()
        self.owner.appearance['note_tab_limit'] = self.tab_limit_spin.value()
        self.owner.appearance['export_format'] = self.export_fmt_combo.currentData()
        self.owner.appearance['export_quality'] = self.export_quality_spin.value()
        self.owner.appearance['export_lossless'] = self.export_lossless_check.isChecked()
        self.owner.appearance['clear_thumbnails_on_exit'] = self.clear_thumbs_check.isChecked()
        self.owner.store.state('appearance', self.owner.appearance)
        self.owner.apply_appearance()
        self.owner.enforce_note_tab_limit()
        self.owner.apply_note_sync_settings(*self._sync_values())
        if hasattr(self.owner, 'update_header_status_pills'):
            self.owner.update_header_status_pills()
        self.accept()

    def _stop_vlm_probe(self) -> None:
        self._probe_seq += 1
        if self._probe_job and self._probe_job.isRunning():
            self._probe_job.requestInterruption()

    def done(self, result: int) -> None:
        self._stop_vlm_probe()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._stop_vlm_probe()
        super().closeEvent(event)
