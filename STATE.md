# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-22 · **브랜치/기준:** `main` (`0.9.20` 공개 릴리스 이후 유지보수 + 안 A 풀패키지 반영)
- **현재 단계:** **시맨틱 태깅(TagOrganizer 4종 프리셋·칩 UI·3종 문법) + 6종 VLM 심층 보강 + WD ConvNeXt v3 구현 및 모드 B 3계열 교차 리뷰(2회) 완료** — 다음: 사용자 승인 시 원격 `push` 및 `v0.9.21`(또는 `v0.10.0`) EXE 빌드·공개 Release 진행

## 방금 끝난 일 (2026-12-22 · 모드 B 3계열 교차 리뷰 2차 종결 + 150% DPI 시각 확인)
- **6종 VLM 심층 보강 (`vlm.py`, `vlm_secrets.py`, `vlm_batch.py`, `tagging_ui.py`):**
  - 클라우드 3종(`Gemini`·`OpenAI`·`OpenRouter`) + 로컬 3종(`Ollama`·`LM Studio`·`Custom`) 지원, 루프백 직접 연결, 모델별 미지원 파라미터 자동 재시도·세션 기억, 모델 목록 조회·연결 테스트, `<think>` 제거 및 잘린 JSON/`MAX_TOKENS`/`length` 차단, 클라우드 안전 필터 거절(`refusal`) 시 로컬 백엔드 원클릭 폴백.
  - **API 키 보안 격리:** `vlm-secrets.private.json`(Windows DPAPI 암호화 필수, 실패 시 평문 폴백 금지·저장 중단, SQLite 저장 실패 시 비밀 파일 롤백, 전체 프로바이더 URL/키 형식 검증, `package_release.py`에서 `*.private.json` 차단).
  - **데스크톱 확장:** SQLite 영구 캐시(`vlm_cache`/`vlm_runs`/`vlm_search`), 원본 전체/크롭 작업본 선택 분석(원본 전송 전 스탬프·SHA256 사전 검증), 선택 이미지 일괄 VLM 보강(이미지 전환 비간섭·클라우드 과금 확인·단일 칩 선택 캐시 일치), 노트 저장(`VLM 보강` 섹션)·라이브러리 검색(`scope='vlm'`/`all`)·의미 검색(`source='vlm'`)·`relink.py`/`data_location.py`/`maintenance.py` 전 경로 연동.
- **TagOrganizer 시맨틱 태깅 & 태깅 탭 UX 개편 (`tag_format.py`, `tagging_ui.py`, `vendor/bmk_tag_organizer_core.py`, `scripts/sync_tagorg.py`, `build_windows.py`):**
  - 4종 프리셋(`캐릭터 디자인`+소품·무기 / `씬 전체` / `포즈 · 구도` / `전체 원본`), 16섹션 의미 정렬·컬러 칩 토글·우클릭 영구 제외·프리셋 제외 태그 펼침 지연 렌더링(무절단), `NAI`/`로컬 \( \)`/`Anima` 3종 문법, VLM 전체 가중치 슬라이더(0.1~2.0), 실시간 복사 프롬프트 미리보기.
  - 태그 팩 번들 경로를 `bmk_studio/tagpack/`으로 분리(`scripts/sync_tagorg.py` 동기화, `BMK_REQUIRE_TAGPACK=1` 릴리스 강제·`build-info.json` 기록).
- **모델 확장 (`model_download.py`):** 공식 다운로드 목록에 `WD ConvNeXt v3` 추가.
- **검증:** 단위 테스트 15건(`test_vlm_and_semantic_tagging.py`) + Qt 스모크(`smoke_vlm_tagging.py`) 추가, 150% DPI 라이트/다크 캡처 시각 확인(체크박스 겹침 수정 후 재확인), `validate.py` 전체 통과.

## 직전 완료 요약 (0.9.20 후속 안정화 · Wave 0~3)
- **0.9.20 안정화 (2026-12-22):** 원본 누락 처리·재연결, 선택 프레임 잔상 수정(`열림` 배지), 160px 온디맨드 썸네일(`SmallThumbnails`), 캐시 정리/안전 백업 초기화(`maintenance.py`).
- **Wave 0~3 (`v0.9.19`~`v0.9.20`):** 3-Tier 구축, 기동 49.6% 단축, SQLite v4 FTS5·파생 컬럼, ONNX single-flight·벡터화 의미 검색, `notes_ui.py`/`image_edit_ui.py` 분리, 크롭 변 핸들·ICC/HDR 미리보기·WebP/JPEG 빠른 내보내기·가중치 단축키.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **다음 단계:** 사용자 승인 시 `origin/main` push → `BMK_REQUIRE_TAGPACK=1` 포함 CPU/NVIDIA EXE 빌드·검증·공개 Release 게시(`docs/RELEASING.md`).

## 열린 결정 / 주의사항
- **EXE 배포 시점(2026-12-22):** 0.9.20 이후 안정화 + 시맨틱 태깅/VLM 풀패키지가 `main`에 반영됨(로컬 커밋 대기/미푸시). 배포 빌드 전 `scripts/sync_tagorg.py`로 `bmk_studio/tagpack/tagpack.json.gz` 최신화 확인.
- 고위험 영역(`tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py`) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
