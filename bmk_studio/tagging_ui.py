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
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .appearance import caption, on_grid, tokens
from .chips import Flow, flow
from .core import file_stamp, json_text, searchable_tags, unique_path
from .hints import HintListWidget
from .section import Section
from .tag_format import (
    EXTRACTION_PRESETS,
    SYNTAX_MODES,
    TAG_CATEGORIES,
    CATEGORY_LABELS,
    VLM_WEIGHT_DEFAULT,
    build_combined_copy_text,
    build_vlm_only_copy_text,
    classify_tags,
    default_tag_format_settings,
    format_single_tag,
    load_bundled_tag_pack,
    merge_tag_format_settings,
    normalize_tag_name,
    normalize_vlm_weight,
    parse_blacklist_input,
    partition_tags_for_ui,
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
)
from .vlm_secrets import load_vlm_secrets, save_vlm_secrets
from .workspace import bar


def _chip_stylesheet(accent_color: str, *, active: bool, excluded_style: bool = False) -> str:
    t = tokens()
    if not active:
        return (
            f"QPushButton {{ background: transparent; color: {t['muted']}; "
            f"border: 1px dashed {t['border']}; border-radius: 6px; "
            f"padding: 2px 8px; text-decoration: line-through; min-height: 22px; }}"
            f"QPushButton:hover {{ border-color: {accent_color}; color: {t['fg']}; }}"
        )
    if excluded_style:
        return (
            f"QPushButton {{ background: {t['surface2']}; color: {t['muted']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 2px 8px; min-height: 22px; }}"
            f"QPushButton:hover {{ border-color: {accent_color}; color: {t['fg']}; }}"
        )
    return (
        f"QPushButton {{ background: {t['surface']}; color: {t['fg']}; "
        f"border: 1px solid {t['border']}; border-left: 3px solid {accent_color}; "
        f"border-radius: 6px; padding: 2px 8px; min-height: 22px; }}"
        f"QPushButton:hover {{ background: {t['selected']}; border-color: {accent_color}; }}"
    )


