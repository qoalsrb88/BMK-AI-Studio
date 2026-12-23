# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-23 · **작업 브랜치:** `codex/ui-redesign` (기준 `main`: `7eaacce` / **최신 공개 배포:** `v0.10.1` 베타)
- **현재 단계:** **BMK AI Studio UI/UX 대개편 Phase 0~5 + 모드 B 2회 이종 교차 리뷰 + DirectWrite AA/14px 타이포 + 공용 레이아웃·여백·정렬 정밀 마감 완료 · 전수 검증(단위 + Qt 28) 및 PNG 시각 검수 통과 · 실기 확인 후 `main` 반영/푸시/`v0.11.0` EXE 배포 대기**

## 방금 끝난 일 (2026-12-23 · `codex/ui-redesign` Phase 0~5 + 마감 완료)
- **Phase 0~2 (`4c79105`):** `bmk_studio/ui/` 3종 테마(`light`/`dark`/`graphite`)·SVG 아이콘·SSOT QSS·프리미티브 8종, 슬림 헤더 + `WD`/`VLM` 상태 필, 6카테고리 통합 설정 허브(`settings_hub.py`), 태깅/VLM 워크스페이스 대개편(`RichPromptPreview`·`ResizeGrip`·16색 `SemanticTagChip`·오프라인 한글 사전 `bmk_studio/tag_ko.py`).
- **Phase 3~5 (`37a81d8`):**
  - 갤러리·탐색: 라운드 클리핑(`8px`) + 매트 프레임 + 반투명 배지(`★`·`A`·`#0f766e` `• 열림`), 2장+ 다중 선택 2줄 자동 줄바꿈 `FloatingBatchBar`, 좌측 1클릭 빠른 필터 필(`★ 즐겨찾기`·`태깅됨`·`세로`·`가로`), 컬렉션 드롭 시각 강조, 클릭형 브레드크럼 필·탐색기 카드화.
  - 프롬프트·편집·노트: 3종 테마 WCAG AA+ 구문 하이라이트(`NAI`/`A1111`/`LoRA`/괄호/주석), 원본·작업·메타정보·5도구 편집 탭 카드화(4×2 크롭 비율 필 그리드 + 2×2 좌표 카드), 노트 트리·ComfyUI 동기화 `StatusPill` 상태 카드 통일.
  - 파워유저 UX: `Ctrl+K` 커맨드 팔레트(`command_palette.py`), `Space` 퀵룩(텍스트 입력·크롭 패닝 비간섭), `tests/smoke_ui_redesign.py` 회귀 스모크 추가.
- **모드 B 이종 교차 리뷰 & 강화 (`22e4a7c` · `bbad534`):** 1차 병렬 리뷰(Codex + Claude `cc1`) 확정 10건 반영 → 2차 Codex 증분 리뷰 **치명·높음 0건** + 중간 방어 3건 반영.
- **타이포그래피 · DirectWrite AA 마감 (`a1341cf`):** `PreferNoHinting` + `PreferAntialias` 적용, 기본 본문 `14px` · 보조 `13px` · 배지 `12px`(11px 제거), 설정 `화면 · 테마`에 `글꼴 크기 (13/14/15/16px)` 전체 비례 스케일링, `★ 즐겨찾기` `pillToggle="amber"`·설정 레일 폭(`210px`)·`Flow` 칩 행 보강.
- **공용 레이아웃 · 여백 · 정렬 정밀 마감:**
  - `appearance.py` `on_grid()`에 `layout.parent()` 체인 기반 `keepGrid` 보호 추가(`CardFrame`·`CollapsibleCard`·`SegmentedBar`·`SliderField`·`BreadcrumbBar`·`ToastOverlay` 8px 강제 팽창 차단) + `QFrame[segGroup="true"]` 중복 CSS 패딩 제거(`padding: 0px;`, 레이아웃 `(3,3,3,3)`·`spacing=2` 단일화).
  - `chips.py` `Flow.arrange()` 2패스 수직 중앙 정렬(`AlignVCenter`) + 우측 끝 정렬(`_flow_align_right`) 및 `workspace.py` `bar()` 수직 중앙 정렬 보장.
  - `tagging_ui.py` 카드 밀도·여백·정렬 정돈(`선택 복원` 우측 정렬, `단부루 추출 태그` 우측 힌트 간결화) 및 `app.py`·`notes_ui.py` `lora_off` `heightForWidth()` 연쇄 팽창 해소(`1500×960` LoRA 포함 노트에서 임의 최대 높이 제한 없이 `메모`·`노트 저장` 바 한 화면 안정 노출).
- **검증:** `check_repository.py` 0건, `validate.py` 단위 + Qt 28 스위트 ALL PASS(`smoke_ui_redesign.py` 레이아웃 회귀 검증 추가), `git diff --check` 0건, `.local/ui-captures/ui-layout-polish/` 핵심 PNG 시각 검수 완료.

## 직전 공개 배포 요약 (`v0.10.1` · `e4c6c61`)
- 공식 Python `3.12.10` 재빌드(`.venv`, `build/cpu-env-312`) 및 Windows 패키지 Python SSL 검증 게이트 적용 후 CPU/NVIDIA ZIP 공개 릴리스 완료, 실사용 바로가기 `portable\BMK-AI-Studio-0.10.1-NVIDIA\BMK-AI-Studio.exe` 전환 완료.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
1. **개발 실행 확인:** `.\.venv\Scripts\python.exe scripts/launch_dev.pyw`로 실기 체감 점검.
2. **`main` 선형 반영 및 원격 푸시:** 사용자 승인 시 `codex/ui-redesign` → `main` fast-forward 병합, 임시 브랜치 정리, `origin/main` 푸시.
3. **`v0.11.0` 베타 EXE 묶음 배포:** `docs/RELEASING.md` 절차에 따라 버전 갱신·CPU/NVIDIA 빌드·검증·GitHub Release 게시.

## 열린 결정 / 주의사항
- **고위험 영역:** `tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py`, `ui/settings_hub.py` 변경 시 이종 교차 리뷰 필수.
- 기존 회귀 테스트 계약(초기 테마 `'light'`, `SettingsHubDialog` 위젯 순서, `QProgressBar` `min-height:22px;`, `QTabBar` `font-weight: 600`, `Studio` 파사드) 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
