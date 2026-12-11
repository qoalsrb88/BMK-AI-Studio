# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 + Wave 1 전체 + **Wave 2 전체(2-1~2-3) 완료**, 공개 배포판 `v0.9.18` + 미배포 개선 누적)
- **현재 단계:** Wave 2 전체 완료 → **다음: Wave 1+2 대형 묶음 EXE 배포 검토(푸시·릴리스 빌드·검증) 또는 Wave 3 착수**

## 방금 끝난 일 (Wave 2 전체 완료 · 2-1/2-2 3계열 교차 리뷰 + 150% DPI 시각 확인 완료)
- **사전 구조 분리 리팩토링 (별도 커밋·기존 테스트 무변경 통과):**
  - `bmk_studio/notes_ui.py` (`NotesMixin`, `0ad3369`) · `bmk_studio/image_edit_ui.py` (`ImageEditMixin`, `d42166c`) 분리로 `app.py` 비대화 해소(`Studio` 파사드·지연 로드·테스트 패치 호환성 유지).
- **Wave 2-1 노트·프롬프트·ComfyUI 동기화 고도화 (`94fbc89` → 3계열 3차 리뷰 반영 `0f450fe`):**
  - `schema.py`(v3 `idx_note_sync_path`), `core.py` 다중 단어 AND 검색·JSON 키 제외·`_note_search_cache`·정렬 3종·일괄 이동/보관/폴더명 변경.
  - `note_sync.py` 영속 스탬프 해시 캐시·지연 파싱·비-노트 스킵 캐시·`os.scandir`·Windows 정션/심볼릭 링크 루트 탈출 차단(`resolve().relative_to()`, `to_trash()` 루트 검증).
  - `note_sync_ui.py` 충돌 나란히/통합 Diff, `notes_ui.py` `NoteTreeWidget` 드래그 이동·`NoteFindReplaceBar`(UTF-16 정확 오프셋·3칸 일괄 `Ctrl+Z`), `note_fields.py` `<lora:...>` 파싱/붙여넣기·체크박스 수정, `dialogs.py` 버전 이력 Diff(`tests/test_wave2_notes_sync.py`).
- **Wave 2-2 이미지 라이브러리·파일 탐색 고도화 (`7adaf2c` → 3계열 2차 리뷰 반영 `1a7f0a0`):**
  - 라이브러리 9종 정렬(`seed_mtime_meta` JSON 0회 기동 + `ensure_sort_meta` 워커 1회 파싱 지연 적재 + 200ms 디바운스), 2장 선택 즉시 A/B 비교 및 프롬프트·NovelAI `characters` Diff(`compare_browser.py`), `A` 고정 배지(`cards.py`), 인스펙터 1클릭 즐겨찾기·별점·컬렉션 칩 해제, 핵심 파라미터 요약(`metadata.py`).
  - 파일 탐색 7종 개선: 정렬 저장, 뒤로/앞으로가기 `QItemSelection` 다중 선택 + 100장+ `Batched` 스크롤 복원, 라이브러리 `등록` 배지, 이미지 더블클릭 작업 화면 진입(열기 성공 시만 등록·`Enter`/클릭 격리 유지), 우측 수직 스플리터, 메타 요약 원문 복사, 필터 결과 수(`tests/test_wave2_lib_explorer.py`).
- **Wave 2-3 이미지 편집 고도화 (`979755e`):**
  - `MaskCanvas`/`MaskDialog`: 베이스·오버레이·실제 크기 원형 브러시 커서 3-레이어 분리(`alpha_composite` 제거), Space/중클릭 팬, `[`/`]`·`X`·`Ctrl+Z/Y` 단축키 및 Redo 스택.
  - `ToneDialog`: `strength`별 `corrected` 캐싱으로 분할 슬라이더 드래그 시 `apply_tone_delta()` 재호출 0회.
  - 반시계 90°·시계 90°·180° 회전, 좌우/상하 반전, 이미지 Redo 스택(`Ctrl+Shift+Z`/`Ctrl+Y`, 텍스트 포커스 존중), 원본/작업본 원클릭 상태 배지 및 Undo 복구 가능한 편집 초기화(`tests/test_wave2_image_edit.py`).

## 직전 완료 요약 (Wave 0 · Wave 1)
- **Wave 1 (1-1~1-4):** 기동 49.6% 단축·SQLite PRAGMA/인덱스·캐시 상한(1-1), 최소 창 `1120×620`·`fit_to_screen`·고DPI/다크 보정(1-2), 전역 단축키·Undo 보존·Stitch/Resize UX(1-3), PyInstaller 안전 슬림화(~36.1 MiB 절감 추정)·릴리스 스크립트 8종 `scripts/release/` 통합(1-4).
- **Wave 0:** 3-Tier 구축, 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py`, `schema`/`ui_helpers`/`viewer` 분리.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 · Wave 2:** ~~전체 완료~~ *(미푸시 로컬 커밋 누적 상태)*
- **권장 다음 단계 — Wave 1+2 대형 묶음 EXE 배포 검토:** `origin/main` 푸시 → `scripts/build_windows.py`·`scripts/release/` 파이프라인으로 CPU/NVIDIA 빌드·실측 용량 확인·격리 검증·공개 Release 게시.
- **후속 — Wave 3 (대형 마일스톤):** FTS5/파생 검색 컬럼, `inspect_image` 단일 open·EXIF 무디코딩, `semantic.py`·`batch.py`/`tagger.py` 가속, 크롭/내보내기/브레드크럼 완성.

## 열린 결정 / 주의사항
- **EXE 배포 빈도(2026-12-11):** 큰 마일스톤 단위 배포 정책상 Wave 1+2 완료 시점이 첫 대형 릴리스 검토 시점(Wave 1-4 슬림화 실측 용량 포함).
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, 디스크 탐색, 패키징/공개 저장소 경계) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