class VlmSettingsDialog(QDialog):
    """6종 VLM 백엔드(클라우드·로컬), API 키(DPAPI 격리), 보강 옵션을 관리하는 대화상자."""

    def __init__(self, owner, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setWindowTitle('VLM 심층 보강 설정 (클라우드 · 로컬)')
        self.settings = merge_vlm_settings(owner.vlm_settings)
        self.secrets = load_vlm_secrets(owner.store.root, valid_providers=set(VLM_PROVIDER_SET))
        self.draft_profiles = copy.deepcopy(self.settings['profiles'])
        self.draft_secrets = dict(self.secrets)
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
        self.api_key_edit.setText(self.draft_secrets.get(pid, ''))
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

    def _clear_current_key(self):
        self.api_key_edit.clear()
        self.draft_secrets.pop(self._current_provider, None)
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
            'custom_instruction': self.custom_edit.toPlainText()[:600],
        })
        try:
            save_vlm_secrets(self.owner.store.root, self.draft_secrets, valid_providers=set(VLM_PROVIDER_SET))
        except Exception as exc:
            QMessageBox.critical(self, 'API 키 암호화 저장 실패', str(exc))
            return
        try:
            self.owner.store.state('vlm_settings', next_settings)
        except Exception as exc:
            # SQLite 설정 저장 실패 시 비밀 파일을 직전 상태로 롤백해 주소-키 불일치를 방지합니다.
            try:
                save_vlm_secrets(self.owner.store.root, self.secrets, valid_providers=set(VLM_PROVIDER_SET))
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

    def build_tagging_tab(self) -> QScrollArea:
        self.tag_format = merge_tag_format_settings(self.store.state('tag_format'))
        self.vlm_settings = merge_vlm_settings(self.store.state('vlm_settings'))
        self.vlm_result: Optional[dict] = None
        self.disabled_tag_names: set[str] = set()
        self.included_tag_names: set[str] = set()
        self.disabled_vlm_ids: set[str] = set()
        self.vlm_busy = False
        self.vlm_job = None
        self.vlm_single_job = None
        self.vlm_batch_job = None
        self._vlm_generation = 0
        self._last_vlm_refusal_provider: Optional[str] = None
        self._tag_pack = None
        self._tag_pack_checked = False
        self._last_partition: Optional[dict] = None
        self._pending_excluded_tags: list = []
        self._excluded_rendered = False
        self._classifications_cache_key = None
        self._classifications_cache: dict = {}

        tags = QWidget()
        tl = QVBoxLayout(tags)

        # 1. WD v3 모델 설정 (접이식)
        self.model_path = QLineEdit(self._initial_model_path())
        self.model_path.setPlaceholderText('WD v3 모델 폴더')
        self.precision = QComboBox()
        self.precision.addItem('FP32 · 기본 / CPU·CUDA', 'fp32')
        self.precision.addItem('FP16 · CUDA 혼합 정밀도', 'fp16')
        self.precision.addItem('BF16 · 지원 CUDA GPU', 'bf16')
        self.precision.currentIndexChanged.connect(self.refresh_saved_tags)
        self.batch_size = QSpinBox()
        self.batch_size.setRange(1, 16)
        self.batch_size.setValue(4)
        model = self.add_section(tl, 'tag_model', '모델 설정 (WD v3)', expanded=not self.model_path.text().strip())
        self.model_path.setMinimumWidth(80)
        model.add(
            bar((self.model_path, 1), button('찾기', self.choose_model), button('다운로드', self.download_model)),
            self.precision,
            flow(bar(QLabel('추론 배치 크기'), self.batch_size), button('태깅 모델 메모리 해제', self.unload_tagger)),
            caption('추정 태그와 VLM 보강은 원본 프롬프트와 별도로 보관됩니다.'),
        )

        # 2. 실행 버튼 행 (WD 태깅 + V5 보강 + VLM 설정 + 일괄/대기열)
        self.tag_button = button('현재 원본 태깅', self.run_tags, True)
        self.vlm_button = button('V5 보강', self.run_vlm)
        self.vlm_button.setToolTip('클라우드 또는 로컬 VLM으로 태그가 놓친 재질·조명·표정·배경 디테일을 자연어로 보강합니다.')
        self.vlm_settings_button = button('VLM 설정…', self.open_vlm_settings)
        self.batch_button = button('선택 일괄 태깅', self.run_selected_tags)
        self.queue_button = QPushButton('대기열 / 일괄')
        queue_menu = QMenu(self.queue_button)
        queue_menu.addAction('선택 이미지 일괄 태깅', self.run_selected_tags)
        queue_menu.addAction('선택 이미지 일괄 VLM 보강…', self.run_selected_vlm)
        queue_menu.addSeparator()
        queue_menu.addAction('선택 이미지를 태깅 대기열에 추가', self.enqueue_selected)
        queue_menu.addAction('태깅 대기열 관리…', self.open_queue)
        self.queue_button.setMenu(queue_menu)
        tl.addWidget(flow(self.tag_button, self.vlm_button, self.vlm_settings_button, self.batch_button, self.queue_button))

        self.vlm_scope_combo = QComboBox()
        self.vlm_scope_combo.addItem('VLM 대상: 원본 전체', 'source')
        self.vlm_scope_combo.addItem('VLM 대상: 현재 작업본(크롭 반영)', 'current')
        self.vlm_scope_combo.setToolTip('크롭·회전된 현재 작업본 영역만 VLM으로 집중 분석할 수 있습니다.')
        self.vlm_provider_badge = caption('', 'muted')
        tl.addWidget(bar((self.vlm_scope_combo, 1), self.vlm_provider_badge))

        # 3. 진행률 / 취소 행 (WD 또는 VLM 진행 시 표시)
        self.cancel_button = button('작업 취소', self._cancel_active_tag_or_vlm)
        self.cancel_button.setEnabled(False)
        self.tag_progress = QProgressBar()
        self.tag_progress.setRange(0, 1)
        self.tag_progress.setValue(0)
        self.tag_progress_row = bar((self.tag_progress, 1), self.cancel_button)
        self.tag_progress_row.hide()
        tl.addWidget(self.tag_progress_row)

        # 4. 클라우드 안전 필터 거절 시 로컬 폴백 배너
        self.vlm_refusal_banner = QFrame()
        self.vlm_refusal_banner.setFrameShape(QFrame.Shape.StyledPanel)
        ref_layout = QVBoxLayout(self.vlm_refusal_banner)
        ref_layout.setContentsMargins(8, 8, 8, 8)
        self.vlm_refusal_label = QLabel('')
        self.vlm_refusal_label.setWordWrap(True)
        self.vlm_fallback_btn = button('로컬 VLM으로 재시도', self._retry_vlm_with_local_fallback, True)
        self.vlm_refusal_close_btn = button('닫기', lambda: self.vlm_refusal_banner.hide())
        ref_layout.addWidget(self.vlm_refusal_label)
        ref_layout.addWidget(bar(self.vlm_fallback_btn, self.vlm_refusal_close_btn, None))
        self.vlm_refusal_banner.hide()
        tl.addWidget(self.vlm_refusal_banner)

        # 5. 임계값 + 추출 프리셋 + 문법 + 제외 태그
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0, 1)
        self.threshold.setSingleStep(0.05)
        self.threshold.setValue(float(self.tag_format.get('general_threshold', 0.35)))
        self.char_threshold = QDoubleSpinBox()
        self.char_threshold.setRange(0, 1)
        self.char_threshold.setSingleStep(0.05)
        self.char_threshold.setValue(float(self.tag_format.get('character_threshold', 0.75)))
        self.threshold.valueChanged.connect(self._on_tag_controls_changed)
        self.char_threshold.valueChanged.connect(self._on_tag_controls_changed)
        tl.addWidget(row(QLabel('일반'), self.threshold, QLabel('캐릭터'), self.char_threshold))

        self.preset_combo = QComboBox()
        for preset in EXTRACTION_PRESETS:
            self.preset_combo.addItem(preset['label'], preset['id'])
        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(self.tag_format['extraction_preset'])))
        self.preset_combo.currentIndexChanged.connect(self._on_tag_controls_changed)

        self.syntax_combo = QComboBox()
        for sid, label, tip in SYNTAX_MODES:
            self.syntax_combo.addItem(label, sid)
            self.syntax_combo.setItemData(self.syntax_combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.syntax_combo.setCurrentIndex(max(0, self.syntax_combo.findData(self.tag_format['syntax_mode'])))
        self.syntax_combo.currentIndexChanged.connect(self._on_tag_controls_changed)
        tl.addWidget(bar(QLabel('프리셋'), (self.preset_combo, 1), QLabel('문법'), (self.syntax_combo, 1)))

        self.design_props_check = QCheckBox('+ 소품·무기')
        self.design_props_check.setChecked(bool(self.tag_format.get('include_design_props', False)))
        self.design_props_check.toggled.connect(self._on_tag_controls_changed)

        self.line_break_check = QCheckBox('섹션 줄바꿈')
        self.line_break_check.setChecked(bool(self.tag_format.get('line_break_by_category', True)))
        self.line_break_check.toggled.connect(self._on_tag_controls_changed)

        self.reset_toggles_btn = button('선택 복원', self._reset_tag_toggles)
        self.view_mode_btn = button('목록 보기', self._toggle_tag_view_mode)
        self.view_mode_btn.setCheckable(True)
        self.options_flow = flow(self.design_props_check, self.line_break_check, self.reset_toggles_btn, self.view_mode_btn)
        tl.addWidget(self.options_flow)

        self.tag_pack_notice = caption('', 'muted')
        self.tag_pack_notice.setWordWrap(True)
        self.tag_pack_notice.setStyleSheet('color: #d97706;')
        self.tag_pack_notice.hide()
        tl.addWidget(self.tag_pack_notice)

        self.raw_cat_row = Flow(4)
        self.raw_cat_checks: dict[str, QCheckBox] = {}
        for cat in TAG_CATEGORIES:
            chk = QCheckBox(CATEGORY_LABELS[cat])
            chk.setChecked(bool(self.tag_format['enabled_categories'].get(cat, cat not in ('meta', 'rating'))))
            chk.toggled.connect(self._on_tag_controls_changed)
            self.raw_cat_checks[cat] = chk
            self.raw_cat_row.add(chk)
        tl.addWidget(self.raw_cat_row)

        self.exclude = QLineEdit(', '.join(self.tag_format.get('blacklist') or ()))
        self.exclude.setPlaceholderText('영구 제외 태그 (콤마 구분 · 칩 우클릭 추가 가능)')
        self.exclude.textChanged.connect(self._on_tag_controls_changed)
        tl.addWidget(self.exclude)

        # 6. 실시간 복사 프롬프트 미리보기 카드
        preview_head_label = caption('복사 프롬프트', 'section')
        self.tag_preview_count = caption('0개 선택', 'muted')
        copy_main_btn = button('표시 태그 복사', lambda: self.copy_text(self.combined_tag_prompt_text()), True)
        append_btn = button('작업 칸 추가', self.append_tags)
        append_btn.setToolTip('선택한 태그(또는 현재 조합 프롬프트)를 작업 프롬프트 끝에 추가')
        tag_more = QPushButton('더 보기')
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

        tl.addWidget(bar(preview_head_label, self.tag_preview_count, None))
        tl.addWidget(flow(copy_main_btn, append_btn, tag_more))
        self.tag_preview = QPlainTextEdit()
        self.tag_preview.setReadOnly(True)
        self.tag_preview.setMaximumHeight(92)
        self.tag_preview.setPlaceholderText('추출된 태그와 VLM 보강 텍스트가 여기에 실시간으로 조합됩니다.')
        tl.addWidget(self.tag_preview)

        # 7. VLM 심층 보강 결과 카드
        self.vlm_card = QFrame()
        self.vlm_card.setFrameShape(QFrame.Shape.StyledPanel)
        vlm_layout = QVBoxLayout(self.vlm_card)
        vlm_layout.setContentsMargins(8, 8, 8, 8)
        self.vlm_meta_label = caption('V5 보강', 'section')
        self.vlm_toggle_all_btn = button('전체 끄기', self._toggle_all_vlm_chips)
        self.vlm_copy_only_btn = button('보강만 복사', lambda: self.copy_text(self.vlm_only_text()))
        self.vlm_regen_btn = button('다시 생성', lambda: self.run_vlm(force_refresh=True))
        vlm_layout.addWidget(self.vlm_meta_label)
        vlm_layout.addWidget(flow(self.vlm_toggle_all_btn, self.vlm_copy_only_btn, self.vlm_regen_btn))

        self.vlm_weight_slider = QSlider(Qt.Orientation.Horizontal)
        self.vlm_weight_slider.setRange(1, 20)
        self.vlm_weight_slider.setValue(int(round(normalize_vlm_weight(self.vlm_settings.get('weight', 1.0)) * 10)))
        self.vlm_weight_val = QLabel('1.0')
        self.vlm_weight_dec_btn = button('−', lambda: self._step_vlm_weight(-1))
        self.vlm_weight_inc_btn = button('+', lambda: self._step_vlm_weight(1))
        self.vlm_weight_reset_btn = button('기본', lambda: self.vlm_weight_slider.setValue(10))
        self.vlm_weight_slider.valueChanged.connect(self._on_vlm_weight_changed)
        vlm_layout.addWidget(bar(
            QLabel('가중치'),
            self.vlm_weight_dec_btn,
            (self.vlm_weight_slider, 1),
            self.vlm_weight_inc_btn,
            self.vlm_weight_val,
            self.vlm_weight_reset_btn,
        ))
        self.vlm_stale_hint = caption('', 'muted')
        self.vlm_stale_hint.setWordWrap(True)
        self.vlm_stale_hint.hide()
        vlm_layout.addWidget(self.vlm_stale_hint)
        self.vlm_chip_flow = Flow(6)
        vlm_layout.addWidget(self.vlm_chip_flow)
        self.vlm_card.hide()
        tl.addWidget(self.vlm_card)

        # 8. 시맨틱 태그 칩 컨테이너 + 제외 태그 접이식 섹션 + 호환 목록(tag_list)
        self.tag_chips_host = QWidget()
        self.tag_chips_layout = QVBoxLayout(self.tag_chips_host)
        self.tag_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.tag_chips_layout.setSpacing(6)
        tl.addWidget(self.tag_chips_host)

        self.excluded_section = Section('tag_excluded', '프리셋 제외 태그 (클릭해 예외 포함)', expanded=False)
        self.excluded_flow = Flow(6)
        self.excluded_section.add(self.excluded_flow)
        self.excluded_section.toggled.connect(self._on_excluded_section_toggled)
        self.excluded_section.hide()
        tl.addWidget(self.excluded_section)

        self.tag_list = HintListWidget(
            '아직 추정 태그가 없습니다.\n모델 폴더를 지정하고 현재 원본 태깅을 누르면 결과가 여기에 표시됩니다.'
        )
        self.tag_list.setMinimumHeight(110)
        self.tag_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tag_list.hide()
        tl.addWidget(self.tag_list, 1)

        self.tag_status = QLabel('WD v3 · GPU 자동 선택 · 임계값/프리셋 변경 시 재추론 없음')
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
        self.model_path.textChanged.connect(self.refresh_saved_tags)
        tl.addStretch(1)

        tag_scroll = QScrollArea()
        tag_scroll.setWidgetResizable(True)
        tag_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tag_scroll.setWidget(tags)

        self._sync_vlm_weight_controls()
        self._update_vlm_controls_state()
        self._update_preset_visibility()
        return tag_scroll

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
        self._refresh_tag_preview()

    def _update_vlm_controls_state(self):
        pid = self.vlm_settings.get('active_provider', 'gemini')
        meta = VLM_PROVIDER_METAS.get(pid, VLM_PROVIDER_METAS['gemini'])
        secrets = load_vlm_secrets(self.store.root, valid_providers=set(VLM_PROVIDER_SET))
        configured = is_provider_configured(pid, self.vlm_settings, secrets)
        model = (self.vlm_settings.get('profiles') or {}).get(pid, {}).get('model', '')
        if configured:
            short_model = model if len(model) <= 24 else model[:21] + '…'
            self.vlm_provider_badge.setText(f"{meta['short_label']} · {short_model}")
        else:
            self.vlm_provider_badge.setText(f"{meta['short_label']} 미설정")

    def open_vlm_settings(self, parent=None):
        dialog = VlmSettingsDialog(self, parent=parent or self)
        dialog.exec()
        self._update_vlm_controls_state()
        self._render_vlm_card()
        self._refresh_tag_preview()

    def _active_vlm_texts(self) -> list[str]:
        if not isinstance(self.vlm_result, dict):
            return []
        items = self.vlm_result.get('items') or []
        return [
            str(it.get('text', '')).strip()
            for it in items
            if isinstance(it, dict) and str(it.get('id', '')) not in self.disabled_vlm_ids and str(it.get('text', '')).strip()
        ]

    def vlm_only_text(self) -> str:
        active = self._active_vlm_texts()
        if not active:
            return ''
        settings = self._current_tag_format_settings()
        style = (self.vlm_result or {}).get('style', self.vlm_settings.get('style', 'phrases'))
        weight = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        return build_vlm_only_copy_text(active, settings, style, weight)

    def combined_tag_prompt_text(self) -> str:
        settings = self._current_tag_format_settings()
        groups = (self._last_partition or {}).get('copy_groups') or []
        active_vlm = self._active_vlm_texts()
        style = (self.vlm_result or {}).get('style', self.vlm_settings.get('style', 'phrases'))
        weight = normalize_vlm_weight(self.vlm_settings.get('weight', VLM_WEIGHT_DEFAULT))
        return build_combined_copy_text(groups, active_vlm, settings, style, weight)

    def _refresh_tag_preview(self):
        groups = (self._last_partition or {}).get('copy_groups') or []
        tag_count = sum(len(g.tags) for g in groups)
        vlm_count = len(self._active_vlm_texts())
        if vlm_count:
            self.tag_preview_count.setText(f'태그 {tag_count}개 + VLM {vlm_count}개')
        else:
            self.tag_preview_count.setText(f'태그 {tag_count}개')
        self.tag_preview.setPlainText(self.combined_tag_prompt_text())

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
            self.vlm_card.hide()
            return
        self.vlm_card.show()
        pid = self.vlm_result.get('provider', '')
        meta = VLM_PROVIDER_METAS.get(pid, {'short_label': pid})
        model = self.vlm_result.get('model', '')
        cache_mark = ' · 캐시' if self.vlm_result.get('from_cache') else f" · {self.vlm_result.get('elapsed_ms', 0) / 1000:.1f}s"
        scope_mark = ' · 크롭본' if self.vlm_result.get('source_scope') == 'current' else ''
        self.vlm_meta_label.setText(f"V5 보강 · {meta['short_label']} ({model}){cache_mark}{scope_mark}")

        items = self.vlm_result.get('items') or []
        all_ids = [str(it.get('id', '')) for it in items if isinstance(it, dict) and it.get('id')]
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

        for entry in items:
            if not isinstance(entry, dict):
                continue
            item_id = str(entry.get('id', ''))
            cat = str(entry.get('category', 'general'))
            text = str(entry.get('text', '')).strip()
            if not text:
                continue
            cat_label = VLM_DETAIL_CATEGORY_LABELS.get(cat, '디테일')
            color = VLM_DETAIL_CATEGORY_COLORS.get(cat, '#0284c7')
            active = item_id not in self.disabled_vlm_ids
            label = f'[{cat_label}] {text}'
            chip = QPushButton(label)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setProperty('_chip_label', label)
            chip.setProperty('_chip_suffix', '')
            chip.setToolTip(f'{label}\n클릭하면 이 VLM 보강 항목을 켜거나 끕니다.')
            chip.setStyleSheet(_chip_stylesheet(color, active=active))
            chip.clicked.connect(lambda _checked=False, cid=item_id: self._toggle_vlm_chip(cid))
            self.vlm_chip_flow.add(chip)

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
            if need_pack and self._ensure_tag_pack() is None:
                self.tag_pack_notice.setText(
                    '시맨틱 태그 팩(tagpack.json.gz)이 없어 일반 태그만 필터됩니다. 전체 시맨틱 분류를 쓰려면 태그 팩을 배치하세요.'
                )
                self.tag_pack_notice.show()
            else:
                self.tag_pack_notice.hide()
            self._last_partition = None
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

        tag_items = wd_scores_to_tag_items(self.scores)
        cls_key = (id(self.scores), id(pack))
        if self._classifications_cache_key != cls_key:
            self._classifications_cache = classify_tags(tag_items, pack) if pack_available else {}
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

        # 기존 회귀 테스트·목록 보기 호환을 위해 self.tag_list 항상 동기화
        syntax_mode = settings['syntax_mode']
        replace_underscores = settings['replace_underscores']
        for tag in partition['selected']:
            formatted = format_single_tag(tag.name, tag.category, syntax_mode, replace_underscores)
            score_str = f'{tag.confidence:.3f}  ' if tag.confidence is not None else ''
            entry = QListWidgetItem(f'{score_str}{formatted}')
            entry.setData(Qt.ItemDataRole.UserRole, formatted)
            self.tag_list.addItem(entry)

        # 시맨틱 섹션 / 카테고리 그룹별 칩 렌더링
        ui_groups = partition['ui_groups']
        if not ui_groups:
            empty_lbl = caption('현재 임계값·프리셋 조건에 해당하는 태그가 없습니다.')
            empty_lbl.setWordWrap(True)
            self.tag_chips_layout.addWidget(empty_lbl)
        else:
            for grp in ui_groups:
                hdr = caption(f'{grp.label} ({len(grp.tags)})', 'field')
                hdr.setStyleSheet(f'color: {grp.color}; font-weight: 600;')
                self.tag_chips_layout.addWidget(hdr)
                chip_row = Flow(6)
                for tag, formatted in zip(grp.tags, grp.formatted_tags):
                    norm = normalize_tag_name(tag.name)
                    active = norm not in self.disabled_tag_names
                    score_suffix = f' {int(round(tag.confidence * 100))}%' if tag.confidence is not None else ''
                    chip = QPushButton(formatted)
                    chip.setCursor(Qt.CursorShape.PointingHandCursor)
                    chip.setProperty('_chip_label', formatted)
                    chip.setProperty('_chip_suffix', '')
                    chip.setToolTip(f'{formatted}{score_suffix} · 클릭: 토글 · 우클릭: 제외/복사')
                    chip.setStyleSheet(_chip_stylesheet(grp.color, active=active))
                    chip.clicked.connect(lambda _checked=False, n=norm: self._toggle_tag_chip(n))
                    chip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    chip.customContextMenuRequested.connect(
                        lambda pos, btn=chip, n=norm, txt=formatted: self._show_tag_chip_menu(btn, n, txt, pos)
                    )
                    chip_row.add(chip)
                self.tag_chips_layout.addWidget(chip_row)

        excluded = partition['excluded_by_preset']
        if excluded:
            self._pending_excluded_tags = list(excluded)
            self.excluded_section.header.setText(f'프리셋 제외 태그 {len(excluded)}개 (클릭해 예외 포함)')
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
        if self._last_partition is not None:
            from .tag_format import format_copy_groups_to_text
            return format_copy_groups_to_text(self._last_partition['copy_groups'], self._current_tag_format_settings())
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
        self.disabled_tag_names.clear()
        self.included_tag_names.clear()
        self._last_vlm_refusal_provider = None
        if hasattr(self, 'vlm_refusal_banner'):
            self.vlm_refusal_banner.hide()

    def refresh_saved_vlm(self):
        self.vlm_result = None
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
        if self._last_partition and self._last_partition.get('selected'):
            return [t.name for t in self._last_partition['selected']]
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
