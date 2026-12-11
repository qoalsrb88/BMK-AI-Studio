# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0 + **Wave 1 전체(1-1~1-4) 완료**, 공개 배포판 `v0.9.18` + 미배포 개선 누적)
- **현재 단계:** Wave 1 완료 → **다음: Wave 2 (5개 영역 핵심 워크플로 고도화 · 대형 마일스톤, 완료 시 EXE 배포 검토)**

## 방금 끝난 일 (Wave 1-4 완료 · 모드 B 3계열 교차 리뷰 3차 "발견 없음")
- **패키징 안전 슬림화 (~36.1 MiB 절감 추정 → 2 GiB 여유 18.9 MiB → ~55 MiB 확보, CUDA DLL 100% 보존):**
  - `scripts/pyinstaller_hooks/hook-imagecodecs.py`: `--collect-all imagecodecs`를 `--hidden-import imagecodecs` + TIFF 필수 16개 코덱 화이트리스트(`include_py_files=False`)로 전환(`_avif`·`_brunsli`·`_tiff` 등 미사용 53개 제외, ~16.5 MiB 절감).
  - `hook-PySide6.py`·`hook-PySide6.QtCore.py`·`hook-onnxruntime.py`: `opengl32sw.dll`(7.32 MiB), `ko`/`en` 외 Qt 번역 90개(~1.8 MiB), ONNX `transformers`/`quantization`/`tools`(~1.3 MiB) 제외.
  - `build_windows.py`·`package_release.py`: `tkinter`/`hf_xet`/`networkx`/`pydoc_data`/`idlelib`/`lib2to3` 제외(~8.1 MiB), 빌드 후 `torch/bin/protoc.exe`(1.07 MiB) 정밀 정리, `build-info.json`에 `pyside` 버전 기록, `inspect_bundle()`에서 제외 런타임 및 ABI 태그 `.pyd` 차단 가드 추가.
- **릴리스 스크립트 8종 범용화·공개 저장소 통합 (`scripts/release/`):**
  - `validation-0.9.18/` 8개 스크립트(`package_verify`, `probe_release`, `scan_compiled`, `snapshot_and_ci`, `finalize`, `github_release`, `verify_public`, `probe_public_updates`) + `common.py`를 버전·경로 인자화(로컬 ComfyUI 경로 하드코딩 0건, 토큰 메모리 전용, ZIP 심볼릭 링크/경로 탈출 차단).
  - `extraction.json` → `probe_release` → `scan_compiled`(`exe_sha256`·`tuple`/`frozenset`/`bytes`) → `finalize`(공개 자산 파일명 집합·ZIP/manifest/EXE 3자 SHA256·Qt/PySide 빌드 버전·CPU/NVIDIA CUDA 판별) 암호학적 해시 체인 구축 + `docs/RELEASING.md` 갱신.
- **검증:** `tests/test_wave1_packaging.py`·`test_release_package.py` 보강(PyInstaller 미설치 CI 호환 정적+런타임 분리), 전체 단위·Qt 스모크 26종·저장소 정책 0건 통과.

## 직전 완료 요약 (Wave 0 · Wave 1-1 ~ 1-3)
- **Wave 1-3:** 전역 `Ctrl+F`·`Ctrl+1/2/3`·`Ctrl+Z`·뷰어 줌·라이브러리 `0~5`/`F` 단축키, `use_original`/`use_branch` Undo 보존, 검색 무깜빡임, `StitchDialog` 줌 유지, `ResizeDialog` 비율 잠금, 프로필별 내보내기 폴더 기억(`tests/test_wave1_shortcuts_ux.py` 8종 + 150% DPI 시각 확인).
- **Wave 1-2:** 최소 창 `1120×620` 완화, `fit_to_screen()` 대형 다이얼로그 클램핑, `hints.py`·`QProgressBar`·`pixmap()` DPR·`saved_note_banner`·`ChipRow`·동적 필름스트립·태깅 탭 보정(`tests/test_wave1_ux_dpi.py` 5종 + 전/후 시각 확인).
- **Wave 1-1:** 기동 속도 49.6% 단축(585.4ms→295.2ms), SQLite PRAGMA·보조 인덱스 5종(`SCHEMA_VERSION=2`), `ThumbnailPages`·`disk_browser` 256 MiB 캐시·Timsort·유휴 타이머 정지·일괄 삽입(3계열 교차 리뷰 2차 "발견 없음").
- **Wave 0:** 3-Tier 구축, 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py` 추가, `schema`/`ui_helpers`/`viewer` 분리·`QSettings` 격리 복구.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1:** ~~1-1 성능~~ · ~~1-2 고DPI/UX~~ · ~~1-3 단축키/편집UX~~ · ~~1-4 패키징 슬림화/릴리스 스크립트 통합~~ *(전체 완료)*
- **다음 — Wave 2 (대형 마일스톤 묶음 — 완료 시 EXE 배포 검토 시점):** 5개 영역 핵심 워크플로 고도화(동기화 충돌 Diff, 노트 본문 찾기/바꾸기·정렬·드래그·LoRA 편집·폴링 해시 캐시, 라이브러리 정렬/즉시 A-B Diff, 파일 탐색 개선, `MaskCanvas` 팬/커서/레이어 분리, `ToneDialog` 캐싱, Undo/Redo).
- **Wave 3 (후속 대형 마일스톤):** FTS5/파생 검색 컬럼, `inspect_image` 단일 open·EXIF 무디코딩, `semantic.py`·`batch.py`/`tagger.py` 가속, 크롭/내보내기/브레드크럼 완성.

## 열린 결정 / 주의사항
- **EXE 배포 빈도(2026-12-11):** EXE 빌드·릴리스는 **큰 마일스톤 단위(Wave 1+2 대형 묶음 완료 또는 치명적 장애 수정 시)**로 낮게 묶어 배포한다(Wave 1-4 슬림화 실측은 Wave 2 완료 후 첫 릴리스 빌드에서 확인).
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, 디스크 탐색, 패키징/공개 저장소 경계) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
