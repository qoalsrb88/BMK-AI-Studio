# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 + Wave 1-1·1-2·1-3 반영 완료, 공개 배포판 `v0.9.18` + 미배포 개선 누적)
- **현재 단계:** Wave 1 진행 중 (1-1~1-3 완료 → 다음: 1-4 패키징 슬림화·릴리스 스크립트 통합)

## 방금 끝난 일 (Wave 1-3 완료 · 모드 A 단독 완결 · 150% DPI 시각 확인)
- **핵심 단축키 일관화:** `Studio` 전역 `Ctrl+F`(활성 탭 검색창 포커스+전체 선택, 접힌 검색 섹션 자동 펼침, `explorer_navigation` 중복 제거로 충돌 0건), `Ctrl+1/2/3`(파일 탐색·이미지 라이브러리·노트 전환 + 탭 툴팁), `Ctrl+Z`(텍스트 입력 위젯 포커스 시 텍스트 Undo 유지·그 외 이미지 편집 Undo + `MaskDialog` `Ctrl+Z` 획 취소), 뷰어 줌(`Viewer` 포커스 `+`/`=`/`-`/`0`/`1` 및 창 수준 `Ctrl+=`/`Ctrl++`/`Ctrl+-`/`Ctrl+0`), `LibraryView` 포커스 `0~5`(개인 별점)·`F`(즐겨찾기 토글, 텍스트 입력 포커스 방해 없음).
- **편집·검색·다이얼로그·내보내기 UX 보강:**
  - `app.py`: `use_original()`·`use_branch()`가 `setPlainText` 대신 `replace_text`를 사용해 `Ctrl+Z` 복구 보존. 프로필별 `window.export_dir`에 최근 내보내기 폴더를 기억(`export_image`·`export_tags`·`export_note`, 폴더 삭제 시 기본 경로 안전 폴백).
  - `library_view.py`: DB 검색 중 현재 표시 행이 있을 때 이전 결과를 유지해 키 입력·별점 변경 시 0개 깜빡임 제거(검색어 비우기 즉시 복원, 0개 상태·`smoke_ux` 호환 유지).
  - `stitch_dialog.py`·`dialogs.py`: `StitchDialog` 최초 1회만 `fit_view()` 실행(파라미터 변경 시 줌·팬 유지 + 명시적 `화면 맞춤` 버튼 추가), `ImageCanvas` 동일 크기 픽스맵 in-place 교체, `ResizeDialog` `비율 유지`(`lock_ratio`) 체크박스 추가(프리셋 비율 상이 시 정확한 프리셋 적용 및 자동 해제).
- **검증:** `tests/test_wave1_shortcuts_ux.py` 8종 추가, 전체 단위·Qt 스모크 26종·저장소 정책 통과, `ResizeDialog`·`StitchDialog` 라이트/다크 150% DPI 오프스크린 PNG 직접 육안 확인.

## 직전 완료 요약 (Wave 0 · Wave 1-1 · Wave 1-2)
- **Wave 1-2:** 최소 창 `1120×620` 완화, `fit_to_screen()` 대형 다이얼로그 클램핑, `hints.py` `pixelSize` 분기, `QProgressBar` `22px`·`pixmap()` DPR·`saved_note_banner`·`ChipRow` 말줄임·동적 필름스트립·태깅 탭 `tag_scroll`/`flow` 보정(`tests/test_wave1_ux_dpi.py` 5종 + 전/후 100/125/150% 시각 확인).
- **Wave 1-1:** 기동 속도 49.6% 단축(585.4ms→295.2ms), SQLite PRAGMA·보조 인덱스 5종(`SCHEMA_VERSION=2`), `ThumbnailPages` 캐시·`disk_browser` 256 MiB 캐시·Timsort·유휴 타이머 정지·`add_paths` 일괄 삽입(3계열 교차 리뷰 2차 "발견 없음").
- **Wave 0:** 3-Tier 구축(`AGENTS.md`·`STATE.md`·`docs/decisions.md`), 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py` 추가, `schema`/`ui_helpers`/`viewer` 분리·`QSettings` 격리 복구.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 (진행 중 — 소스·개발 프로필 검증 누적):**
  1. ~~즉효 성능 개선~~ *(완료)*
  2. ~~고DPI(125%/150%)·치명 UX 버그 수정~~ *(완료)*
  3. ~~핵심 단축키 일관화 & 편집/검색 UX 보강~~ *(완료)*
  4. **다음 — 패키징 안전 슬림화 & 릴리스 스크립트 통합:** ~30–42 MiB 절감(2 GiB 여유 ~50–60 MiB) + 로컬 `validation-0.9.18/` 릴리스 스크립트 8개 `scripts/` 통합.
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
