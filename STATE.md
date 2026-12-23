# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-23 · **작업 브랜치:** `main` (`origin/main` 동기화) · **최신 공개 배포:** **`v0.11.0` 베타** (`f7445cd`)
- **현재 단계:** **`v0.11.0` 베타 공개 릴리스(CPU/NVIDIA ZIP 8종 자산) 게시·비로그인 공개 검증·이전 산출물 정리 완료 · 실사용 바로가기 `0.11.0-NVIDIA` 전환 확인 대기**

## 방금 끝난 일 (2026-12-23 · `v0.11.0` 베타 배포 완료)
- **UI/UX 대개편 및 공용 레이아웃 마감 (`4c79105..f7445cd`, `main` 선형 반영 및 `codex/ui-redesign` 정리):**
  - 3종 테마(`light`/`dark`/`graphite`) 디자인 시스템·SVG 아이콘·SSOT QSS·슬림 헤더(`WD`/`VLM` 필)·6카테고리 통합 설정 허브(`settings_hub.py`).
  - Windows DirectWrite 안티앨리어싱(`PreferNoHinting` + `PreferAntialias`), 기본 `14px` 타이포 스케일(11px 제거), `13/14/15/16px` 전체 비례 글꼴 크기 설정.
  - 태깅/VLM 워크스페이스(`RichPromptPreview`·드래그 리사이즈 그립·16색 `SemanticTagChip`·오프라인 `EN/한·영/한글` 사전 `tag_ko.py`), 라운드 매트 갤러리 카드·`FloatingBatchBar`·빠른 필터 필·3종 테마 구문 하이라이트·4×2 크롭 비율 필·`Ctrl+K` 커맨드 팔레트·`Space` 퀵룩.
  - 모드 B 2회 이종 교차 리뷰(Codex + Claude `cc1`, 2차 치명/높음 0건) + 공용 레이아웃 마감(`on_grid()` `keepGrid` 보호·`Flow` 2패스 수직 중앙 정렬·`bar()` 정렬·노트 탭 `lora_off` `heightForWidth()` 팽창 해소).
- **`v0.11.0` 베타 빌드·검증·게시 (`https://github.com/qoalsrb88/BMK-AI-Studio/releases/tag/v0.11.0`):**
  - 소스 커밋 `f7445cd6d1c631bcbd37bd0f3d703636b780910e`, 단위 254 + Qt 28 스위트 ALL PASS, GitHub Actions Windows CI(`51359008717`) 성공.
  - 공식 Python `3.12.10` / PySide6·Qt `6.11.2` 기반 CPU(3,651파일, 223,044,229 bytes)·NVIDIA(3,682파일, 2,094,502,213 bytes) 빌드 → 압축 해제 전수 SHA256 대조 → 격리·네이티브·실제 WD EVA02 Large v3 모델(`cpu`/`cuda` 각 10,861점수)·`python_ssl`·`schannel` 통과 → 컴파일 EXE 스캔(각 79모듈, 위반 0건).
  - 8종 자산 업로드·GitHub SHA256 검증·게시 → `verify_public.py` 비로그인 공개 검증(이전 Release 자산 불변 포함) 및 `probe_public_updates.py` Schannel 업데이트 조회 통과.
- **로컬 산출물 정리:** `portable/BMK-AI-Studio-0.10.1-CPU`, `release-0.10.1`, `validation-0.10.1`, `package-0.11.0-{cpu,nvidia}`, `build/windows-*` 총 7개 폴더를 `H:\_삭제대기`로 이동.
  - 보존: `.venv`, `build/cpu-env-312`, `portable/BMK-AI-Studio-0.11.0-{CPU,NVIDIA}`, `release-0.11.0`, `validation-0.11.0`, `.backups/`, 그리고 **실사용 바로가기가 가리키는 `portable/BMK-AI-Studio-0.10.1-NVIDIA`**(전환 확인 전 보존).

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
1. **실사용 바로가기 전환 (사용자 확인 후):** `BMK AI Studio.lnk`, `BMK AI Studio (Standalone).lnk` 대상을 `portable\BMK-AI-Studio-0.11.0-NVIDIA\BMK-AI-Studio.exe`로 전환(기존 바로가기 백업 후 교체) 및 전환 완료 후 `portable\BMK-AI-Studio-0.10.1-NVIDIA`를 `_삭제대기`로 이동.
2. **타 물리 PC 실기 호환성 확인:** 별도 PC에서 `v0.11.0` CPU/NVIDIA ZIP 다운로드·실행·드라이버 호환 확인(릴리스 노트에 미실시로 명시됨).

## 열린 결정 / 주의사항
- **고위험 영역:** `tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py`, `ui/settings_hub.py` 변경 시 이종 교차 리뷰 필수.
- 기존 회귀 테스트 계약(초기 테마 `'light'`, `SettingsHubDialog` 위젯 순서, `QProgressBar` `min-height:22px;`, `QTabBar` `font-weight: 600`, `Studio` 파사드, DirectWrite AA·14px 스케일·`keepGrid` 레이아웃) 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
