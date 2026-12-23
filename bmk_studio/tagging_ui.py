"""태깅 탭 UI (TagOrganizer 시맨틱 프리셋·칩 토글·문법 전환 + VLM 6종 심층 보강)."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .appearance import ElidedLabel, caption, decorate, font_size, ghost, on_grid, tokens
from .chips import Flow, flow
from .core import file_stamp, json_text, searchable_tags, unique_path
from .hints import HintListWidget
from .section import Section
from .tag_ko import lookup_tag_ko
from .ui.tokens import rgba
from .ui.widgets import CardFrame, CollapsibleCard, ResizeGrip, SegmentedBar, SliderField, StatusPill
from .ui.tag_widgets import RichPromptPreview, SemanticTagChip
from .tag_format import (
    EXTRACTION_PRESETS,
    SYNTAX_MODES,
    TAG_CATEGORIES,
    CATEGORY_LABELS,
    VLM_LINE_BREAK_DESCRIPTIONS,
    VLM_LINE_BREAK_LABELS,
    VLM_LINE_BREAK_MODES,
    VLM_WEIGHT_DEFAULT,
    VLM_WEIGHT_PRESETS,
    build_combined_copy_text,
    build_vlm_only_copy_text,
    classify_tags,
    compare_source_and_ai_tags,
    default_tag_format_settings,
    format_single_tag,
    load_bundled_tag_pack,
    merge_tag_format_settings,
    normalize_tag_name,
    normalize_vlm_weight,
    parse_blacklist_input,
    parse_prompt_tags,
    partition_tags_for_ui,
    resolve_effective_vlm_weight,
    wd_scores_to_tag_items,
)
from .tagger import inference_signature
from .ui_helpers import button, fit_to_screen, row
from .vlm import (
    VLM_DEPTHS,
    VLM_DETAIL_CATEGORY_COLORS,
    VLM_DETAIL_CATEGORY_LABELS,
    VLM_MAX_DIMENSIONS,
    VLM_PROVIDER_METAS,
    VLM_PROVIDER_ORDER,
    VLM_PROVIDER_SET,
    VLM_REASONING_EFFORTS,
    VLM_STYLES,
    VlmError,
    default_vlm_settings,
    find_configured_local_fallback_provider,
    is_insecure_remote_http_url,
    is_provider_configured,
    merge_vlm_settings,
    normalize_vlm_base_url,
    validate_vlm_api_key_format,
    vlm_url_origin,
)
from .vlm_secrets import list_undecryptable_providers, load_vlm_secrets, save_vlm_secrets, secrets_path
from .workspace import bar


_HOVER_BAR_DEFAULT = '태그나 V5 문장에 마우스를 올리면 영문 ↔ 한글 대조가 즉시 표시됩니다.'


class _HoverVlmChip(QFrame):
    """VLM 자연어 보강 칩: 좌측 카테고리 컬러바 + 영/한 표시 + 개별 가중치 배지 버튼 + 즉시 호버 대조."""

    def __init__(
        self,
        display_text: str,
        *,
        accent_color: str,
        active: bool,
        weight: float,
        is_override: bool,
        drawer_open: bool,
        tooltip: str,
        hover_text: str,
        on_toggle,
        on_weight_click,
        on_hover,
        on_unhover,
        parent=None,
    ):
        super().__init__(parent)
        self._accent = accent_color
        self._active = active
        self._display_text = display_text
        self._hover_text = hover_text
        self._on_toggle = on_toggle
        self._on_hover = on_hover
        self._on_unhover = on_unhover
        self.setObjectName('vlmDetailChip')
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 5, 3)
        lay.setSpacing(6)

        self.text_label = ElidedLabel(display_text)
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.text_label, 1)

        w_label = f'{weight:.1f}★' if is_override else f'{weight:.1f}'
        self.weight_btn = QPushButton(w_label)
        self.weight_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.weight_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.weight_btn.setToolTip('클릭해 이 V5 문장의 개별 가중치를 조절합니다.')
        self.weight_btn.clicked.connect(lambda _checked=False: on_weight_click())
        lay.addWidget(self.weight_btn)

        t = tokens()
        is_dark = bool(t.get('is_dark', False))
        fs = max(12, font_size() - 1)
        fs_w = max(11, font_size() - 2)
        if not active:
            self.setStyleSheet(
                f"QFrame#vlmDetailChip {{ background: transparent; border: 1px dashed {t['border']}; "
                f"border-left: 3px solid {rgba(accent_color, 0.38)}; border-radius: 7px; }}"
                f"QFrame#vlmDetailChip:hover {{ border-color: {accent_color}; }}"
            )
            self.text_label.setStyleSheet(
                f"color: {t['muted']}; font-size: {fs}px; text-decoration: line-through; background: transparent;"
            )
        else:
            bg_a = 0.13 if is_dark else 0.09
            hv_a = 0.22 if is_dark else 0.16
            bd_color = '#a855f7' if drawer_open else rgba(accent_color, 0.34)
            self.setStyleSheet(
                f"QFrame#vlmDetailChip {{ background: {rgba(accent_color, bg_a)}; "
                f"border: 1px solid {bd_color}; border-left: 3px solid {accent_color}; border-radius: 7px; }}"
                f"QFrame#vlmDetailChip:hover {{ background: {rgba(accent_color, hv_a)}; border-color: {rgba(accent_color, 0.62)}; border-left: 3px solid {accent_color}; }}"
            )
            self.text_label.setStyleSheet(f"color: {t['fg']}; font-size: {fs}px; background: transparent;")

        if is_override or drawer_open:
            self.weight_btn.setStyleSheet(
                f"QPushButton {{ background: {rgba('#a855f7', 0.22)}; color: {'#e9d5ff' if is_dark else '#6b21a8'}; "
                f"border: 1px solid {rgba('#a855f7', 0.55)}; border-radius: 5px; padding: 1px 6px; min-height: 18px; font-size: {fs_w}px; font-weight: 700; }}"
                f"QPushButton:hover {{ background: {rgba('#a855f7', 0.32)}; }}"
            )
        else:
            self.weight_btn.setStyleSheet(
                f"QPushButton {{ background: {t['surface2']}; color: {t['muted']}; "
                f"border: 1px solid {t['border']}; border-radius: 5px; padding: 1px 6px; min-height: 18px; font-size: {fs_w}px; }}"
                f"QPushButton:hover {{ border-color: #a855f7; color: {t['fg']}; }}"
            )

    def sizeHint(self):
        from PySide6.QtCore import QSize
        base = super().sizeHint()
        text_w = self.text_label.fontMetrics().horizontalAdvance(self._display_text)
        btn_w = self.weight_btn.sizeHint().width()
        return QSize(text_w + btn_w + 26, max(base.height(), 28))

    def enterEvent(self, event):
        if self._hover_text and callable(self._on_hover):
            self._on_hover(self._hover_text)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._hover_text and callable(self._on_unhover):
            self._on_unhover()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and callable(self._on_toggle):
            self._on_toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)


def _chip_stylesheet(accent_color: str, *, active: bool, excluded_style: bool = False) -> str:
    t = tokens()
    is_dark = bool(t.get('is_dark', False))
    fs = max(12, font_size() - 1)
    if not active:
        return (
            f"QPushButton {{ background: transparent; color: {t['muted']}; "
            f"border: 1px dashed {t['border']}; border-left: 3px solid {rgba(accent_color, 0.38)}; border-radius: 7px; "
            f"padding: 4px 9px; text-decoration: line-through; min-height: 22px; text-align: left; font-size: {fs}px; }}"
            f"QPushButton:hover {{ border-color: {accent_color}; color: {t['fg']}; }}"
        )
    if excluded_style:
        return (
            f"QPushButton {{ background: {t['surface2']}; color: {t['muted']}; "
            f"border: 1px solid {t['border']}; border-radius: 7px; padding: 3px 9px; min-height: 22px; font-size: {fs}px; }}"
            f"QPushButton:hover {{ border-color: {accent_color}; color: {t['fg']}; }}"
        )
    bg_a = 0.13 if is_dark else 0.09
    hv_a = 0.22 if is_dark else 0.16
    return (
        f"QPushButton {{ background: {rgba(accent_color, bg_a)}; color: {t['fg']}; "
        f"border: 1px solid {rgba(accent_color, 0.34)}; border-left: 3px solid {accent_color}; "
        f"border-radius: 7px; padding: 4px 9px; min-height: 22px; text-align: left; font-size: {fs}px; }}"
        f"QPushButton:hover {{ background: {rgba(accent_color, hv_a)}; border-color: {rgba(accent_color, 0.62)}; border-left: 3px solid {accent_color}; }}"
    )


class VlmSettingsDialog(QDialog):
    """6종 VLM 백엔드(클라우드·로컬), API 키(DPAPI 격리), 보강 옵션을 관리하는 대화상자."""

    def __init__(self, owner, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setWindowTitle('VLM 심층 보강 설정 (클라우드 · 로컬)')
        self.settings = merge_vlm_settings(owner.vlm_settings)
        self.secrets = load_vlm_secrets(owner.store.root, valid_providers=set(VLM_PROVIDER_SET))
        self._undecryptable_providers = list_undecryptable_providers(
            owner.store.root, valid_providers=set(VLM_PROVIDER_SET)
        )
        self.draft_profiles = copy.deepcopy(self.settings['profiles'])
        self.draft_secrets = dict(self.secrets)
        self._dirty_secret_providers: set[str] = set()
        self._current_provider = self.settings['active_provider']
        self._probe_job = None
        self._probe_seq = 0

        outer = QVBoxLayout(self)
        page = QWidget()
        layout = QFormLayout(page)
        layout.setContentsMargins(0, 0, 16, 0)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        outer.addWidget(area, 1)

        def note(text: str) -> QLabel:
            lbl = caption(text)
            lbl.setWordWrap(True)
            return lbl

        layout.addRow(caption('1. VLM 백엔드 연결', 'section'))
        layout.addRow(note(
            '기존 태그를 앵커로 삼아 태그만으로 잡기 어려운 재질·조명·손동작·표정·배경 디테일을 자연어로 보강합니다. '
            'API 키는 DB와 분리된 로컬 비밀 파일(Windows DPAPI 암호화)에만 보관합니다.'
        ))

        self.provider_combo = QComboBox()
        for pid in VLM_PROVIDER_ORDER:
            self.provider_combo.addItem(VLM_PROVIDER_METAS[pid]['label'], pid)
        self.provider_combo.setCurrentIndex(max(0, self.provider_combo.findData(self._current_provider)))
        layout.addRow('활성 백엔드', self.provider_combo)

        self.provider_desc = note('')
        layout.addRow('', self.provider_desc)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText('https://... 또는 http://localhost:11434/v1')
        layout.addRow('API Base URL', self.base_url_edit)

        self.http_warn = note('주의: 원격 서버에 암호화되지 않은 http:// 연결을 사용 중입니다. API 키 전송 시 https://를 권장합니다.')
        self.http_warn.setStyleSheet('color: #d97706;')
        self.http_warn.hide()
        layout.addRow('', self.http_warn)

        self.model_edit = QLineEdit()
        self.fetch_models_btn = button('목록 조회', self._fetch_models)
        layout.addRow('모델 ID', bar((self.model_edit, 1), self.fetch_models_btn))

        self.model_list_combo = QComboBox()
        self.model_list_combo.hide()
        self.model_list_combo.activated.connect(self._apply_fetched_model)
        layout.addRow('', self.model_list_combo)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText('API 키 입력 (로컬 Ollama/LM Studio는 비워도 됩니다)')
        self.toggle_key_btn = button('보기', self._toggle_key_visibility)
        self.clear_key_btn = button('삭제', self._clear_current_key)
        layout.addRow('API 키', bar((self.api_key_edit, 1), self.toggle_key_btn, self.clear_key_btn))

        self.test_btn = button('연결 테스트', self._test_connection)
        self.probe_status = note('')
        layout.addRow('', bar(self.test_btn, None))
        layout.addRow('', self.probe_status)

        layout.addRow(caption('2. 보강 출력 옵션', 'section'))
        self.style_combo = QComboBox()
        self.style_combo.addItem('간결한 구문형 (추천 · 하이브리드)', 'phrases')
        self.style_combo.addItem('자연어 문장형 (서술형)', 'sentences')
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(self.settings['style'])))
        layout.addRow('자연어 문체', self.style_combo)

        self.depth_combo = QComboBox()
        self.depth_combo.addItem('간결 (2~4개)', 'concise')
        self.depth_combo.addItem('표준 (4~7개 · 추천)', 'standard')
        self.depth_combo.addItem('심층 (7~12개)', 'detailed')
        self.depth_combo.setCurrentIndex(max(0, self.depth_combo.findData(self.settings['depth'])))
        layout.addRow('보강 강도', self.depth_combo)

        self.max_dim_combo = QComboBox()
        self.max_dim_combo.addItem('768px (빠름 · 절약)', 768)
        self.max_dim_combo.addItem('1024px (균형 · 추천)', 1024)
        self.max_dim_combo.addItem('1536px (고세부 디테일)', 1536)
        self.max_dim_combo.setCurrentIndex(max(0, self.max_dim_combo.findData(self.settings['max_dimension'])))
        layout.addRow('전송 최대 해상도', self.max_dim_combo)

        self.reasoning_combo = QComboBox()
        self.reasoning_combo.addItem('자동 (모델 기본값)', 'auto')
        self.reasoning_combo.addItem('낮음 (low · 빠름/절약)', 'low')
        self.reasoning_combo.addItem('보통 (medium · 균형)', 'medium')
        self.reasoning_combo.addItem('높음 (high · 심층)', 'high')
        self.reasoning_combo.setCurrentIndex(max(0, self.reasoning_combo.findData(self.settings['reasoning_effort'])))
        layout.addRow('추론 강도', self.reasoning_combo)

        self.weight_spin = QDoubleSpinBox()
        self.weight_spin.setRange(0.1, 2.0)
        self.weight_spin.setSingleStep(0.1)
        self.weight_spin.setDecimals(1)
        self.weight_spin.setValue(normalize_vlm_weight(self.settings['weight']))
        layout.addRow('기본 전체 가중치', self.weight_spin)

        self.include_korean_check = QCheckBox('V5 보강 시 한글 번역(ko) 동시 수신')
        self.include_korean_check.setChecked(bool(self.settings.get('include_korean', True)))
        self.include_korean_check.setToolTip('V5 보강 결과를 받을 때 자연스러운 한글 번역을 함께 수신해 칩과 하단 대조 바에 표시합니다.')
        layout.addRow('한글 번역', self.include_korean_check)

        self.custom_edit = QPlainTextEdit(self.settings.get('custom_instruction', ''))
        self.custom_edit.setPlaceholderText('예: 의상 원단 질감, 반사광, 손가락 위치 디테일에 특히 집중해 줘 (최대 600자)')
        self.custom_edit.setMaximumHeight(76)
        layout.addRow('추가 지시문', self.custom_edit)

        self.fallback_hint = note('')
        layout.addRow('', self.fallback_hint)

        clear_cache_btn = button('VLM 영구 캐시 비우기…', self._clear_vlm_cache)
        layout.addRow('캐시 관리', bar(clear_cache_btn, None))

        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText('저장')
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        controls.accepted.connect(self._save_and_accept)
        controls.rejected.connect(self.reject)
        outer.addWidget(controls)

        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        self.base_url_edit.textChanged.connect(self._update_http_warning)
        self.api_key_edit.textChanged.connect(self._on_api_key_edited)
        self._load_provider_fields(self._current_provider)
        self._update_fallback_hint()

        on_grid(self)
        fit_to_screen(self, 660, 680, margin_y=60)

    def _stash_current_provider(self):
        pid = self._current_provider
        self.draft_profiles[pid] = {
            'base_url': self.base_url_edit.text().strip(),
            'model': self.model_edit.text().strip(),
        }
        key_val = self.api_key_edit.text().strip()
        if key_val:
            self.draft_secrets[pid] = key_val
        else:
            self.draft_secrets.pop(pid, None)

    def _load_provider_fields(self, pid: str):
        meta = VLM_PROVIDER_METAS[pid]
        prof = self.draft_profiles.get(pid) or {'base_url': meta['default_base_url'], 'model': meta['default_model']}
        self.provider_desc.setText(meta['description'])
        self.base_url_edit.setText(prof.get('base_url', ''))
        self.model_edit.setText(prof.get('model', ''))
        self.model_edit.setPlaceholderText(meta['model_placeholder'])
        self.api_key_edit.blockSignals(True)
        self.api_key_edit.setText(self.draft_secrets.get(pid, ''))
        self.api_key_edit.blockSignals(False)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.toggle_key_btn.setText('보기')
        self.model_list_combo.hide()
        self.model_list_combo.clear()
        self.probe_status.setText('')
        self._update_http_warning()
        self._update_fallback_hint()

    def _on_provider_changed(self):
        self._stash_current_provider()
        self._probe_seq += 1
        if self._probe_job and self._probe_job.isRunning():
            self._probe_job.requestInterruption()
        self._current_provider = self.provider_combo.currentData()
        self._load_provider_fields(self._current_provider)

    def _update_http_warning(self):
        self.http_warn.setVisible(is_insecure_remote_http_url(self.base_url_edit.text()))

    def _update_fallback_hint(self):
        tmp = dict(self.settings)
        tmp['profiles'] = copy.deepcopy(self.draft_profiles)
        tmp['profiles'][self._current_provider] = {
            'base_url': self.base_url_edit.text().strip(),
            'model': self.model_edit.text().strip(),
        }
        fb = find_configured_local_fallback_provider(self._current_provider, tmp, self.draft_secrets)
        if fb:
            self.fallback_hint.setText(
                f"로컬 폴백 준비됨: 클라우드 안전 필터 거절 시 {VLM_PROVIDER_METAS[fb]['short_label']}로 즉시 재시도할 수 있습니다."
            )
        elif VLM_PROVIDER_METAS[self._current_provider]['kind'] == 'cloud':
            self.fallback_hint.setText('팁: 로컬 Ollama 또는 LM Studio 모델도 함께 설정해 두면 클라우드 거절 시 1클릭으로 재시도할 수 있습니다.')
        else:
            self.fallback_hint.setText('로컬 백엔드는 API 키와 외부 업로드 없이 내 PC에서 직접 실행됩니다.')

    def _toggle_key_visibility(self):
        hidden = self.api_key_edit.echoMode() == QLineEdit.EchoMode.Password
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)
        self.toggle_key_btn.setText('숨기기' if hidden else '보기')

    def _on_api_key_edited(self):
        self._dirty_secret_providers.add(self._current_provider)

    def _clear_current_key(self):
        self.api_key_edit.blockSignals(True)
        self.api_key_edit.clear()
        self.api_key_edit.blockSignals(False)
        self.draft_secrets.pop(self._current_provider, None)
        self._dirty_secret_providers.add(self._current_provider)
        self.probe_status.setText('현재 백엔드 API 키 입력을 비웠습니다(저장 시 반영).')

    def _apply_fetched_model(self):
        model_id = self.model_list_combo.currentData()
        if isinstance(model_id, str) and model_id:
            self.model_edit.setText(model_id)

    def _start_probe(self, action_kind: str):
        if self._probe_job and self._probe_job.isRunning():
            return
        self._stash_current_provider()
        pid = self._current_provider
        prof = self.draft_profiles[pid]
        api_key = self.draft_secrets.get(pid, '')
        self._probe_seq += 1
        req_seq = self._probe_seq
        self.fetch_models_btn.setEnabled(False)
        self.test_btn.setEnabled(False)
        self.probe_status.setText('모델 목록을 조회하는 중…' if action_kind == 'models' else '연결을 테스트하는 중…')
        from .vlm_batch import VlmProbeJob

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

        def on_done(payload):
            if req_seq != self._probe_seq or pid != self._current_provider or not self.isVisible():
                return
            if action_kind == 'models':
                models = payload if isinstance(payload, list) else []
                self.model_list_combo.clear()
                if not models:
                    self.model_list_combo.hide()
                    self.probe_status.setText('사용 가능한 모델을 찾지 못했습니다. 모델 ID를 직접 입력하세요.')
                    return
                self.model_list_combo.addItem(f'조회된 모델 {len(models)}개 중 선택…', '')
                for name in models:
                    self.model_list_combo.addItem(name, name)
                self.model_list_combo.show()
                if not self.model_edit.text().strip():
                    self.model_edit.setText(models[0])
                self.probe_status.setText(f'모델 {len(models)}개 조회 완료.')
            else:
                elapsed = payload.get('elapsed_ms', 0) if isinstance(payload, dict) else 0
                model_name = payload.get('model', prof['model']) if isinstance(payload, dict) else prof['model']
                self.probe_status.setText(f'연결 성공 · {model_name} ({elapsed} ms)')

        def on_fail(msg: str):
            if req_seq != self._probe_seq or pid != self._current_provider or not self.isVisible():
                return
            self.probe_status.setText(f'실패: {msg}')

        def on_finish():
            if hasattr(self.owner, 'jobs') and job in self.owner.jobs:
                self.owner.jobs.remove(job)
            if self._probe_job is job:
                self._probe_job = None
            try:
                self.fetch_models_btn.setEnabled(True)
                self.test_btn.setEnabled(True)
            except RuntimeError:
                pass
            job.deleteLater()

        job.done.connect(on_done)
        job.failed.connect(on_fail)
        job.finished.connect(on_finish)
        job.start()

    def _fetch_models(self):
        self._start_probe('models')

    def _test_connection(self):
        self._start_probe('test')

    def _clear_vlm_cache(self):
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
        self.probe_status.setText(f'VLM 영구 캐시 {removed}건을 비웠습니다.')

    def _save_and_accept(self):
        self._stash_current_provider()
        pid = self._current_provider
        # 비활성 백엔드까지 모든 프로필 URL과 API 키 형식을 검증해 쿼리 내 키 유입·평문 저장을 차단합니다.
        validated_profiles = {}
        for prov_id in VLM_PROVIDER_ORDER:
            prof = self.draft_profiles.get(prov_id) or {}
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
                    return
            else:
                norm_url = ''
            validated_profiles[prov_id] = {
                'base_url': norm_url,
                'model': str(prof.get('model', '')).strip(),
            }
            if prov_id in self._undecryptable_providers and prov_id not in self._dirty_secret_providers:
                orig_url = str((self.settings.get('profiles') or {}).get(prov_id, {}).get('base_url', '')).strip()
                if vlm_url_origin(norm_url) != vlm_url_origin(orig_url):
                    QMessageBox.warning(
                        self,
                        '다른 계정의 API 키 보호',
                        f"{VLM_PROVIDER_METAS[prov_id]['short_label']}에는 다른 Windows 계정으로 암호화된 API 키가 남아 있습니다.\n"
                        '서버 주소나 프로토콜(http/https)·포트를 변경하면 해당 키가 안전하지 않은 대상으로 전송될 수 있으므로, 먼저 키를 삭제하거나 새 키를 입력한 뒤 저장하세요.',
                    )
                    return
            raw_key = self.draft_secrets.get(prov_id, '')
            if raw_key:
                try:
                    validate_vlm_api_key_format(raw_key, prov_id)
                except VlmError as exc:
                    QMessageBox.warning(self, 'VLM API 키 확인', f"{VLM_PROVIDER_METAS[prov_id]['short_label']}: {exc}")
                    return

        next_settings = merge_vlm_settings({
            'active_provider': pid,
            'profiles': validated_profiles,
            'style': self.style_combo.currentData(),
            'depth': self.depth_combo.currentData(),
            'max_dimension': self.max_dim_combo.currentData(),
            'reasoning_effort': self.reasoning_combo.currentData(),
            'weight': self.weight_spin.value(),
            'line_break_mode': self.settings.get('line_break_mode', 'weight'),
            'include_korean': self.include_korean_check.isChecked(),
            'custom_instruction': self.custom_edit.toPlainText()[:600],
        })
        sec_file = secrets_path(self.owner.store.root)
        sec_file_existed = sec_file.exists()
        prev_sec_bytes: Optional[bytes] = None
        wrote_secrets = False
        if self._dirty_secret_providers:
            if sec_file_existed:
                try:
                    prev_sec_bytes = sec_file.read_bytes()
                except OSError as exc:
                    QMessageBox.critical(self, 'API 키 파일 읽기 실패', f'기존 비밀 파일을 읽을 수 없어 저장을 중단했습니다: {exc}')
                    return
            try:
                save_vlm_secrets(
                    self.owner.store.root,
                    self.draft_secrets,
                    valid_providers=set(VLM_PROVIDER_SET),
                    merge_providers=set(self._dirty_secret_providers),
                )
                wrote_secrets = True
            except Exception as exc:
                QMessageBox.critical(self, 'API 키 암호화 저장 실패', str(exc))
                return
        try:
            self.owner.store.state('vlm_settings', next_settings)
        except Exception as exc:
            # SQLite 설정 저장 실패 시 비밀 파일을 직전 상태로 롤백해 주소-키 불일치를 방지합니다.
            if wrote_secrets:
                try:
                    if prev_sec_bytes is not None:
                        import os, uuid as _uuid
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
            return
        self.owner.vlm_settings = next_settings
        self.owner._sync_vlm_weight_controls()
        self.owner._update_vlm_controls_state()
        self.accept()

    def _stop_probe_if_running(self):
        self._probe_seq += 1
        if self._probe_job and self._probe_job.isRunning():
            self._probe_job.requestInterruption()

    def done(self, result):
        self._stop_probe_if_running()
        super().done(result)

    def closeEvent(self, event):
        self._stop_probe_if_running()
        super().closeEvent(event)


class TaggingMixin:
    """Studio 메인 창에 태깅(WD v3 + TagOrganizer 시맨틱 프리셋 + VLM 6종 심층 보강) 탭을 제공합니다."""

    def build_tagging_tab(self) -> QWidget:
        self.tag_format = merge_tag_format_settings(self.store.state('tag_format'))
        self.vlm_settings = merge_vlm_settings(self.store.state('vlm_settings'))
        self.vlm_result: Optional[dict] = None
        self.disabled_tag_names: set[str] = set()
        self.included_tag_names: set[str] = set()
        self.disabled_vlm_ids: set[str] = set()
        self.vlm_item_weights: dict[str, float] = {}
        self._vlm_drawer_item_id: Optional[str] = None
        self.tag_compare_mode: str = 'ai'
        self.vlm_busy = False
        self.vlm_job = None
        self.vlm_single_job = None
        self.vlm_batch_job = None
        self._vlm_generation = 0
        self._last_vlm_refusal_provider: Optional[str] = None
        self._tag_pack = None
        self._tag_pack_checked = False
        self._last_partition: Optional[dict] = None
        self._last_ai_partition: Optional[dict] = None
        self._pending_excluded_tags: list = []
        self._excluded_rendered = False
        self._classifications_cache_key = None
        self._classifications_cache: dict = {}
        self._syncing_tag_ui = False
        saved_app = self.store.state('appearance') or {}
        self.tag_lang_mode = saved_app.get('tag_lang', 'en') if saved_app.get('tag_lang') in ('en', 'both', 'ko') else 'en'

        tags = QWidget()
        tl = QVBoxLayout(tags)
        tl.setContentsMargins(4, 8, 8, 12)
        tl.setSpacing(8)

        # ── 호환 상태 모델 위젯 (실제 설정은 통합 설정 허브의 'AI 태깅 (WD v3)' 탭에서 편집) ──
        self._hidden_tag_controls = QWidget(tags)
        self._hidden_tag_controls.hide()
        self.model_path = QLineEdit(self._initial_model_path(), self._hidden_tag_controls)
        self.model_path.setPlaceholderText('WD v3 모델 폴더')
        self.precision = QComboBox(self._hidden_tag_controls)
        self.precision.addItem('FP32 · 기본 / CPU·CUDA', 'fp32')
        self.precision.addItem('FP16 · CUDA 혼합 정밀도', 'fp16')
        self.precision.addItem('BF16 · 지원 CUDA GPU', 'bf16')
        self.precision.currentIndexChanged.connect(self.refresh_saved_tags)
        self.batch_size = QSpinBox(self._hidden_tag_controls)
        self.batch_size.setRange(1, 16)
        self.batch_size.setValue(4)

        self.threshold = QDoubleSpinBox(self._hidden_tag_controls)
        self.threshold.setRange(0, 1)
        self.threshold.setSingleStep(0.05)
        self.threshold.setValue(float(self.tag_format.get('general_threshold', 0.35)))
        self.char_threshold = QDoubleSpinBox(self._hidden_tag_controls)
        self.char_threshold.setRange(0, 1)
        self.char_threshold.setSingleStep(0.05)
        self.char_threshold.setValue(float(self.tag_format.get('character_threshold', 0.75)))

        self.preset_combo = QComboBox(self._hidden_tag_controls)
        for preset in EXTRACTION_PRESETS:
            self.preset_combo.addItem(preset['label'], preset['id'])
        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(self.tag_format['extraction_preset'])))

        self.syntax_combo = QComboBox(self._hidden_tag_controls)
        for sid, label, tip in SYNTAX_MODES:
            self.syntax_combo.addItem(label, sid)
            self.syntax_combo.setItemData(self.syntax_combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.syntax_combo.setCurrentIndex(max(0, self.syntax_combo.findData(self.tag_format['syntax_mode'])))

        # ── 카드 1: AI 태깅 · V5 보강 액션 카드 ──
        action_card = CardFrame(margins=(10, 8, 10, 8), spacing=6)
        self.tag_wd_pill = StatusPill('WD 미설정', 'idle', clickable=True)
        self.tag_wd_pill.clicked.connect(lambda: self.open_settings('tagging'))
        self.tag_vlm_pill = StatusPill('VLM 미설정', 'idle', clickable=True)
        self.tag_vlm_pill.clicked.connect(lambda: self.open_settings('vlm'))
        self.vlm_provider_badge = self.tag_vlm_pill
        self.vlm_settings_button = button('설정', lambda: self.open_settings('vlm'))
        ghost(self.vlm_settings_button, True)
        decorate(self.vlm_settings_button, 'settings')
        self.vlm_settings_button.setToolTip('WD v3 태거 및 VLM 심층 보강 설정 열기')
        action_card.add(bar(self.tag_wd_pill, self.tag_vlm_pill, None, self.vlm_settings_button))

        self.tag_button = button('원본 태깅', self.run_tags, True)
        decorate(self.tag_button, 'tag')
        self.vlm_button = button('V5 보강', self.run_vlm)
        self.vlm_button.setProperty('vlm', True)
        decorate(self.vlm_button, 'sparkle')
        self.vlm_button.setToolTip('클라우드 또는 로컬 VLM으로 태그가 놓친 재질·조명·표정·배경 디테일을 자연어로 보강합니다.')
        self.batch_button = button('일괄 태깅', self.run_selected_tags)
        self.queue_button = QPushButton('대기열')
        queue_menu = QMenu(self.queue_button)
        queue_menu.addAction('선택 이미지 일괄 태깅', self.run_selected_tags)
        queue_menu.addAction('선택 이미지 일괄 VLM 보강…', self.run_selected_vlm)
        queue_menu.addSeparator()
        queue_menu.addAction('선택 이미지를 태깅 대기열에 추가', self.enqueue_selected)
        queue_menu.addAction('태깅 대기열 관리…', self.open_queue)
        queue_menu.addSeparator()
        queue_menu.addAction('WD v3 모델 폴더 설정…', lambda: self.open_settings('tagging'))
        queue_menu.addAction('VLM 백엔드·API 키 설정…', lambda: self.open_settings('vlm'))
        queue_menu.addAction('태깅 모델 메모리 해제', self.unload_tagger)
        self.queue_button.setMenu(queue_menu)
        action_card.add(flow(self.tag_button, self.vlm_button, self.batch_button, self.queue_button, spacing=6))

        self.vlm_scope_combo = QComboBox()
        self.vlm_scope_combo.addItem('VLM 대상: 원본 전체', 'source')
        self.vlm_scope_combo.addItem('VLM 대상: 현재 작업본(크롭 반영)', 'current')
        self.vlm_scope_combo.setToolTip('크롭·회전된 현재 작업본 영역만 VLM으로 집중 분석할 수 있습니다.')
        action_card.add(self.vlm_scope_combo)

        # 진행률 / 취소 행 (WD 또는 VLM 진행 시 표시)
        self.cancel_button = button('취소', self._cancel_active_tag_or_vlm)
        self.cancel_button.setProperty('danger', True)
        self.cancel_button.setEnabled(False)
        self.tag_progress = QProgressBar()
        self.tag_progress.setRange(0, 1)
        self.tag_progress.setValue(0)
        self.tag_progress_row = bar((self.tag_progress, 1), self.cancel_button)
        self.tag_progress_row.hide()
        action_card.add(self.tag_progress_row)
        tl.addWidget(action_card)

        # 클라우드 안전 필터 거절 시 로컬 폴백 배너
        self.vlm_refusal_banner = CardFrame(variant='warn')
        self.vlm_refusal_label = QLabel('')
        self.vlm_refusal_label.setWordWrap(True)
        self.vlm_fallback_btn = button('로컬 VLM으로 재시도', self._retry_vlm_with_local_fallback, True)
        self.vlm_refusal_close_btn = button('닫기', lambda: self.vlm_refusal_banner.hide())
        self.vlm_refusal_banner.add(self.vlm_refusal_label, bar(self.vlm_fallback_btn, self.vlm_refusal_close_btn, None))
        self.vlm_refusal_banner.hide()
        tl.addWidget(self.vlm_refusal_banner)

        # ── 카드 2: 접이식 임계값 조절 카드 (booru-tag-extractor 슬라이더 패턴) ──
        self.threshold_card = self.add_section(tl, 'tag_thresholds', '임계값 조절', expanded=False)
        self.general_slider = SliderField(
            'General 임계값', 0.0, 1.0, 0.01, self.threshold.value(), decimals=2, default_value=0.35
        )
        self.char_slider = SliderField(
            'Character 임계값', 0.0, 1.0, 0.01, self.char_threshold.value(), decimals=2, default_value=0.75
        )
        self.threshold_card.add(self.general_slider, self.char_slider)

        self._threshold_drag_timer = QTimer(self)
        self._threshold_drag_timer.setSingleShot(True)
        self._threshold_drag_timer.setInterval(90)
        self._threshold_drag_timer.timeout.connect(self._on_tag_controls_changed)

        def _sync_threshold_summary():
            self.threshold_card.set_summary(f'General {self.threshold.value():.2f} · Character {self.char_threshold.value():.2f}')

        def _from_general_slider(val: float):
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                self.threshold.setValue(val)
            finally:
                self._syncing_tag_ui = False
            _sync_threshold_summary()
            self._threshold_drag_timer.start()

        def _from_char_slider(val: float):
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                self.char_threshold.setValue(val)
            finally:
                self._syncing_tag_ui = False
            _sync_threshold_summary()
            self._threshold_drag_timer.start()

        def _from_spin_threshold():
            if self._syncing_tag_ui:
                return
            self._threshold_drag_timer.stop()
            self._syncing_tag_ui = True
            try:
                self.general_slider.set_value(self.threshold.value(), emit=False)
                self.char_slider.set_value(self.char_threshold.value(), emit=False)
            finally:
                self._syncing_tag_ui = False
            _sync_threshold_summary()
            self._on_tag_controls_changed()

        self.general_slider.valueChanged.connect(_from_general_slider)
        self.char_slider.valueChanged.connect(_from_char_slider)
        self.threshold.valueChanged.connect(_from_spin_threshold)
        self.char_threshold.valueChanged.connect(_from_spin_threshold)
        _sync_threshold_summary()

        # ── 카드 3: 추출 프리셋 4분할 & 문법/언어 컨트롤 카드 ──
        controls_card = CardFrame(margins=(10, 8, 10, 8), spacing=7)
        self.preset_seg = SegmentedBar([(p['id'], p['label'], p['description']) for p in EXTRACTION_PRESETS])
        self.preset_seg.set_current_data(self.preset_combo.currentData())
        controls_card.add(self.preset_seg)

        def _from_preset_seg(pid):
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                idx = self.preset_combo.findData(pid)
                if idx >= 0:
                    self.preset_combo.setCurrentIndex(idx)
            finally:
                self._syncing_tag_ui = False
            self._on_tag_controls_changed()

        def _from_preset_combo():
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                self.preset_seg.set_current_data(self.preset_combo.currentData())
            finally:
                self._syncing_tag_ui = False
            self._on_tag_controls_changed()

        self.preset_seg.currentDataChanged.connect(_from_preset_seg)
        self.preset_combo.currentIndexChanged.connect(_from_preset_combo)

        self.syntax_seg = SegmentedBar([(sid, label, tip) for sid, label, tip in SYNTAX_MODES], compact=True)
        self.syntax_seg.set_current_data(self.syntax_combo.currentData())

        def _from_syntax_seg(sid):
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                idx = self.syntax_combo.findData(sid)
                if idx >= 0:
                    self.syntax_combo.setCurrentIndex(idx)
            finally:
                self._syncing_tag_ui = False
            self._on_tag_controls_changed()

        def _from_syntax_combo():
            if self._syncing_tag_ui:
                return
            self._syncing_tag_ui = True
            try:
                self.syntax_seg.set_current_data(self.syntax_combo.currentData())
            finally:
                self._syncing_tag_ui = False
            self._on_tag_controls_changed()

        self.syntax_seg.currentDataChanged.connect(_from_syntax_seg)
        self.syntax_combo.currentIndexChanged.connect(_from_syntax_combo)

        self.lang_seg = SegmentedBar(
            [
                ('en', 'EN', '영문 원문으로 태그 칩 표시'),
                ('both', '한·영', '한글과 영문을 함께 표시'),
                ('ko', '한글', '오프라인 한글 사전으로 태그 칩 표시 (복사는 항상 영문)'),
            ],
            compact=True,
        )
        self.lang_seg.set_current_data(self.tag_lang_mode)
        self.lang_seg.currentDataChanged.connect(self._on_tag_lang_changed)

        self.design_props_check = QCheckBox('+ 소품·무기')
        self.design_props_check.setChecked(bool(self.tag_format.get('include_design_props', False)))
        self.design_props_check.toggled.connect(self._on_tag_controls_changed)

        self.reset_toggles_btn = button('선택 복원', self._reset_tag_toggles)
        self.reset_toggles_btn.setProperty('link', True)
        self.reset_toggles_btn.setProperty('_flow_align_right', True)

        self.options_flow = flow(self.syntax_seg, self.lang_seg, self.design_props_check, self.reset_toggles_btn, spacing=6)
        controls_card.add(self.options_flow)

        self.tag_pack_notice = caption('', 'muted')
        self.tag_pack_notice.setWordWrap(True)
        self.tag_pack_notice.setStyleSheet('color: #f59e0b;')
        self.tag_pack_notice.hide()
        controls_card.add(self.tag_pack_notice)

        self.raw_cat_row = Flow(6)
        self.raw_cat_checks: dict[str, QCheckBox] = {}
        for cat in TAG_CATEGORIES:
            chk = QCheckBox(CATEGORY_LABELS[cat])
            chk.setChecked(bool(self.tag_format['enabled_categories'].get(cat, cat not in ('meta', 'rating'))))
            chk.toggled.connect(self._on_tag_controls_changed)
            self.raw_cat_checks[cat] = chk
            self.raw_cat_row.add(chk)
        controls_card.add(self.raw_cat_row)
        tl.addWidget(controls_card)

        # ── 카드 4: 복사 프롬프트 카드 (시맨틱 컬러 하이라이트 + 드래그 리사이즈 그립) ──
        copy_card = CardFrame(variant='accent', margins=(10, 8, 10, 4), spacing=6)
        preview_head_label = QLabel('복사 프롬프트')
        preview_head_label.setProperty('role', 'cardTitle')
        self.tag_preview_count = QLabel('태그 0개')
        self.tag_preview_count.setProperty('role', 'countPill')

        self.line_break_check = QCheckBox('줄바꿈')
        self.line_break_check.setToolTip('카테고리/섹션별 줄바꿈 적용')
        self.line_break_check.setChecked(bool(self.tag_format.get('line_break_by_category', True)))
        self.line_break_check.toggled.connect(self._on_tag_controls_changed)

        self.copy_main_btn = button('태그 복사', self._copy_tag_prompt_with_feedback, True)
        decorate(self.copy_main_btn, 'copy')
        append_btn = button('작업 칸 추가', self.append_tags)
        append_btn.setToolTip('선택한 태그(또는 현재 조합 프롬프트)를 작업 프롬프트 끝에 추가')
        self.view_mode_btn = button('목록 보기', self._toggle_tag_view_mode)
        self.view_mode_btn.setCheckable(True)
        ghost(self.view_mode_btn, True)

        tag_more = QPushButton('더 보기')
        ghost(tag_more, True)
        tag_more.setToolTip('복사 형식 및 내보내기 옵션')
        more_tags = QMenu(tag_more)
        more_tags.addAction('노트에 저장…', self.save_image_to_note)
        more_tags.addAction('현재 추정 태그 JSON 내보내기…', self.export_tags)
        more_tags.addSeparator()
        self.act_underscore = more_tags.addAction('밑줄 → 공백 (_ → 공백)')
        self.act_underscore.setCheckable(True)
        self.act_underscore.setChecked(bool(self.tag_format.get('replace_underscores', True)))
        self.act_underscore.toggled.connect(self._on_tag_controls_changed)
        self.act_trailing_comma = more_tags.addAction('끝 쉼표(,) 붙이기')
        self.act_trailing_comma.setCheckable(True)
        self.act_trailing_comma.setChecked(bool(self.tag_format.get('trailing_comma', True)))
        self.act_trailing_comma.toggled.connect(self._on_tag_controls_changed)
        self.act_space_sep = more_tags.addAction('공백 구분 사용 (끄면 쉼표 구분)')
        self.act_space_sep.setCheckable(True)
        self.act_space_sep.setChecked(self.tag_format.get('separator') == 'space')
        self.act_space_sep.toggled.connect(self._on_tag_controls_changed)
        tag_more.setMenu(more_tags)

        copy_card.add(bar(preview_head_label, self.tag_preview_count, None, self.copy_main_btn))
        copy_card.add(flow(append_btn, self.line_break_check, self.view_mode_btn, tag_more, spacing=6))

        self.tag_preview = RichPromptPreview()
        copy_card.add(self.tag_preview)
        self.tag_preview_grip = ResizeGrip(self.tag_preview, min_h=72, max_h=380)
        copy_card.add(self.tag_preview_grip)
        tl.addWidget(copy_card)

        # ── 카드 5: VLM 심층 보강 결과 바이올렛 카드 ──
        self.vlm_card = CardFrame(variant='vlm', margins=(10, 8, 10, 8), spacing=6)
        self.vlm_meta_label = QLabel('V5 보강')
        self.vlm_meta_label.setProperty('role', 'cardTitle')
        self.vlm_linebreak_btn = button('', self._cycle_vlm_line_break_mode)
        self.vlm_linebreak_btn.setProperty('link', True)
        self.vlm_reset_item_weights_btn = button('개별 초기화', self._reset_vlm_item_weights)
        self.vlm_reset_item_weights_btn.setProperty('link', True)
        self.vlm_reset_item_weights_btn.hide()
        self.vlm_toggle_all_btn = button('전체 끄기', self._toggle_all_vlm_chips)
        self.vlm_toggle_all_btn.setProperty('link', True)
        self.vlm_copy_only_btn = button('보강만 복사', lambda: self.copy_text(self.vlm_only_text()))
        self.vlm_copy_only_btn.setProperty('link', True)
        self.vlm_regen_btn = button('다시 생성', lambda: self.run_vlm(force_refresh=True))
        self.vlm_regen_btn.setProperty('link', True)
        self.vlm_card.add(
            self.vlm_meta_label,
            flow(
                self.vlm_linebreak_btn,
                self.vlm_reset_item_weights_btn,
                self.vlm_toggle_all_btn,
                self.vlm_copy_only_btn,
                self.vlm_regen_btn,
            ),
        )

        self.vlm_weight_slider = QSlider(Qt.Orientation.Horizontal)
        self.vlm_weight_slider.setProperty('vlm', True)
        self.vlm_weight_slider.setRange(1, 20)
        self.vlm_weight_slider.setValue(int(round(normalize_vlm_weight(self.vlm_settings.get('weight', 1.0)) * 10)))
        self.vlm_weight_val = QLabel('1.0')
        self.vlm_weight_val.setProperty('role', 'summary')
        self.vlm_weight_val.setMinimumWidth(28)
        self.vlm_weight_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vlm_weight_dec_btn = button('−', lambda: self._step_vlm_weight(-1))
        self.vlm_weight_dec_btn.setFixedSize(24, 24)
        self.vlm_weight_dec_btn.setStyleSheet('padding: 0; font-weight: 700;')
        self.vlm_weight_inc_btn = button('+', lambda: self._step_vlm_weight(1))
        self.vlm_weight_inc_btn.setFixedSize(24, 24)
        self.vlm_weight_inc_btn.setStyleSheet('padding: 0; font-weight: 700;')
        self.vlm_weight_reset_btn = button('기본', lambda: self.vlm_weight_slider.setValue(10))
        self.vlm_weight_reset_btn.setFixedHeight(24)
        self.vlm_weight_reset_btn.setStyleSheet('padding: 0 7px; font-size: 12px;')
        self.vlm_weight_slider.valueChanged.connect(self._on_vlm_weight_changed)
        self.vlm_card.add(bar(
            caption('가중치', 'muted'),
            self.vlm_weight_dec_btn,
            (self.vlm_weight_slider, 1),
            self.vlm_weight_inc_btn,
            self.vlm_weight_val,
            self.vlm_weight_reset_btn,
        ))
        self.vlm_stale_hint = caption('', 'muted')
        self.vlm_stale_hint.setWordWrap(True)
        self.vlm_stale_hint.setStyleSheet('color: #fbbf24;')
        self.vlm_stale_hint.hide()
        self.vlm_card.add(self.vlm_stale_hint)
        self.vlm_chip_flow = Flow(6)
        self.vlm_card.add(self.vlm_chip_flow)

        # 개별 V5 문장 가중치 인라인 드로어 (칩 우측 가중치 배지 클릭 시 표시)
        self.vlm_item_weight_drawer = CardFrame(margins=(8, 6, 8, 6), spacing=5)
        self.vlm_drawer_title = ElidedLabel('')
        self.vlm_drawer_title.setProperty('role', 'summary')
        self.vlm_drawer_close_btn = button('닫기', self._close_vlm_item_drawer)
        self.vlm_drawer_close_btn.setProperty('link', True)
        self.vlm_item_weight_drawer.add(bar((self.vlm_drawer_title, 1), self.vlm_drawer_close_btn))
        self.vlm_item_slider = QSlider(Qt.Orientation.Horizontal)
        self.vlm_item_slider.setProperty('vlm', True)
        self.vlm_item_slider.setRange(1, 20)
        self.vlm_item_val = QLabel('1.0')
        self.vlm_item_val.setProperty('role', 'summary')
        self.vlm_item_val.setMinimumWidth(28)
        self.vlm_item_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.vlm_item_reset_btn = button('전체값 따르기', self._clear_current_vlm_item_weight)
        self.vlm_item_reset_btn.setFixedHeight(24)
        self.vlm_item_reset_btn.setStyleSheet('padding: 0 7px; font-size: 12px;')
        self.vlm_item_slider.valueChanged.connect(self._on_vlm_item_slider_changed)
        self.vlm_item_weight_drawer.add(bar(
            caption('개별 가중치', 'muted'),
            (self.vlm_item_slider, 1),
            self.vlm_item_val,
            self.vlm_item_reset_btn,
        ))
        preset_btns = []
        for pv in VLM_WEIGHT_PRESETS:
            pbtn = button(f'{pv:.1f}', lambda _checked=False, val=pv: self._apply_vlm_item_preset(val))
            pbtn.setFixedHeight(22)
            pbtn.setStyleSheet('padding: 0 7px; font-size: 12px;')
            preset_btns.append(pbtn)
        self.vlm_item_weight_drawer.add(flow(caption('프리셋', 'micro'), *preset_btns, spacing=4))
        self.vlm_item_weight_drawer.hide()
        self.vlm_card.add(self.vlm_item_weight_drawer)

        self.vlm_card.hide()
        tl.addWidget(self.vlm_card)

        # ── 카드 6: 시맨틱 태그 칩 카드 + 원본↔AI 비교 + 영구 제외 + 프리셋 제외 접이식 ──
        chips_card = CardFrame(margins=(10, 8, 10, 8), spacing=6)
        chips_title = QLabel('단부루 추출 태그')
        chips_title.setProperty('role', 'cardTitle')
        chips_hint = caption('호버: 한·영 · ×: 제외', 'micro')
        chips_card.add(bar(chips_title, None, chips_hint))

        # 원본 메타데이터 프롬프트 vs WD AI 추정 태그 비교 바 (원본 프롬프트가 있을 때만 자동 노출)
        self.tag_compare_seg = SegmentedBar(
            [
                ('ai', 'AI 추정', 'WD v3가 추정한 태그만 표시'),
                ('both', '일치', '원본 프롬프트와 AI 추정 모두에 존재하는 태그'),
                ('source_only', '원본만', '원본 프롬프트에는 있으나 AI가 잡지 못한 태그'),
                ('ai_only', 'AI만', '원본 프롬프트에 없지만 AI가 새로 포착한 태그'),
                ('union', '합집합', '원본 프롬프트와 AI 추정 태그 합집합'),
            ],
            compact=False,
        )
        self.tag_compare_seg.set_current_data('ai')
        self.tag_compare_seg.currentDataChanged.connect(self._on_tag_compare_mode_changed)
        self.tag_compare_seg.hide()
        chips_card.add(self.tag_compare_seg)

        self.tag_chips_host = QWidget()
        self.tag_chips_host.setProperty('keepGrid', True)
        self.tag_chips_layout = QVBoxLayout(self.tag_chips_host)
        self.tag_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.tag_chips_layout.setSpacing(6)
        chips_card.add(self.tag_chips_host)

        self.tag_list = HintListWidget(
            '아직 추정 태그가 없습니다.\n원본 태깅을 누르면 결과가 여기에 표시됩니다.'
        )
        self.tag_list.setMinimumHeight(120)
        self.tag_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tag_list.hide()
        chips_card.add(self.tag_list)

        self.exclude = QLineEdit(', '.join(self.tag_format.get('blacklist') or ()))
        self.exclude.setPlaceholderText('영구 제외 태그 (콤마 구분 · 칩 × 버튼 또는 우클릭 추가)')
        self.exclude.textChanged.connect(self._on_tag_controls_changed)
        chips_card.add(self.exclude)
        tl.addWidget(chips_card)

        self.excluded_section = Section('tag_excluded', '프리셋으로 제외됨', expanded=False, summary='클릭해 예외 포함', variant='subtle')
        self.excluded_flow = Flow(6)
        self.excluded_section.add(self.excluded_flow)
        self.excluded_section.toggled.connect(self._on_excluded_section_toggled)
        self.excluded_section.hide()
        tl.addWidget(self.excluded_section)

        self.tag_status = caption('WD v3 · GPU 자동 선택 · 임계값/프리셋 변경 시 재추론 없음', 'micro')
        self.tag_status.setWordWrap(True)
        tl.addWidget(self.tag_status)

        self.job_log = QPlainTextEdit()
        self.job_log.setReadOnly(True)
        self.job_log.setMaximumBlockCount(200)
        self.job_log.setMaximumHeight(95)
        self.job_log.setAccessibleName('일괄 처리 결과 / 오류')
        tl.addWidget(self.job_log)
        self.job_log.hide()
        self.job_log.textChanged.connect(lambda: self.job_log.setVisible(bool(self.job_log.toPlainText())))
        self.model_path.textChanged.connect(self._on_model_path_changed)
        tl.addStretch(1)

        tag_scroll = QScrollArea()
        tag_scroll.setWidgetResizable(True)
        tag_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tag_scroll.setWidget(tags)

        # 하단 고정 1줄 영↔한 즉시 대조 바 (스크롤 위치와 무관하게 0ms 반응)
        self.tag_hover_bar = QFrame()
        self.tag_hover_bar.setObjectName('tagHoverCompareBar')
        self.tag_hover_bar.setProperty('card', 'subtle')
        hover_lay = QHBoxLayout(self.tag_hover_bar)
        hover_lay.setContentsMargins(10, 5, 10, 5)
        hover_lay.setSpacing(6)
        self.tag_hover_label = ElidedLabel(_HOVER_BAR_DEFAULT)
        self.tag_hover_label.setProperty('role', 'micro')
        hover_lay.addWidget(self.tag_hover_label, 1)

        tab_root = QWidget()
        tab_root_lay = QVBoxLayout(tab_root)
        tab_root_lay.setContentsMargins(0, 0, 0, 0)
        tab_root_lay.setSpacing(4)
        tab_root_lay.addWidget(tag_scroll, 1)
        tab_root_lay.addWidget(self.tag_hover_bar)

        self._sync_vlm_weight_controls()
        self._sync_vlm_line_break_button()
        self._update_vlm_controls_state()
        self._update_preset_visibility()
        return tab_root

    def _on_model_path_changed(self):
        self.refresh_saved_tags()
        self._update_vlm_controls_state()
        if hasattr(self, 'update_header_status_pills'):
            self.update_header_status_pills()

    def _on_tag_lang_changed(self, lang_mode):
        if lang_mode not in ('en', 'both', 'ko'):
            return
        self.tag_lang_mode = lang_mode
        if hasattr(self, 'appearance') and isinstance(self.appearance, dict):
            self.appearance['tag_lang'] = lang_mode
            self.store.state('appearance', self.appearance)
        self.render_tags()

    def _copy_tag_prompt_with_feedback(self):
        text = self.combined_tag_prompt_text()
        if not text:
            return
        self.copy_text(text)
        self.copy_main_btn.setText('복사됨 ✓')
        QTimer.singleShot(1300, lambda: self.copy_main_btn.setText('태그 복사'))
        if hasattr(self, 'show_toast'):
            self.show_toast('조합된 태그 프롬프트를 클립보드에 복사했습니다.', duration_ms=2600)

    def _ensure_tag_pack(self):
        if not self._tag_pack_checked:
            self._tag_pack_checked = True
            self._tag_pack = load_bundled_tag_pack(self.store.root)
        return self._tag_pack

    def _current_tag_format_settings(self) -> dict:
        enabled = {cat: chk.isChecked() for cat, chk in self.raw_cat_checks.items()}
        return merge_tag_format_settings({
            'extraction_preset': self.preset_combo.currentData(),
            'include_design_props': self.design_props_check.isChecked(),
            'syntax_mode': self.syntax_combo.currentData(),
            'separator': 'space' if self.act_space_sep.isChecked() else 'comma',
            'trailing_comma': self.act_trailing_comma.isChecked(),
            'line_break_by_category': self.line_break_check.isChecked(),
            'replace_underscores': self.act_underscore.isChecked(),
            'general_threshold': self.threshold.value(),
            'character_threshold': self.char_threshold.value(),
            'enabled_categories': enabled,
            'blacklist': parse_blacklist_input(self.exclude.text()),
        })

    def _save_tag_format_settings(self):
        self.tag_format = self._current_tag_format_settings()
        self.store.state('tag_format', self.tag_format)

    def _update_preset_visibility(self):
        preset = self.preset_combo.currentData()
        self.design_props_check.setVisible(preset == 'character-design')
        self.raw_cat_row.setVisible(preset == 'raw-all')
        if hasattr(self, 'options_flow'):
            self.options_flow.arrange()
        if hasattr(self, 'raw_cat_row'):
            self.raw_cat_row.arrange()

    def _on_tag_controls_changed(self, *_args):
        self._update_preset_visibility()
        self._save_tag_format_settings()
        self.render_tags()

    def _toggle_tag_view_mode(self):
        list_mode = self.view_mode_btn.isChecked()
        self.view_mode_btn.setText('칩 보기' if list_mode else '목록 보기')
        self.tag_chips_host.setVisible(not list_mode)
        self.tag_list.setVisible(list_mode)

    def _reset_tag_toggles(self):
        self.disabled_tag_names.clear()
        self.included_tag_names.clear()
        self.render_tags()

    def _step_vlm_weight(self, delta: int):
        self.vlm_weight_slider.setValue(max(1, min(20, self.vlm_weight_slider.value() + delta)))

    def _sync_vlm_weight_controls(self):
        w = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        self.vlm_weight_slider.blockSignals(True)
        self.vlm_weight_slider.setValue(int(round(w * 10)))
        self.vlm_weight_slider.blockSignals(False)
        self.vlm_weight_val.setText(f'{w:.1f}')
        self.vlm_weight_reset_btn.setEnabled(abs(w - 1.0) > 1e-6)

    def _on_vlm_weight_changed(self, value: int):
        w = normalize_vlm_weight(value / 10.0)
        self.vlm_settings['weight'] = w
        self.store.state('vlm_settings', self.vlm_settings)
        self.vlm_weight_val.setText(f'{w:.1f}')
        self.vlm_weight_reset_btn.setEnabled(abs(w - 1.0) > 1e-6)
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _sync_vlm_line_break_button(self):
        mode = self.vlm_settings.get('line_break_mode', 'weight')
        if mode not in VLM_LINE_BREAK_MODES:
            mode = 'weight'
        if hasattr(self, 'vlm_linebreak_btn'):
            self.vlm_linebreak_btn.setText(VLM_LINE_BREAK_LABELS[mode])
            self.vlm_linebreak_btn.setToolTip(
                f"V5 줄바꿈 정책: {VLM_LINE_BREAK_DESCRIPTIONS[mode]}\n클릭하면 가중치별 → 줄마다 → 붙임 순으로 전환합니다."
            )

    def _cycle_vlm_line_break_mode(self):
        cur = self.vlm_settings.get('line_break_mode', 'weight')
        idx = VLM_LINE_BREAK_MODES.index(cur) if cur in VLM_LINE_BREAK_MODES else 0
        nxt = VLM_LINE_BREAK_MODES[(idx + 1) % len(VLM_LINE_BREAK_MODES)]
        self.vlm_settings['line_break_mode'] = nxt
        self.store.state('vlm_settings', self.vlm_settings)
        self._sync_vlm_line_break_button()
        self._refresh_tag_preview()

    def _set_hover_compare_text(self, text: Optional[str]):
        if not hasattr(self, 'tag_hover_label'):
            return
        self.tag_hover_label.setText(text if text else _HOVER_BAR_DEFAULT)

    def _on_tag_compare_mode_changed(self, mode):
        if mode not in ('ai', 'both', 'source_only', 'ai_only', 'union'):
            return
        self.tag_compare_mode = mode
        self.render_tags()

    def _open_vlm_item_drawer(self, item_id: str):
        if self._vlm_drawer_item_id == item_id:
            self._vlm_drawer_item_id = None
        else:
            self._vlm_drawer_item_id = item_id
        self._render_vlm_card()

    def _close_vlm_item_drawer(self):
        self._vlm_drawer_item_id = None
        self._render_vlm_card()

    def _sync_vlm_item_drawer(self):
        if not hasattr(self, 'vlm_item_weight_drawer'):
            return
        target_id = self._vlm_drawer_item_id
        items = (self.vlm_result or {}).get('items') or []
        entry = next((it for it in items if isinstance(it, dict) and str(it.get('id', '')) == target_id), None)
        if not target_id or entry is None:
            self._vlm_drawer_item_id = None
            self.vlm_item_weight_drawer.hide()
            return
        global_w = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        eff_w, is_ov = resolve_effective_vlm_weight(self.vlm_item_weights.get(target_id), global_w)
        cat_label = VLM_DETAIL_CATEGORY_LABELS.get(str(entry.get('category', 'general')), '디테일')
        snippet = str(entry.get('text', '')).strip()
        self.vlm_drawer_title.setText(f'[{cat_label}] {snippet}')
        self.vlm_item_slider.blockSignals(True)
        self.vlm_item_slider.setValue(int(round(eff_w * 10)))
        self.vlm_item_slider.blockSignals(False)
        self.vlm_item_val.setText(f'{eff_w:.1f}')
        self.vlm_item_reset_btn.setEnabled(target_id in self.vlm_item_weights)
        self.vlm_item_weight_drawer.show()

    def _on_vlm_item_slider_changed(self, value: int):
        target_id = self._vlm_drawer_item_id
        if not target_id:
            return
        w = normalize_vlm_weight(value / 10.0)
        global_w = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        if abs(w - global_w) <= 1e-6:
            self.vlm_item_weights.pop(target_id, None)
        else:
            self.vlm_item_weights[target_id] = w
        self.vlm_item_val.setText(f'{w:.1f}')
        self.vlm_item_reset_btn.setEnabled(target_id in self.vlm_item_weights)
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _apply_vlm_item_preset(self, weight: float):
        if not self._vlm_drawer_item_id:
            return
        self.vlm_item_slider.setValue(int(round(normalize_vlm_weight(weight) * 10)))

    def _clear_current_vlm_item_weight(self):
        target_id = self._vlm_drawer_item_id
        if target_id and target_id in self.vlm_item_weights:
            self.vlm_item_weights.pop(target_id, None)
            self._render_vlm_card()
            self._refresh_tag_preview()

    def _reset_vlm_item_weights(self):
        if not self.vlm_item_weights:
            return
        self.vlm_item_weights.clear()
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _update_vlm_controls_state(self):
        if hasattr(self, 'tag_wd_pill'):
            raw = self.model_path.text().strip()
            if raw and Path(raw).is_dir():
                self.tag_wd_pill.set_state('WD v3 준비됨', 'ok', f'WD 모델 폴더: {raw} (클릭해 설정 열기)')
            elif raw:
                self.tag_wd_pill.set_state('WD 폴더 확인', 'warn', raw)
            else:
                self.tag_wd_pill.set_state('WD 미설정', 'idle', 'WD v3 모델 폴더 설정 (클릭)')
        pid = self.vlm_settings.get('active_provider', 'gemini')
        meta = VLM_PROVIDER_METAS.get(pid, VLM_PROVIDER_METAS['gemini'])
        secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
        configured = is_provider_configured(pid, self.vlm_settings, secrets)
        model = (self.vlm_settings.get('profiles') or {}).get(pid, {}).get('model', '')
        if configured:
            short_model = model if len(model) <= 22 else model[:19] + '…'
            self.tag_vlm_pill.set_state(
                f"{meta['short_label']} · {short_model}",
                'vlm',
                f"VLM 백엔드 준비됨: {meta['label']} ({model})",
            )
        else:
            self.tag_vlm_pill.set_state(f"{meta['short_label']} 미설정", 'idle', 'VLM 심층 보강 설정 열기')
        if hasattr(self, 'update_header_status_pills'):
            self.update_header_status_pills()

    def open_vlm_settings(self, parent=None):
        dialog = VlmSettingsDialog(self, parent=parent or self)
        dialog.exec()
        self._update_vlm_controls_state()
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _active_vlm_entries(self) -> list[dict]:
        if not isinstance(self.vlm_result, dict):
            return []
        items = self.vlm_result.get('items') or []
        out: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            item_id = str(it.get('id', ''))
            text = str(it.get('text', '')).strip()
            if not text or item_id in self.disabled_vlm_ids:
                continue
            out.append({'text': text, 'weight': self.vlm_item_weights.get(item_id)})
        return out

    def _active_vlm_texts(self) -> list[str]:
        return [entry['text'] for entry in self._active_vlm_entries()]

    def vlm_only_text(self, *, effective_for_combined: bool = False) -> str:
        active = self._active_vlm_entries()
        if not active:
            return ''
        settings = self._current_tag_format_settings()
        style = (self.vlm_result or {}).get('style', self.vlm_settings.get('style', 'phrases'))
        weight = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        lb_mode = self.vlm_settings.get('line_break_mode', 'weight')
        if effective_for_combined and not settings.get('line_break_by_category', True):
            lb_mode = 'block'
        return build_vlm_only_copy_text(active, settings, style, weight, lb_mode)

    def combined_tag_prompt_text(self) -> str:
        settings = self._current_tag_format_settings()
        groups = (self._last_partition or {}).get('copy_groups') or []
        active_vlm = self._active_vlm_entries()
        style = (self.vlm_result or {}).get('style', self.vlm_settings.get('style', 'phrases'))
        weight = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        lb_mode = self.vlm_settings.get('line_break_mode', 'weight')
        return build_combined_copy_text(groups, active_vlm, settings, style, weight, lb_mode)

    def ai_combined_tag_prompt_text(self) -> str:
        """비교 보기 모드와 무관하게 순수 WD AI 추정 태그 + V5 보강 조합 문자열을 반환합니다."""
        settings = self._current_tag_format_settings()
        groups = (self._last_ai_partition or {}).get('copy_groups') or []
        active_vlm = self._active_vlm_entries()
        style = (self.vlm_result or {}).get('style', self.vlm_settings.get('style', 'phrases'))
        weight = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        lb_mode = self.vlm_settings.get('line_break_mode', 'weight')
        return build_combined_copy_text(groups, active_vlm, settings, style, weight, lb_mode)

    def _refresh_tag_preview(self):
        groups = (self._last_partition or {}).get('copy_groups') or []
        tag_count = sum(len(g.tags) for g in groups)
        vlm_count = len(self._active_vlm_texts())
        if vlm_count:
            self.tag_preview_count.setText(f'{tag_count}개 + V5 {vlm_count}개')
        else:
            self.tag_preview_count.setText(f'{tag_count}개 선택')
        combined = self.combined_tag_prompt_text()
        settings = self._current_tag_format_settings()
        sep = ' ' if settings['separator'] == 'space' else ', '
        trailing = ',' if settings['trailing_comma'] and settings['separator'] != 'space' else ''
        line_break = bool(settings['line_break_by_category'])

        segments: list[tuple[str, str, bool]] = []
        active_groups = [g for g in groups if g.formatted_tags]
        for idx, grp in enumerate(active_groups):
            body = sep.join(grp.formatted_tags)
            is_last_group = idx == len(active_groups) - 1
            if line_break:
                seg_text = body + (trailing if (trailing and (not is_last_group or not vlm_count)) else (',' if (not is_last_group or vlm_count) and settings['separator'] != 'space' else ''))
                segments.append((seg_text, grp.color, True))
            else:
                suffix = (sep if not is_last_group else (trailing if not vlm_count else sep))
                segments.append((body, grp.color, False))
                if suffix:
                    segments.append((suffix, '', False))

        vlm_text = self.vlm_only_text(effective_for_combined=True)
        if vlm_text:
            segments.append((vlm_text, '#c084fc', True))

        if isinstance(self.tag_preview, RichPromptPreview):
            self.tag_preview.set_colored_segments(segments, combined)
        else:
            self.tag_preview.setPlainText(combined)

    def _toggle_tag_chip(self, norm_name: str):
        if norm_name in self.disabled_tag_names:
            self.disabled_tag_names.remove(norm_name)
        else:
            self.disabled_tag_names.add(norm_name)
        self.render_tags()

    def _include_excluded_tag(self, norm_name: str):
        self.included_tag_names.add(norm_name)
        self.disabled_tag_names.discard(norm_name)
        self.render_tags()

    def _add_tag_to_blacklist(self, norm_name: str):
        current = parse_blacklist_input(self.exclude.text())
        if norm_name not in current:
            current.append(norm_name)
            self.exclude.setText(', '.join(current))
            self.statusBar().showMessage(f'영구 제외 목록에 추가: {norm_name.replace("_", " ")}', 4000)

    def _show_tag_chip_menu(self, chip_btn: QPushButton, norm_name: str, formatted_text: str, pos):
        menu = QMenu(chip_btn)
        menu.addAction('이 태그 복사', lambda: self.copy_text(formatted_text))
        menu.addAction('작업 프롬프트에 추가', lambda: self._append_text_to_draft(formatted_text))
        menu.addSeparator()
        menu.addAction('영구 제외 목록에 추가', lambda: self._add_tag_to_blacklist(norm_name))
        menu.exec(chip_btn.mapToGlobal(pos))

    def _append_text_to_draft(self, text: str):
        if not text:
            return
        self.draft.appendPlainText(text)
        self.tabs.setCurrentIndex(1)

    def _toggle_vlm_chip(self, item_id: str):
        if item_id in self.disabled_vlm_ids:
            self.disabled_vlm_ids.remove(item_id)
        else:
            self.disabled_vlm_ids.add(item_id)
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _toggle_all_vlm_chips(self):
        items = (self.vlm_result or {}).get('items') or []
        all_ids = [str(it.get('id', '')) for it in items if isinstance(it, dict) and it.get('id')]
        if not all_ids:
            return
        if len(self.disabled_vlm_ids.intersection(all_ids)) == len(all_ids):
            self.disabled_vlm_ids.difference_update(all_ids)
        else:
            self.disabled_vlm_ids.update(all_ids)
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _render_vlm_card(self):
        self.vlm_chip_flow.clear()
        if not isinstance(self.vlm_result, dict) or not self.vlm_result.get('items'):
            self._vlm_drawer_item_id = None
            if hasattr(self, 'vlm_item_weight_drawer'):
                self.vlm_item_weight_drawer.hide()
            self.vlm_card.hide()
            return
        self.vlm_card.show()
        self._sync_vlm_line_break_button()
        pid = self.vlm_result.get('provider', '')
        meta = VLM_PROVIDER_METAS.get(pid, {'short_label': pid})
        model = self.vlm_result.get('model', '')
        cache_mark = ' · 캐시' if self.vlm_result.get('from_cache') else f" · {self.vlm_result.get('elapsed_ms', 0) / 1000:.1f}s"
        scope_mark = ' · 크롭본' if self.vlm_result.get('source_scope') == 'current' else ''
        self.vlm_meta_label.setText(f"V5 보강 · {meta['short_label']} ({model}){cache_mark}{scope_mark}")

        items = self.vlm_result.get('items') or []
        all_ids = [str(it.get('id', '')) for it in items if isinstance(it, dict) and it.get('id')]
        valid_id_set = set(all_ids)
        # 현재 결과에 없는 오래된 개별 가중치 정리
        for stale_id in list(self.vlm_item_weights):
            if stale_id not in valid_id_set:
                self.vlm_item_weights.pop(stale_id, None)
        self.vlm_reset_item_weights_btn.setVisible(bool(self.vlm_item_weights))

        all_off = bool(all_ids) and len(self.disabled_vlm_ids.intersection(all_ids)) == len(all_ids)
        self.vlm_toggle_all_btn.setText('전체 켜기' if all_off else '전체 끄기')
        self.vlm_copy_only_btn.setEnabled(bool(self._active_vlm_texts()))

        cur_preset = self.preset_combo.currentData()
        res_preset = self.vlm_result.get('extraction_preset')
        if res_preset and res_preset != cur_preset:
            self.vlm_stale_hint.setText('프리셋이 변경되었습니다. 새 프리셋 범위에 맞추려면 "다시 생성"을 눌러 주세요.')
            self.vlm_stale_hint.show()
        else:
            self.vlm_stale_hint.hide()

        lang = getattr(self, 'tag_lang_mode', 'en')
        global_w = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        for entry in items:
            if not isinstance(entry, dict):
                continue
            item_id = str(entry.get('id', ''))
            cat = str(entry.get('category', 'general'))
            text = str(entry.get('text', '')).strip()
            ko = str(entry.get('ko', '')).strip()
            if not text:
                continue
            cat_label = VLM_DETAIL_CATEGORY_LABELS.get(cat, '디테일')
            color = VLM_DETAIL_CATEGORY_COLORS.get(cat, '#0284c7')
            active = item_id not in self.disabled_vlm_ids
            eff_w, is_ov = resolve_effective_vlm_weight(self.vlm_item_weights.get(item_id), global_w)

            if lang == 'ko' and ko:
                display = f'[{cat_label}] {ko}'
            elif lang == 'both' and ko:
                display = f'[{cat_label}] {ko} · {text}'
            else:
                display = f'[{cat_label}] {text}'

            hover_parts = [f'[{cat_label}] {text}']
            if ko:
                hover_parts.append(f'↔ {ko}')
            hover_parts.append(f'(가중치 {eff_w:.1f}' + (' · 개별)' if is_ov else ')'))
            hover_text = '  '.join(hover_parts)

            tip_lines = [f'[{cat_label}] {text}']
            if ko:
                tip_lines.append(f'한글: {ko}')
            tip_lines.append(f'유효 가중치: {eff_w:.1f}' + (' (개별 설정)' if is_ov else ' (전체 설정 따름)'))
            tip_lines.append('클릭: 켜기/끄기 · 우측 숫자: 개별 가중치 조절')

            chip = _HoverVlmChip(
                display,
                accent_color=color,
                active=active,
                weight=eff_w,
                is_override=is_ov,
                drawer_open=(self._vlm_drawer_item_id == item_id),
                tooltip='\n'.join(tip_lines),
                hover_text=hover_text,
                on_toggle=lambda cid=item_id: self._toggle_vlm_chip(cid),
                on_weight_click=lambda cid=item_id: self._open_vlm_item_drawer(cid),
                on_hover=self._set_hover_compare_text,
                on_unhover=lambda: self._set_hover_compare_text(None),
            )
            self.vlm_chip_flow.add(chip)
        self._sync_vlm_item_drawer()

    def _clear_layout_widgets(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _render_excluded_chips(self):
        if self._excluded_rendered:
            return
        self._excluded_rendered = True
        self.excluded_flow.clear()
        settings = self._current_tag_format_settings()
        syntax_mode = settings['syntax_mode']
        replace_underscores = settings['replace_underscores']
        for tag in self._pending_excluded_tags:
            norm = normalize_tag_name(tag.name)
            formatted = format_single_tag(tag.name, tag.category, syntax_mode, replace_underscores)
            chip = QPushButton(f'+ {formatted}')
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setProperty('_chip_label', f'+ {formatted}')
            chip.setProperty('_chip_suffix', '')
            chip.setToolTip(f'{formatted} · 클릭하면 현재 프리셋에 예외 포함합니다.')
            chip.setStyleSheet(_chip_stylesheet('#64748b', active=True, excluded_style=True))
            chip.clicked.connect(lambda _checked=False, n=norm: self._include_excluded_tag(n))
            self.excluded_flow.add(chip)

    def _on_excluded_section_toggled(self, _key: str, expanded: bool):
        if expanded and self._pending_excluded_tags and not self._excluded_rendered:
            self._render_excluded_chips()

    def render_tags(self, *_args):
        self.tag_list.clear()
        self._clear_layout_widgets(self.tag_chips_layout)
        self.excluded_flow.clear()
        self._pending_excluded_tags = []
        self._excluded_rendered = False
        self.excluded_section.hide()

        settings = self._current_tag_format_settings()
        need_pack = settings['extraction_preset'] != 'raw-all'
        if not self.scores:
            if hasattr(self, 'tag_compare_seg'):
                self.tag_compare_seg.hide()
            if need_pack and self._ensure_tag_pack() is None:
                self.tag_pack_notice.setText(
                    '시맨틱 태그 팩(tagpack.json.gz)이 없어 일반 태그만 필터됩니다. 전체 시맨틱 분류를 쓰려면 태그 팩을 배치하세요.'
                )
                self.tag_pack_notice.show()
            else:
                self.tag_pack_notice.hide()
            self._last_partition = None
            self._last_ai_partition = None
            hint = caption('아직 추정 태그가 없습니다. 모델 폴더를 지정하고 "현재 원본 태깅"을 누르거나 "V5 보강"을 실행하세요.')
            hint.setWordWrap(True)
            self.tag_chips_layout.addWidget(hint)
            self._render_vlm_card()
            self._refresh_tag_preview()
            return

        pack = self._ensure_tag_pack() if need_pack else None
        pack_available = pack is not None
        if need_pack and not pack_available:
            self.tag_pack_notice.setText(
                '시맨틱 태그 팩(tagpack.json.gz)이 없어 일반 태그만 필터됩니다. 전체 시맨틱 분류를 쓰려면 태그 팩을 배치하세요.'
            )
            self.tag_pack_notice.show()
        else:
            self.tag_pack_notice.hide()

        ai_tag_items = wd_scores_to_tag_items(self.scores)
        source_chunks: list[str] = []
        base_positive = str((self.info or {}).get('positive', '') or '').strip()
        if base_positive:
            source_chunks.append(base_positive)
        # NovelAI V4/V5 다중 캐릭터 긍정 캡션(객체/문자열 형식 모두)을 원본 비교 대상에 포함 (네거티브 캡션은 제외)
        for block in (self.info or {}).get('characters') or ():
            if isinstance(block, dict) and block.get('field') == 'v4_prompt':
                for ch in block.get('characters') or ():
                    if isinstance(ch, str):
                        cap = ch.strip()
                    elif isinstance(ch, dict):
                        cap = str(ch.get('char_caption', '') or '').strip()
                    else:
                        cap = ''
                    if cap:
                        source_chunks.append(cap)
        source_prompt = '\n'.join(source_chunks)
        source_tag_items = parse_prompt_tags(source_prompt) if source_prompt.strip() else []
        if source_tag_items and hasattr(self, 'tag_compare_seg'):
            # 임계값을 통과한 AI 태그와 원본 프롬프트 태그를 비교해 직관적인 카운트 제공
            from .tag_format import select_display_tags
            ai_display = select_display_tags(
                ai_tag_items,
                float(settings.get('general_threshold', 0.35)),
                float(settings.get('character_threshold', 0.75)),
            )
            cmp = compare_source_and_ai_tags(source_tag_items, ai_display)
            labels_map = {
                'ai': f'AI ({len(ai_display)})',
                'both': f'일치 ({len(cmp["both"])})',
                'source_only': f'원본만 ({len(cmp["source_only"])})',
                'ai_only': f'AI만 ({len(cmp["ai_only"])})',
                'union': f'합집합 ({len(cmp["union"])})',
            }
            for mode_key, lbl_text in labels_map.items():
                self.tag_compare_seg.set_label(mode_key, lbl_text)
            self.tag_compare_seg.show()
            active_cmp_mode = getattr(self, 'tag_compare_mode', 'ai')
            tag_items = ai_tag_items if active_cmp_mode == 'ai' else cmp.get(active_cmp_mode, ai_tag_items)
        else:
            if hasattr(self, 'tag_compare_seg'):
                self.tag_compare_seg.hide()
            self.tag_compare_mode = 'ai'
            tag_items = ai_tag_items

        all_for_cls = tag_items if self.tag_compare_mode == 'ai' else [*ai_tag_items, *tag_items]
        cls_key = (id(self.scores), id(pack), self.tag_compare_mode, tuple((t.category, t.name) for t in all_for_cls))
        if self._classifications_cache_key != cls_key:
            self._classifications_cache = classify_tags(all_for_cls, pack) if pack_available else {}
            self._classifications_cache_key = cls_key

        partition = partition_tags_for_ui(
            tag_items,
            settings,
            disabled_names=self.disabled_tag_names,
            included_names=self.included_tag_names,
            classifications=self._classifications_cache,
            pack_available=pack_available,
        )
        self._last_partition = partition
        if self.tag_compare_mode == 'ai':
            self._last_ai_partition = partition
        else:
            self._last_ai_partition = partition_tags_for_ui(
                ai_tag_items,
                settings,
                disabled_names=self.disabled_tag_names,
                included_names=self.included_tag_names,
                classifications=self._classifications_cache,
                pack_available=pack_available,
            )

        # 기존 회귀 테스트·목록 보기 호환을 위해 self.tag_list 항상 동기화
        syntax_mode = settings['syntax_mode']
        replace_underscores = settings['replace_underscores']
        for tag in partition['selected']:
            formatted = format_single_tag(tag.name, tag.category, syntax_mode, replace_underscores)
            score_str = f'{tag.confidence:.3f}  ' if tag.confidence is not None else ''
            entry = QListWidgetItem(f'{score_str}{formatted}')
            entry.setData(Qt.ItemDataRole.UserRole, formatted)
            self.tag_list.addItem(entry)

        # 시맨틱 섹션 / 카테고리 그룹별 칩 렌더링 (SemanticTagChip: 좌측 컬러바 + 신뢰도 + 원클릭 × + 한·영 대조)
        ui_groups = partition['ui_groups']
        if not ui_groups:
            empty_lbl = caption('현재 임계값·프리셋 조건에 해당하는 태그가 없습니다.')
            empty_lbl.setWordWrap(True)
            self.tag_chips_layout.addWidget(empty_lbl)
        else:
            lang = getattr(self, 'tag_lang_mode', 'en')
            for grp in ui_groups:
                hdr_row = QHBoxLayout()
                hdr_row.setContentsMargins(0, 2, 0, 0)
                hdr_row.setSpacing(6)
                hdr_fs = max(12, font_size() - 2)
                dot = QLabel('●')
                dot.setStyleSheet(f'color: {grp.color}; font-size: {max(10, hdr_fs - 2)}px; background: transparent;')
                hdr = QLabel(f'{grp.label} ({len(grp.tags)})')
                hdr.setStyleSheet(f'color: {tokens()["muted"]}; font-size: {hdr_fs}px; font-weight: 700; background: transparent;')
                hdr_row.addWidget(dot)
                hdr_row.addWidget(hdr)
                hdr_row.addStretch(1)
                hdr_wrap = QWidget()
                hdr_wrap.setLayout(hdr_row)
                self.tag_chips_layout.addWidget(hdr_wrap)

                chip_row = Flow(5)
                for tag, formatted in zip(grp.tags, grp.formatted_tags):
                    norm = normalize_tag_name(tag.name)
                    active = norm not in self.disabled_tag_names
                    is_override = norm in self.included_tag_names
                    score_pct = int(round(tag.confidence * 100)) if tag.confidence is not None else None
                    ko = lookup_tag_ko(tag.name, tag.category)
                    if lang == 'ko' and ko:
                        display = ko
                    elif lang == 'both' and ko:
                        display = f'{ko} · {formatted}'
                    else:
                        display = formatted
                    tip_lines = [formatted + (f'  ({score_pct}%)' if score_pct is not None else '')]
                    if ko:
                        tip_lines.append(f'한글: {ko}')
                    tip_lines.append('클릭: 토글 · ×: 영구 제외 · 우클릭: 메뉴')
                    hover_parts = [f'[{grp.label}] {formatted}']
                    if ko:
                        hover_parts.append(f'↔ {ko}')
                    if score_pct is not None:
                        hover_parts.append(f'({score_pct}%)')
                    chip = SemanticTagChip(
                        display,
                        accent_color=grp.color,
                        score_pct=score_pct,
                        active=active,
                        override=is_override,
                        tooltip='\n'.join(tip_lines),
                        hover_text='  '.join(hover_parts),
                        on_toggle=lambda n=norm: self._toggle_tag_chip(n),
                        on_ban=lambda n=norm: self._add_tag_to_blacklist(n),
                        on_context_menu=lambda w_chip, pos, n=norm, txt=formatted: self._show_tag_chip_menu(w_chip, n, txt, pos),
                    )
                    chip.hovered.connect(self._set_hover_compare_text)
                    chip.unhovered.connect(lambda: self._set_hover_compare_text(None))
                    chip_row.add(chip)
                self.tag_chips_layout.addWidget(chip_row)
                chip_row.arrange()
            self.tag_chips_layout.activate()
            self.tag_chips_host.updateGeometry()

        excluded = partition['excluded_by_preset']
        if excluded:
            self._pending_excluded_tags = list(excluded)
            self.excluded_section.header.setText(f'프리셋으로 제외됨 ({len(excluded)})')
            if self.excluded_section.header.isChecked():
                self._render_excluded_chips()
            self.excluded_section.show()

        self._render_vlm_card()
        self._refresh_tag_preview()

    def tag_text(self, selected: bool = False) -> str:
        if selected:
            items = self.tag_list.selectedItems()
            if items:
                return ', '.join(i.data(Qt.ItemDataRole.UserRole) for i in items)
            return self.combined_tag_prompt_text()
        # 노트 저장('추정 태그')과 JSON 내보내기는 비교 보기 모드와 무관하게 순수 WD AI 추정 태그만 반환합니다.
        target_part = self._last_ai_partition if self._last_ai_partition is not None else self._last_partition
        if target_part is not None:
            from .tag_format import format_copy_groups_to_text
            return format_copy_groups_to_text(target_part['copy_groups'], self._current_tag_format_settings())
        items = [self.tag_list.item(i) for i in range(self.tag_list.count())]
        return ', '.join(i.data(Qt.ItemDataRole.UserRole) for i in items)

    def append_tags(self):
        text = self.tag_text(True)
        if text:
            self.draft.appendPlainText(text)
            self.tabs.setCurrentIndex(1)

    def _reset_image_vlm_state(self):
        self._vlm_generation += 1
        # 단일 이미지 보강만 취소하고, 백그라운드 일괄 VLM 보강(vlm_batch_job)은 절대 중단하지 않습니다.
        if self.vlm_single_job and self.vlm_single_job.isRunning():
            self.vlm_single_job.requestInterruption()
        self.vlm_result = None
        self.disabled_vlm_ids.clear()
        self.vlm_item_weights.clear()
        self._vlm_drawer_item_id = None
        self.disabled_tag_names.clear()
        self.included_tag_names.clear()
        self.tag_compare_mode = 'ai'
        if hasattr(self, 'tag_compare_seg'):
            self.tag_compare_seg.set_current_data('ai')
        self._set_hover_compare_text(None)
        self._last_vlm_refusal_provider = None
        if hasattr(self, 'vlm_refusal_banner'):
            self.vlm_refusal_banner.hide()

    def refresh_saved_vlm(self):
        self.vlm_result = None
        self.vlm_item_weights.clear()
        self._vlm_drawer_item_id = None
        if self.path:
            try:
                stamp = file_stamp(self.path)
                if stamp == self.load_stamp:
                    saved = self.store.saved_vlm_run(self.path, 'source', stamp)
                    if saved:
                        saved['from_cache'] = True
                        self.vlm_result = saved
            except OSError:
                pass
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _current_anchor_tags_for_vlm(self) -> list[str]:
        # 비교 보기 모드와 무관하게 항상 순수 WD AI 추정 태그 기준(빈 선택 포함)을 사용합니다.
        if self._last_ai_partition is not None:
            return [t.name for t in self._last_ai_partition['selected']]
        if self.scores:
            from .tag_format import compute_vlm_anchor_tags
            return compute_vlm_anchor_tags(
                self.scores,
                self._current_tag_format_settings(),
                pack=self._ensure_tag_pack(),
                disabled_names=self.disabled_tag_names,
                included_names=self.included_tag_names,
            )
        return []

    def _cancel_active_tag_or_vlm(self):
        if self.tag_busy:
            self.cancel_tags()
        if self.vlm_busy:
            self.cancel_vlm()

    def cancel_vlm(self):
        stopped = False
        if self.vlm_single_job and self.vlm_single_job.isRunning():
            self.vlm_single_job.requestInterruption()
            stopped = True
        if self.vlm_batch_job and self.vlm_batch_job.isRunning():
            self.vlm_batch_job.requestInterruption()
            stopped = True
        if stopped:
            self.cancel_button.setEnabled(False)
            self.tag_status.setText('VLM 보강 취소 요청됨 · 응답 대기가 끝나면 정지합니다.')

    def run_vlm(self, *, provider_override: Optional[str] = None, force_refresh: bool = False):
        if not self.require_image() or self.vlm_busy:
            return
        secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
        provider = provider_override or self.vlm_settings.get('active_provider', 'gemini')
        if not is_provider_configured(provider, self.vlm_settings, secrets):
            self.open_vlm_settings()
            secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
            provider = provider_override or self.vlm_settings.get('active_provider', 'gemini')
            if not is_provider_configured(provider, self.vlm_settings, secrets):
                return

        self.vlm_refusal_banner.hide()
        self._last_vlm_refusal_provider = None
        scope = self.vlm_scope_combo.currentData() or 'source'
        image_source = self.current.copy() if (scope == 'current' and self.current is not None) else str(self.path)
        anchors = self._current_anchor_tags_for_vlm()
        gen = self._vlm_generation
        meta = VLM_PROVIDER_METAS[provider]

        self.vlm_busy = True
        self.vlm_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.tag_progress.setRange(0, 0)
        self.tag_progress_row.show()
        self.tag_status.setText(f"V5 보강 중… ({meta['short_label']} · {self.vlm_settings['profiles'][provider]['model']})")

        from .vlm_batch import VlmSingleJob

        job = VlmSingleJob(
            root=self.store.root,
            path=str(self.path),
            stamp=self.load_stamp,
            image_source=image_source,
            anchor_tags=anchors,
            settings=self.vlm_settings,
            secrets=secrets,
            extraction_preset=self.preset_combo.currentData(),
            include_design_props=self.design_props_check.isChecked(),
            provider_override=provider,
            source_scope=scope,
            expected_hash=self.source_hash if scope == 'source' else None,
            force_refresh=force_refresh,
            generation=gen,
            parent=self,
        )
        self.vlm_single_job = job
        self.vlm_job = job
        self.jobs.append(job)

        def on_ready(payload):
            if payload.get('generation') != self._vlm_generation:
                return
            if not self.path or str(self.path) != payload.get('path'):
                return
            self.vlm_result = payload['result']
            self.disabled_vlm_ids.clear()
            self.vlm_item_weights.clear()
            self._vlm_drawer_item_id = None
            if payload.get('source_scope') == 'source':
                self.search_extra.setdefault(payload['path'], {}).update({
                    'vlm': payload.get('vlm_search_text', ''),
                    'vlm_stamp': payload.get('stamp', ''),
                })
                self.update_library_search(payload['path'])
            self._render_vlm_card()
            self._refresh_tag_preview()
            n_items = len(self.vlm_result.get('items') or ())
            src = '캐시 불러옴' if self.vlm_result.get('from_cache') else f"{self.vlm_result.get('elapsed_ms', 0) / 1000:.1f}s"
            self.tag_status.setText(f'V5 보강 완료 · {n_items}개 디테일 ({src})')

        def on_failed(code: str, msg: str, failed_provider: str):
            if gen != self._vlm_generation:
                return
            if code == 'aborted':
                self.tag_status.setText(msg)
                return
            if code == 'refusal':
                self._last_vlm_refusal_provider = failed_provider
                fb = find_configured_local_fallback_provider(failed_provider, self.vlm_settings, secrets)
                self.vlm_refusal_label.setText(f'안전 정책 거절: {msg}')
                if fb:
                    self.vlm_fallback_btn.setText(f"{VLM_PROVIDER_METAS[fb]['short_label']}로 즉시 재시도")
                    self.vlm_fallback_btn.setProperty('fallback_provider', fb)
                    self.vlm_fallback_btn.show()
                else:
                    self.vlm_fallback_btn.hide()
                self.vlm_refusal_banner.show()
                self.tag_status.setText('클라우드 안전 정책으로 V5 보강이 차단되었습니다.')
                return
            self.tag_status.setText(f'V5 보강 오류: {msg}')
            self.job_log.appendPlainText(f'VLM 실패 · {msg}')

        def on_finished():
            if job in self.jobs:
                self.jobs.remove(job)
            self.completed_jobs = (getattr(self, 'completed_jobs', []) + [('VLM 심층 보강', job.outcome)])[-30:]
            if self.vlm_single_job is job:
                self.vlm_single_job = None
            if self.vlm_job is job:
                self.vlm_job = self.vlm_batch_job
            self.vlm_busy = bool(self.vlm_single_job or self.vlm_batch_job)
            if not self.vlm_busy:
                self.vlm_button.setEnabled(True)
                if not self.tag_busy:
                    self.cancel_button.setEnabled(False)
                    self.tag_progress.setRange(0, 1)
                    self.tag_progress.setValue(0)
                    self.tag_progress_row.hide()
            self.schedule_workspace_status()
            job.deleteLater()

        job.result_ready.connect(on_ready)
        job.failed.connect(on_failed)
        job.finished.connect(on_finished)
        job.start()
        self.schedule_workspace_status()

    def _retry_vlm_with_local_fallback(self):
        fb = self.vlm_fallback_btn.property('fallback_provider')
        if isinstance(fb, str) and fb in VLM_PROVIDER_SET:
            self.vlm_refusal_banner.hide()
            self.run_vlm(provider_override=fb, force_refresh=False)

    def _selected_library_paths(self) -> list[str]:
        return [i.data(Qt.ItemDataRole.UserRole) for i in self.library.selectedItems() if not i.isHidden()]

    def run_selected_vlm(self):
        if self.vlm_busy or self.tag_busy:
            self.statusBar().showMessage('진행 중인 태깅 또는 VLM 작업이 끝난 뒤 실행하세요.')
            return
        paths = self._selected_library_paths()
        if not paths:
            self.statusBar().showMessage('일괄 VLM 보강할 이미지를 선택하세요.')
            return
        secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
        pid = self.vlm_settings.get('active_provider', 'gemini')
        if not is_provider_configured(pid, self.vlm_settings, secrets):
            self.open_vlm_settings()
            secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
            pid = self.vlm_settings.get('active_provider', 'gemini')
            if not is_provider_configured(pid, self.vlm_settings, secrets):
                return

        meta = VLM_PROVIDER_METAS[pid]
        model = self.vlm_settings['profiles'][pid]['model']
        if meta['kind'] == 'cloud' and len(paths) >= 2:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle('클라우드 VLM 일괄 보강 확인')
            box.setText(
                f"선택한 {len(paths)}개 이미지를 클라우드 VLM({meta['short_label']} · {model})으로 일괄 보강합니다.\n"
                '이미 캐시된 항목은 재호출하지 않지만, 신규 항목은 API 요금이 발생할 수 있습니다. 계속할까요?'
            )
            go = box.addButton('일괄 보강 시작', QMessageBox.ButtonRole.AcceptRole)
            cancel = box.addButton('취소', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() is not go:
                return

        try:
            sig = inference_signature(self.model_path.text(), self.precision.currentData()) if self.model_path.text().strip() else ''
        except OSError:
            sig = ''

        self.vlm_busy = True
        self.vlm_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.tag_progress.setRange(0, max(1, len(paths)))
        self.tag_progress.setValue(0)
        self.tag_progress_row.show()
        self.job_log.clear()
        self.tag_status.setText(f'{len(paths)}개 이미지 · VLM 일괄 보강 중 ({meta["short_label"]})…')

        from .vlm_batch import VlmBatchJob

        anchor_overrides = None
        if self.path and str(self.path) in paths:
            anchor_overrides = {str(self.path): self._current_anchor_tags_for_vlm()}

        job = VlmBatchJob(
            paths=paths,
            root=self.store.root,
            settings=self.vlm_settings,
            secrets=secrets,
            extraction_preset=self.preset_combo.currentData(),
            include_design_props=self.design_props_check.isChecked(),
            model_signature=sig,
            general_threshold=self.threshold.value(),
            character_threshold=self.char_threshold.value(),
            tag_format=self._current_tag_format_settings(),
            anchor_overrides=anchor_overrides,
            parent=self,
        )
        self.vlm_batch_job = job
        self.vlm_job = job
        self.jobs.append(job)

        def on_item(payload):
            self.job_log.appendPlainText(('VLM 캐시' if payload['cached'] else 'VLM 완료') + ' · ' + Path(payload['path']).name)
            self.search_extra.setdefault(payload['path'], {}).update({
                'vlm': payload.get('vlm_search_text', ''),
                'vlm_stamp': payload.get('stamp', ''),
            })
            self.update_library_search(payload['path'])
            if self.path and str(self.path) == payload['path'] and payload['stamp'] == self.load_stamp:
                self.vlm_result = payload['result']
                self.disabled_vlm_ids.clear()
                self.vlm_item_weights.clear()
                self._vlm_drawer_item_id = None
                self._render_vlm_card()
                self._refresh_tag_preview()

        def on_summary(summary):
            label = '취소됨' if summary['cancelled'] else ('작업 오류' if summary.get('fatal') else '완료')
            self.tag_status.setText(
                f"VLM 일괄 {label} · 저장 {summary['completed']} / {summary['total']} · 캐시 {summary['cached']} · 실패 {summary['failed']}"
            )

        def on_finished():
            if job in self.jobs:
                self.jobs.remove(job)
            self.completed_jobs = (getattr(self, 'completed_jobs', []) + [('VLM 일괄 보강', job.outcome)])[-30:]
            if self.vlm_batch_job is job:
                self.vlm_batch_job = None
            if self.vlm_job is job:
                self.vlm_job = self.vlm_single_job
            self.vlm_busy = bool(self.vlm_single_job or self.vlm_batch_job)
            if not self.vlm_busy:
                self.vlm_button.setEnabled(True)
                if not self.tag_busy:
                    self.cancel_button.setEnabled(False)
                    self.tag_progress_row.hide()
            self.schedule_workspace_status()
            job.deleteLater()

        job.item_ready.connect(on_item)
        job.item_failed.connect(lambda p, err: self.job_log.appendPlainText(f'VLM 실패 · {Path(p).name}: {err}'))
        job.progress.connect(lambda done, total: (self.tag_progress.setMaximum(max(1, total)), self.tag_progress.setValue(done)))
        job.summary.connect(on_summary)
        job.finished.connect(on_finished)
        job.start()
        self.schedule_workspace_status()
