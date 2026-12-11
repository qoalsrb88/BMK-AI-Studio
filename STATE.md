# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 + Wave 1-1·1-2 반영 완료, 공개 배포판 `v0.9.18` + 미배포 개선 누적)
- **현재 단계:** Wave 1 진행 중 (1-1·1-2 완료 → 다음: 1-3 핵심 단축키·UX 일관화)

## 방금 끝난 일 (Wave 1-2 완료 · 모드 A 단독 완결 · 전/후 고DPI 시각 확인)
- **고DPI 창/다이얼로그 화면 맞춤:** 최소 창 크기를 `1120×760`→`1120×620`으로 완화(1080p @ 150% 논리 작업영역 수용·`gallery_toolbar` 잘림 0px 유지). `ui_helpers.fit_to_screen()` 도입으로 대형 다이얼로그 9개(`BrowserCompare`, `Compare`, `Resize`, `Mask`, `Tone`, `Revision`, `Stitch`, `Wildcard`, `NoteTransfer`) 및 설정/노트/편집 세션/발견 다이얼로그가 현재 화면 `availableGeometry()`를 넘지 않게 클램핑.
- **치명 UX·렌더링 버그 6건 수정:**
  - `hints.py`: QSS `pixelSize` 폰트(`pointSizeF()==-1`)에서 `setPointSizeF(-0.5)` 경고·크기 축소 버그 수정(`pixelSize` 분기 + `try...finally: painter.end()`).
  - `appearance.py`·`explorer_navigation.py`: `QProgressBar` `max-height:16px` 잘림 제거(`min-height:22px`), `pixmap()` HiDPI DPR 스케일 렌더링·캐시 키 분리 및 `CardDelegate` DPR 전달.
  - `main_tabs.py`: `open_saved_note` 영구 전체 폭 점유 → 닫기(`×`)·열기·노트 탭 전환·12초 자동 숨김 지원 컴팩트 `saved_note_banner`로 교체(속성·`.click()` 호환 유지).
  - `chips.py`: `ChipRow`/`Flow` 긴 칩 폭 초과 시 `  ×` 유지 말줄임 + 원문 툴팁 + `minimumSizeHint` 너비 `0` + `showEvent` 재배치(짧은 칩 원문 유지).
  - `workspace.py`·`app.py`: 필름스트립 고정 높이 → 폰트 메트릭·가로 스크롤바 기반 동적 높이(`filmstrip_height`), 620px @ 150% 시각 확인 중 발견된 태깅 탭 세로 겹침·우측 잘림을 `QScrollArea`(`tag_scroll`)와 `flow(...)` 배치로 해소.
- **검증:** `tests/test_wave1_ux_dpi.py` 5종 추가, 전체 단위·Qt 스모크·저장소 정책 통과, 라이트/다크 × 100/125/150% × `1120×760`/`1120×620` + 수정 위젯 4종 오프스크린 PNG 전/후 직접 육안 확인.

## 직전 완료 요약 (Wave 0 · Wave 1-1)
- **Wave 1-1:** 기동 속도 49.6% 단축(585.4ms→295.2ms), SQLite PRAGMA·보조 인덱스 5종(`SCHEMA_VERSION=2`), `ThumbnailPages` 캐시 DB 재연결 제거, `disk_browser` 256 MiB 엄격 캐시·LIFO·Timsort, 유휴 500ms 타이머 정지, `add_paths` 일괄 삽입(3계열 교차 리뷰 2차 "발견 없음").
- **Wave 0:** 3-Tier 구축(`AGENTS.md`·`STATE.md`·`docs/decisions.md`), 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py` 추가, `schema`/`ui_helpers`/`viewer` 분리·`QSettings` 격리 복구.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 (진행 중 — 소스·개발 프로필 검증 누적):**
  1. ~~즉효 성능 개선~~ *(완료)*
  2. ~~고DPI(125%/150%)·치명 UX 버그 수정~~ *(완료)*
  3. **다음 — 핵심 단축키 일관화 & 편집/검색 UX 보강:** `Ctrl+F`·`Ctrl+1/2/3`·`0~5`/`F`·`Ctrl+Z`·뷰어 줌 일관화 + `use_original` Undo 보존 + 검색 깜빡임·`StitchDialog` 줌 리셋 제거 + `ResizeDialog` 비율 잠금 + 내보내기 폴더 기억.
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
