# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0·1·2 + **Wave 3-1 완료** `788f95d`, 공개 배포 기준 **0.9.19 베타** `v0.9.19`)
- **현재 단계:** **Wave 3 진행 중** — Wave 3-1 완료 → **다음: Wave 3-2 (AI 태깅·의미 검색 고도화) → Wave 3-3 (편집·탐색·프롬프트 편의)**

## 방금 끝난 일 (Wave 3-1 완료 · 3계열 3차 교차 리뷰 완료)
- **Wave 3-1 검색·색인 심화 가속 (`788f95d`):**
  - `schema.py`(v4 `image_index_meta` 파생 검색 컬럼 + `idx_image_index_path_stamp` 커버링 인덱스 + `FTS_SCHEMA` `image_fts` trigram + 무효화/dirty 트리거), `core.py` `BEGIN IMMEDIATE` 중단·재개 가능 배치 백필·FTS 미지원↔지원 전환 방어·64비트 범위 밖 `mtime_ns` 처리.
  - `library_disk.py`·`discovery.py`·`library_view.py`: FTS5 trigram 사전 필터링 + `image_index_meta` 파생 컬럼 직접 조회(동기화 DB JSON 파싱 0회) + `BEGIN` MVCC 단일 스냅샷 조회; `relink.py`·`data_location.py` 파생 메타/FTS 정합성 유지.
  - `core.py` `inspect_image()` 단일 `Image.open()` 통합 + EXIF Orientation 무디코딩 크기 계산 + `vendor/bmk_prompt_from_image.py` PNG/APNG 무디코딩 trailing 청크 스캔 및 RGBA stealth pnginfo 앞 열 시그니처 선검사(`tests/test_wave3_search_index.py` 13건).

## 직전 완료 요약 (Wave 0 · Wave 1 · Wave 2)
- **Wave 2 (`v0.9.19`):** `notes_ui.py`/`image_edit_ui.py` 분리, 노트 다중검색·동기화 Diff·찾기/바꾸기(2-1), 라이브러리 9종 정렬·A/B 비교·파일 탐색 7종(2-2), `MaskCanvas` 3-레이어·`ToneDialog` 캐싱·회전/반전·Redo(2-3).
- **Wave 1 (1-1~1-4):** 기동 49.6% 단축·SQLite PRAGMA/인덱스·캐시 상한(1-1), 최소 창 `1120×620`·`fit_to_screen`·고DPI/다크 보정(1-2), 전역 단축키·Undo 보존·Stitch/Resize UX(1-3), PyInstaller 안전 슬림화(~36.1 MiB 절감 추정)·릴리스 스크립트 8종 `scripts/release/` 통합(1-4).
- **Wave 0:** 3-Tier 구축, 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py`, `schema`/`ui_helpers`/`viewer` 분리.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 · Wave 2:** ~~전체 완료~~ (`v0.9.19` 공개 배포)
- **Wave 3-1:** ~~완료~~ (`788f95d`)
- **다음 — Wave 3-2:** `semantic.py` ONNX 세션 캐싱·벌크 SQL·NumPy 행렬곱·갤러리 썸네일/점수순 연동, `batch.py`/`tagger.py` `saved_tags` 선조회·compact JSON·대기열 단일 워커 스트리밍·VRAM 해제.
- **다음 — Wave 3-3:** 크롭 변 핸들·비율 스왑·중앙정렬, WebP/JPEG 내보내기, ICC/HDR 실시간 미리보기, 파일 탐색 브레드크럼·자동완성, 와일드카드·프롬프트 가중치 단축키·카운터.

## 열린 결정 / 주의사항
- **EXE 배포 빈도(2026-12-11):** 큰 마일스톤 단위 배포 정책상 Wave 1+2 완료 시점이 첫 대형 릴리스 검토 시점(Wave 1-4 슬림화 실측 용량 포함).
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, 디스크 탐색, 패키징/공개 저장소 경계) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
