# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 + Wave 1-1 반영 완료, 공개 배포판 `v0.9.18` + 미배포 개선 누적)
- **현재 단계:** Wave 1 진행 중 (1-1 완료 → 다음: 1-2 고DPI·치명 UX 버그 수정)

## 방금 끝난 일 (Wave 1-1 완료 · 3계열 교차 리뷰 2차 "발견 없음")
- **기동 속도 49.6% 단축(585.4ms→295.2ms, offscreen 중앙값):** `configure_app` offscreen 전용 폰트 등록, `apply_theme` 동일 테마 중복 적용 스킵 + `build()` 선행 테마 적용, 중복 `refresh_notes()` 제거 및 `note_headers()`/`note_categories()` 경량 조회, PyInstaller 정적 분석 호환 지연 로더(`_LAZY_LOADERS`)·`core`/`color`/`tagger`/`library`/`viewer`/`discovery`/`large_thumbnails` 지연 import(기동 시 `numpy`·`PIL`·`urllib` 등 미로드).
- **SQLite PRAGMA + 보조 인덱스 5종(`SCHEMA_VERSION=2`):** `connect_db` 공통 PRAGMA(`busy_timeout=5000`, `temp_store=MEMORY`, `cache_size=-16000`, 실제 WAL 확인 시 `synchronous=NORMAL`) 및 보조 인덱스 5종(`idx_history_note_id`, `idx_notes_title`, `idx_note_meta_archived_category`, `idx_large_thumbnails_used`, `idx_collection_items_path`) 도입·v1 자동 마이그레이션.
- **UI 상시 부하·디스크 탐색·일괄 삽입:** `ThumbnailPages` 캐시 히트 DB 재연결 제거(`_path_page` 역인덱스, 640히트 1511ms→1.1ms), `disk_browser` 바이트 추적 기반 256 MiB 엄격 정리(`os.scandir`)·LIFO 큐·온디맨드 타이머·`DiskModel` Python Timsort+`DiskProxy` 캐시(5k 정렬/필터 121.8ms→19.9ms), `workspace` 500ms 상시 타이머 유휴 정지·`TrackedJobs`·`favorite_ratings` 메모리 조회, `add_paths` 단일 `beginInsertRows`/`reveal_paths` 일괄 처리.
- **검증:** `tests/test_wave1_perf.py` 6종 회귀 테스트 추가, 전체 단위·Qt 스모크 26종·저장소 정책 통과, 라이트/다크 오프스크린 UI 캡처 6장 시각 확인.

## 직전 완료 요약 (Wave 0)
- 3-Tier 구축(`AGENTS.md`·`STATE.md`·`docs/decisions.md`), 로컬 잔재 `_삭제대기` 이동, 레거시 21개 제거, `scripts/capture_ui.py`·`seed_dev_profile.py` 추가, `schema.py`·`ui_helpers.py`·`viewer.py` 분리 및 `QSettings` 격리 복구.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 (진행 중 — 소스·개발 프로필 검증 누적):**
  1. ~~즉효 성능 개선~~ *(완료)*
  2. **다음 — 고DPI(125%/150%)·치명 UX 버그 수정:** 최소 창 760px 완화, 대형 다이얼로그 9개 클램핑, `hints.py`/`QProgressBar`/`open_saved_note`/`ChipRow`/`pixmap()` DPR/필름스트립 동적 높이 수정 + 오프스크린 전/후 시각 비교.
  3. 핵심 단축키 일관화(`Ctrl+F`·`Ctrl+1/2/3`·`0~5`/`F`·`Ctrl+Z`·뷰어 줌) + `use_original` Undo 보존 + 검색 깜빡임·`StitchDialog` 줌 리셋 제거 + `ResizeDialog` 비율 잠금 + 내보내기 폴더 기억.
  4. 패키징 안전 슬림화(~30–42 MiB 절감 → 2 GiB 여유 ~50–60 MiB) + 로컬 `validation-0.9.18/` 릴리스 스크립트 8개 `scripts/` 통합.
- **Wave 2 (대형 마일스톤 묶음 — EXE 배포 검토 시점):** 5개 영역 핵심 워크플로 고도화(동기화 충돌 Diff, 노트 본문 찾기/바꾸기·정렬·드래그·LoRA 편집·폴링 해시 캐시, 라이브러리 정렬/즉시 A-B Diff, 파일 탐색 개선, `MaskCanvas` 팬/커서/레이어 분리, `ToneDialog` 캐싱, Undo/Redo).
- **Wave 3 (후속 대형 마일스톤):** FTS5/파생 검색 컬럼, `inspect_image` 단일 open·EXIF 무디코딩, `semantic.py`·`batch.py`/`tagger.py` 가속, 크롭/내보내기/브레드크럼 완성.

## 열린 결정 / 주의사항
- **EXE 배포 빈도(2026-12-11):** EXE 빌드·릴리스는 작은 단위마다 하지 않고 **큰 마일스톤 단위(Wave 1+2 등 대형 묶음 완료 또는 치명적 장애 수정 시)**로 낮은 빈도로 묶어 배포한다.
- `v0.9.18` NVIDIA ZIP은 1.982 GiB(2 GiB 한도까지 여유 18.9 MiB) — Wave 1-4 슬림화 전까지 신규 무거운 의존성 추가 금지.
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, 디스크 탐색) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 30개 회귀 테스트가 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
