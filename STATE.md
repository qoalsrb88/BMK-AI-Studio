# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-24 · **작업 브랜치:** `main` (`origin/main` 대비 Phase 1 선형 반영, 미푸시) · **최신 공개 배포:** **`v0.11.0` 베타** (`f7445cd`)
- **현재 단계:** **Prompt Remix 3단계 확장팩 로드맵 착수 — Phase 1(VLM 멀티모달·한글 번역·V5 개별 가중치·줄바꿈 3단·원본↔AI 비교·영↔한 대조 바) 완료 및 `main` 선형 통합** → 다음 작업: **Phase 2(Prompt Remix MVP — 순수 Python 코어 + SQLite v5 + 4번째 탭 `프롬프트 리믹스`)**

## 방금 끝난 일 (2026-12-24 · Prompt Remix Phase 1 완료)
- **VLM 멀티모달 전송 계층 & 한글 번역 동시 수신 (`0c2ab59..5e6d888`):**
  - `bmk_studio/vlm.py`에 `call_vlm_multimodal()` 신설(이미지 0장 텍스트 전용 LLM + 1~N장 멀티 이미지 VLM 공용, Phase 2 리믹스 전송 기반) 및 기존 `_call_gemini_vision`/`_call_openai_vision` 하위 호환 래퍼화.
  - `include_korean`(기본 `True`) 설정·Gemini `responseSchema` `"ko"` 필드·`build_vlm_cache_key` `ko1` 분리·`core.py`/`relink.py` `searchable_vlm_text()` 통일(한글 번역 DB 색인 및 검색 지원).
  - OpenAI `"must contain the word 'json'"` 400 응답의 엔드포인트 캐시 오염 차단 및 `vlm_url_origin()`(스킴·호스트·유효 포트) 기반 타 계정 미복호화 DPAPI 키 보호(`tagging_ui.py`·`settings_hub.py` 통일).
- **V5 개별 가중치·줄바꿈 3단·원본↔AI 비교·하단 대조 바 (`tag_format.py`, `tagging_ui.py`, `ui/tag_widgets.py`):**
  - `build_vlm_output_segments()`(개별 가중치 오버라이드·인접 동일 가중치 자동 병합·`weight`/`sentence`/`block` 3단 줄바꿈) + 인라인 가중치 드로어(`0.7~1.4` 퀵 프리셋) + `RichPromptPreview` HTML 줄바꿈 일치.
  - `parse_prompt_tags()` / `compare_source_and_ai_tags()`(NAI V4 캐릭터 긍정 캡션 포함, 카오모지·이모티콘·`artist:` 보존, 연속 LoRA·혼합 중첩 가중치 정리) + 비교 모드와 AI 추정 태그(`_last_ai_partition`)·VLM 앵커 완전 분리.
  - 태깅 탭 하단 고정 1줄 영↔한 즉시 대조 바(`tag_hover_bar`) + `SemanticTagChip` 호버 시그널.
- **검증 및 모드 B 2회 이종 교차 리뷰:** Codex(`gpt-6.3-astra`) + Claude(`cc1`, `claude-opus-5-6`) 1·2차 교차 리뷰 지적 전체 반영, 오프스크린 UI 캡처(100%/125%, 라이트/다크) 시각 확인, 전체 단위 + 28개 Qt 스위트 통과.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
1. **Prompt Remix Phase 2 (MVP — 새 세션 인계 권장, `.local/handoff.md` 참조):**
   - `bmk_studio/remix_core/` 순수 Python 이식(`types`, `slots`, `prompt_compiler`, `history_tree`, `presets`, `engine` — `booru-tag-extractor` 레시피 JSON `schemaVersion: 1` 호환).
   - SQLite `SCHEMA_VERSION` 4→5(`remix_cards`, `remix_history`, `remix_recipes`) + `remix_store.py`.
   - 상단 4번째 메인 탭 `프롬프트 리믹스` (`Ctrl+4`, 3컬럼 `QSplitter`, 심플↔고급 토글, 4단계 창의성, 내장 5종 레시피) + 라이브러리 다중 선택(`FloatingBatchBar`)·태깅·노트 유입 및 노트 저장·작업 프롬프트 배출.
2. **Prompt Remix Phase 3 (고급 완성):** 멀티 레퍼런스 이미지(최대 6장·역할 라벨·카드 이미지 참조 ON), 3안 동시 비교 탭, 결과 칩 개별 ON/OFF, Git-Graph 분기 트리·상세 Diff·별표 필터, 커스텀 레시피 CRUD·JSON Export/Import.
3. **타 물리 PC 실기 호환성 확인 & 다음 EXE 묶음 배포:** Phase 1~3 완료 후 통합 검증 및 릴리스 진행.

## 열린 결정 / 주의사항
- **고위험 영역:** `tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `schema.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py`, `ui/settings_hub.py` 변경 시 이종 교차 리뷰 필수.
- **기존 회귀 계약 유지:** 초기 테마 `'light'`, `MainTabsMixin` 인덱스 `0/1/2` 불변(4번째 탭은 `3`), `SettingsHubDialog` 위젯 순서, `QProgressBar` `min-height:22px;`, `QTabBar` `font-weight: 600`, `Studio` 파사드, DirectWrite AA·14px 스케일·`keepGrid` 레이아웃.
- **참고 안내:** `include_korean` 기본값이 `True`로 도입되어 기존 `ko` 미포함 VLM 캐시와 키가 분리됨(릴리스 노트에 1줄 안내 권장).

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `.local/handoff.md` — Phase 2 새 세션 인계서(상세 설계·파일 지도·다음 명령)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
