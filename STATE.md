# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 반영 완료, 공개 배포판 `v0.9.18` + 미배포 안정화 4건 누적)
- **현재 단계:** Wave 0 완료 → Wave 1 (즉효 성능·고DPI·치명 UX·단축키·패키징 슬림화) 착수 준비

## 방금 끝난 일 (Wave 0 전체 완료)
- **0-1. 3-Tier 구축:** `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `STATE.md`, `docs/decisions.md`, `docs/archive/README.md` 구성, `.gitignore`/`scripts/check_repository.py`/`.claude/orchestra.json` 동기화, `docs/HANDOFF.md`·`USAGE.md`·`DEVELOPMENT.md` 중복·드리프트 정리.
- **0-2. 로컬 잔재 정리:** 미추적 구버전 문서 8개와 루트 `third_party_licenses/` 폴더를 `H:\_삭제대기`로 안전 이동.
- **0-3. 레거시 21개 제거:** 비공개 로그인·서명·자동설치 14개 + 레거시 테스트·`release_gate.py` 5개 + 미사용 vendor 2개 제거, `updates.py` EXE 누출 분기 차단, `check_repository.py` 미스테이지 삭제 크래시 수정.
- **0-4. 시각 검증·샘플 도구:** `scripts/capture_ui.py`(라이트/다크·최소창·고DPI 100/125/150%, 60장 베이스라인 확인) 및 `scripts/seed_dev_profile.py`(실사용 차단 가드·멱등성 검증) 추가.
- **0-5. 구조 기반 리팩토링 (3계열 교차 리뷰 완료):** `bmk_studio/schema.py`·`ui_helpers.py`·`viewer.py` 분리로 순환 import 해소, `library.sqlite3` `PRAGMA user_version=1` 도입, `QSettings` 프로필 격리 복구(실사용 최초 1회 SQLite 이관 + `local-settings.json` 비-객체 방어).

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 (다음 — 소스·개발 프로필 검증 누적):**
  1. 즉효 성능 개선: 기동 속도 40~60% 단축(offscreen 전용 폰트·중복 테마/노트 리빌드 제거·지연 import), SQLite PRAGMA+보조 인덱스 5종, `ThumbnailPages` 캐시 히트 DB 재연결 제거, `disk_browser` 캐시 `glob`/LIFO/`DiskProxy` 캐시, `workspace` 500ms 타이머, `add_paths` 일괄 삽입. *(※ `core.py`·디스크 탐색 교차 리뷰)*
  2. 고DPI(125%/150%)·치명 UX 버그 수정: 최소 창 760px 완화, 대형 다이얼로그 9개 클램핑, `hints.py`/`QProgressBar`/`open_saved_note`/`ChipRow`/`pixmap()` DPR/필름스트립 동적 높이 수정 + 오프스크린 전/후 시각 비교.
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
