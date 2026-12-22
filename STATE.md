# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-22 · **브랜치/기준:** `main` (`0.9.20` 공개 릴리스 이후 유지보수 반영)
- **현재 단계:** **원본 누락 정리·선택 프레임 리페인트·160px 온디맨드 썸네일·데이터 클린업/초기화 완료** — 실사용 바로가기(`0.9.20-NVIDIA`) 전환 및 구버전(`0.9.19`) 정리 완료 상태; 다음: 후속 개선이 모이거나 필요 시 `v0.9.21` EXE 배포 결정

## 방금 끝난 일 (2026-12-22 · 모드 B 3계열 교차 리뷰 2차 종결 + 150% DPI 시각 확인)
- **원본 누락 파일 처리 (`app.py`, `workspace.py`):**
  - 삭제·이동된 라이브러리 항목 클릭(`load`) 시 원시 `[Errno 2]` 대신 `[목록에서 제거 / 이동한 원본 재연결… / 닫기]` 안내 창 제공, A/B 비교 누락 파일 한글 안내 보완.
  - 목록 관리·배경 우클릭 메뉴에 백그라운드 스캔·확인 팝업 기반 `'원본 없는 항목 정리…'` 추가(기존 `remove_library_paths` 숨김·보관 작업 보존·Undo 지원), `undo_library_removal()`에서 누락 항목의 목록·정렬 메타(`image_index_meta`) 즉시 복원 보강.
- **선택 프레임 잔상 수정 & 시각 구분 (`cards.py`, `app.py`):**
  - `Studio.load()`에서 `self.path` 전환 시 `library.viewport().update()` 호출로 이전 `current` 카드 1.2px 테두리 잔상 누적 버그 수정.
  - `paint_card()`에서 `current` 카드는 파란 선택 테두리(`accent`) 대신 중립 테두리(`border`) + 우측 하단 `'열림'` 배지(`#0f766e`)로 구분.
- **160px 온디맨드 썸네일 & 데이터 정리/초기화 (`small_thumbnails.py`, `maintenance.py`, `discovery_ui.py`, `library_disk.py`, `library_view.py`, `data_location.py`, `background.py`, `app.py`):**
  - `SmallThumbnails`/`SmallThumbnailJob`: 비어 있는 `image_index.thumbnail`을 화면에 보이는 카드부터 백그라운드 온디맨드 재생성(DB·캐시 반영, 유사/의미 검색 창 실시간 아이콘 갱신, 외장 드라이브 재연결 시 `failed` 자동 무효화).
  - 전역 설정 `데이터와 업데이트`에 **종료 시 썸네일 캐시 초기화(기본 OFF)**, **캐시·임시 데이터 정리…**(SHA256 폴더 썸네일 + 160px/512px + 유사/의미 캐시 + DB `VACUUM`, 노트·설정·라이브러리 유지), **사용자 데이터 초기화…**(BMK 관리 항목만 `os.rename`으로 `.reset-backup-<시각>` 백업 이동 + `exports`/`models`/`wildcards` 기본 유지 + 부분 실패 역순 롤백·`ResetRollbackError` 안전 종료 + 종료 중 DB 재생성 차단) 구현.
  - 회귀 테스트 `tests/test_library_cleanup_fixes.py` 7건 및 `tests/smoke_library.py` 갱신, 150% DPI(라이트/다크) 라이브러리·설정 화면 재캡처 확인 완료.

## 직전 완료 요약 (Wave 0 · Wave 1 · Wave 2 · Wave 3)
- **Wave 3 (`v0.9.20`):** SQLite v4 FTS5·파생 검색 컬럼(3-1), ONNX single-flight·벡터화 의미 검색·배치 태깅(3-2), 크롭 변 핸들·ICC/HDR 미리보기·WebP/JPEG 빠른 내보내기·브레드크럼·프롬프트 가중치 단축키(3-3).
- **Wave 2 (`v0.9.19`):** `notes_ui.py`/`image_edit_ui.py` 분리, 노트 다중검색·동기화 Diff·찾기/바꾸기(2-1), 라이브러리 9종 정렬·A/B 비교·파일 탐색 7종(2-2), `MaskCanvas` 3-레이어·`ToneDialog` 캐싱·회전/반전·Redo(2-3).
- **Wave 0~1:** 3-Tier 구축, 레거시 정리, 기동 49.6% 단축, SQLite PRAGMA/캐시 상한, 최소 창 `1120×620`·고DPI/다크 보정, 전역 단축키, PyInstaller 안전 슬림화·릴리스 스크립트 통합.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 0 · 1 · 2 · 3 + 0.9.20 후속 안정화:** ~~완료~~ (`main` 반영)
- **다음 검토:** 실사용 ComfyUI `bmk_notes` 직접 연결 확인(선택) 및 `v0.9.21` EXE 배포 시점 결정(추가 개선 묶음 또는 현재 안정화 단독 배포).

## 열린 결정 / 주의사항
- **EXE 배포 시점(2026-12-22):** `0.9.20` 이후 누락 파일 처리·선택 잔상 버그·썸네일/데이터 정리 기능이 `main`에 추가됨(미배포 소스). 사용자 요청 시 `v0.9.21` EXE 빌드·공개 Release 진행.
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, 디스크 탐색, 패키징/공개 저장소 경계) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
