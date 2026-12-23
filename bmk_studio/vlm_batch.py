"""비동기 단일·일괄 VLM 보강 및 연결/모델 조회 워커 (QThread)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from PySide6.QtCore import QThread, Signal

from .core import Store, file_stamp, fingerprint
from .tag_format import compute_vlm_anchor_tags, load_bundled_tag_pack, merge_tag_format_settings
from .vlm import (
    VlmError,
    build_vlm_cache_key,
    enrich_image_with_vlm,
    list_vlm_models,
    merge_vlm_settings,
    prepare_image_for_vlm,
    searchable_vlm_text,
    test_vlm_connection,
)


class VlmSingleJob(QThread):
    """현재 이미지(원본 또는 크롭/작업본) 1건에 대해 VLM 심층 보강을 수행합니다."""

    result_ready = Signal(object)
    failed = Signal(str, str, str)  # (code, message, provider)

    def __init__(
        self,
        *,
        root: Path | str,
        path: str,
        stamp: str,
        image_source: Any,
        anchor_tags: Sequence[str],
        settings: Mapping[str, Any],
        secrets: Mapping[str, str],
        extraction_preset: str,
        include_design_props: bool,
        provider_override: Optional[str] = None,
        source_scope: str = 'source',
        expected_hash: Optional[str] = None,
        force_refresh: bool = False,
        generation: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.root = Path(root)
        self.path = str(Path(path).resolve())
        self.stamp = stamp
        self.image_source = image_source
        self.anchor_tags = list(anchor_tags)
        self.settings = merge_vlm_settings(settings)
        self.secrets = dict(secrets)
        self.extraction_preset = extraction_preset
        self.include_design_props = bool(include_design_props)
        self.provider_override = provider_override
        self.source_scope = source_scope
        self.expected_hash = expected_hash
        self.force_refresh = bool(force_refresh)
        self.generation = int(generation)
        self.outcome = '완료'

    def run(self):
        provider = self.provider_override or self.settings['active_provider']
        store = Store(self.root)
        try:
            if self.isInterruptionRequested():
                self.outcome = '취소됨'
                self.failed.emit('aborted', 'VLM 보강을 취소했습니다.', provider)
                return

            if self.source_scope == 'source':
                if not Path(self.path).is_file():
                    raise VlmError('invalid_config', '원본 이미지 파일을 찾을 수 없습니다.', provider=provider)
                if file_stamp(self.path) != self.stamp:
                    raise VlmError('aborted', '화면에 열린 원본과 디스크 파일이 달라 VLM 전송을 중단했습니다. 이미지를 다시 열어 주세요.', provider=provider)
                image_digest = fingerprint(self.path)
                if self.expected_hash and image_digest != self.expected_hash:
                    raise VlmError('aborted', '화면에 열린 원본 해시와 디스크 파일이 달라 VLM 전송을 중단했습니다. 이미지를 다시 열어 주세요.', provider=provider)
                if file_stamp(self.path) != self.stamp:
                    raise VlmError('aborted', '원본 파일을 읽는 중 내용이 변경되어 VLM 전송을 중단했습니다.', provider=provider)
                prepared = prepare_image_for_vlm(self.image_source, self.settings['max_dimension'], 85)
                if file_stamp(self.path) != self.stamp:
                    raise VlmError('aborted', '이미지 준비 중 원본 파일이 변경되어 VLM 전송을 중단했습니다.', provider=provider)
            else:
                prepared = prepare_image_for_vlm(self.image_source, self.settings['max_dimension'], 85)
                image_digest = prepared.content_sha256
            profile = self.settings['profiles'][provider]
            cache_key = build_vlm_cache_key(
                image_digest=image_digest,
                provider=provider,
                base_url=profile['base_url'],
                model=profile['model'],
                extraction_preset=self.extraction_preset,
                include_design_props=self.include_design_props,
                style=self.settings['style'],
                depth=self.settings['depth'],
                max_dimension=self.settings['max_dimension'],
                reasoning_effort=self.settings['reasoning_effort'],
                custom_instruction=self.settings['custom_instruction'],
                anchor_tags=self.anchor_tags,
                source_scope=self.source_scope,
                include_korean=bool(self.settings.get('include_korean', True)),
            )

            cached = None if self.force_refresh else store.vlm_cache(cache_key)
            if cached is not None:
                result = dict(cached)
                result['from_cache'] = True
            else:
                result = enrich_image_with_vlm(
                    image_source=self.image_source,
                    anchor_tags=self.anchor_tags,
                    settings=self.settings,
                    secrets=self.secrets,
                    extraction_preset=self.extraction_preset,
                    include_design_props=self.include_design_props,
                    provider_override=provider,
                    source_scope=self.source_scope,
                    cancelled=self.isInterruptionRequested,
                    prepared_image=prepared,
                )

            if self.source_scope == 'source' and Path(self.path).is_file() and file_stamp(self.path) != self.stamp:
                raise VlmError('aborted', '분석 중 원본 파일이 변경되어 결과를 저장하지 않았습니다.', provider=provider)

            store.record_vlm_run(
                self.path,
                self.source_scope,
                self.stamp,
                cache_key,
                result,
                update_search=(self.source_scope == 'source'),
            )
            self.result_ready.emit({
                'path': self.path,
                'stamp': self.stamp,
                'source_scope': self.source_scope,
                'generation': self.generation,
                'result': result,
                'vlm_search_text': searchable_vlm_text(result),
            })
        except VlmError as exc:
            self.outcome = '취소됨' if exc.code == 'aborted' else '오류'
            self.failed.emit(exc.code, str(exc), exc.provider or provider)
        except Exception as exc:
            self.outcome = '오류'
            self.failed.emit('server', str(exc), provider)
        finally:
            store.db.close()


class VlmBatchJob(QThread):
    """선택된 여러 이미지를 백그라운드에서 순차 VLM 보강합니다(SQLite 영구 캐시 우선)."""

    item_ready = Signal(object)
    item_failed = Signal(str, str)
    progress = Signal(int, int)
    summary = Signal(object)

    def __init__(
        self,
        *,
        paths: Sequence[str],
        root: Path | str,
        settings: Mapping[str, Any],
        secrets: Mapping[str, str],
        extraction_preset: str,
        include_design_props: bool,
        model_signature: str = '',
        general_threshold: float = 0.35,
        character_threshold: float = 0.75,
        tag_format: Optional[Mapping[str, Any]] = None,
        anchor_overrides: Optional[Mapping[str, Sequence[str]]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.paths = list(dict.fromkeys(str(Path(p).resolve()) for p in paths))
        self.root = Path(root)
        self.settings = merge_vlm_settings(settings)
        self.secrets = dict(secrets)
        self.extraction_preset = extraction_preset
        self.include_design_props = bool(include_design_props)
        self.model_signature = model_signature
        merged_fmt = merge_tag_format_settings(tag_format)
        merged_fmt['extraction_preset'] = extraction_preset
        merged_fmt['include_design_props'] = bool(include_design_props)
        merged_fmt['general_threshold'] = float(general_threshold)
        merged_fmt['character_threshold'] = float(character_threshold)
        self.tag_format = merged_fmt
        self.anchor_overrides = {
            str(Path(k).resolve()): list(v)
            for k, v in (anchor_overrides or {}).items()
        }
        self.stats = {'completed': 0, 'cached': 0, 'failed': 0, 'cancelled': False, 'total': len(self.paths)}
        self.outcome = '완료'

    def cancel(self):
        self.requestInterruption()

    def _anchor_tags_for(self, store: Store, path: str, stamp: str, pack) -> list[str]:
        if path in self.anchor_overrides:
            return list(self.anchor_overrides[path])
        if not self.model_signature:
            return []
        saved = store.saved_tags(path, self.model_signature, stamp)
        if not isinstance(saved, dict):
            return []
        return compute_vlm_anchor_tags(saved, self.tag_format, pack=pack)

    def run(self):
        provider = self.settings['active_provider']
        profile = self.settings['profiles'][provider]
        pack = load_bundled_tag_pack(self.root)
        store = Store(self.root)
        try:
            for path in self.paths:
                if self.isInterruptionRequested():
                    break
                try:
                    stamp = file_stamp(path)
                    digest = fingerprint(path)
                    if stamp != file_stamp(path):
                        raise ValueError('파일을 읽는 중 내용이 변경되었습니다.')
                    anchors = self._anchor_tags_for(store, path, stamp, pack)
                    cache_key = build_vlm_cache_key(
                        image_digest=digest,
                        provider=provider,
                        base_url=profile['base_url'],
                        model=profile['model'],
                        extraction_preset=self.extraction_preset,
                        include_design_props=self.include_design_props,
                        style=self.settings['style'],
                        depth=self.settings['depth'],
                        max_dimension=self.settings['max_dimension'],
                        reasoning_effort=self.settings['reasoning_effort'],
                        custom_instruction=self.settings['custom_instruction'],
                        anchor_tags=anchors,
                        source_scope='source',
                        include_korean=bool(self.settings.get('include_korean', True)),
                    )
                    cached = store.vlm_cache(cache_key)
                    if cached is not None:
                        result = dict(cached)
                        result['from_cache'] = True
                        self.stats['cached'] += 1
                    else:
                        result = enrich_image_with_vlm(
                            image_source=path,
                            anchor_tags=anchors,
                            settings=self.settings,
                            secrets=self.secrets,
                            extraction_preset=self.extraction_preset,
                            include_design_props=self.include_design_props,
                            provider_override=provider,
                            source_scope='source',
                            cancelled=self.isInterruptionRequested,
                        )
                    if file_stamp(path) != stamp:
                        raise ValueError('분석 중 이미지가 변경되어 결과를 저장하지 않았습니다.')
                    store.record_vlm_run(path, 'source', stamp, cache_key, result, update_search=True)
                    self.stats['completed'] += 1
                    self.item_ready.emit({
                        'path': path,
                        'stamp': stamp,
                        'result': result,
                        'cached': bool(result.get('from_cache')),
                        'vlm_search_text': searchable_vlm_text(result),
                    })
                except VlmError as exc:
                    if exc.code == 'aborted':
                        break
                    self.stats['failed'] += 1
                    self.item_failed.emit(path, str(exc))
                    if exc.code in ('auth', 'invalid_config'):
                        self.stats['fatal'] = str(exc)
                        break
                except Exception as exc:
                    self.stats['failed'] += 1
                    self.item_failed.emit(path, str(exc))
                self.progress.emit(self.stats['completed'] + self.stats['failed'], self.stats['total'])
        finally:
            self.stats['cancelled'] = self.isInterruptionRequested()
            if self.stats['cancelled']:
                self.outcome = '취소됨'
            elif self.stats.get('fatal'):
                self.outcome = '오류'
            store.db.close()
            self.summary.emit(dict(self.stats))


class VlmProbeJob(QThread):
    """VLM 모델 목록 조회 또는 연결 테스트를 비동기로 수행합니다."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, *, action: str, provider: str, base_url: str, model: str = '', api_key: str = '', parent=None):
        super().__init__(parent)
        self.action = action
        self.provider = provider
        self.base_url = base_url
        self.model = model
        self.api_key = api_key
        self.outcome = '완료'

    def run(self):
        try:
            if self.action == 'models':
                models = list_vlm_models(
                    provider=self.provider,
                    base_url=self.base_url,
                    api_key=self.api_key,
                    cancelled=self.isInterruptionRequested,
                )
                self.done.emit(models)
            else:
                info = test_vlm_connection(
                    provider=self.provider,
                    base_url=self.base_url,
                    model=self.model,
                    api_key=self.api_key,
                    cancelled=self.isInterruptionRequested,
                )
                self.done.emit(info)
        except Exception as exc:
            self.outcome = '오류'
            self.failed.emit(str(exc))
