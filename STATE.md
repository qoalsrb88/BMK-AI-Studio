# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-22 · **브랜치/버전:** `main` · **최신 공개 배포:** `v0.10.0` 베타 (`98d3d00`)
- **현재 단계:** **`v0.10.0` 베타 공개 GitHub Release 게시 및 비로그인 공개 검증 완료** — 구버전 로컬 산출물 정리 완료(실사용 바로가기는 사용자 확인 전까지 `0.9.20-NVIDIA` 유지)

## 방금 끝난 일 (2026-12-22 · `v0.10.0` 공개 릴리스 완료)
- **GitHub Release (`v0.10.0`):** `https://github.com/qoalsrb88/BMK-AI-Studio/releases/tag/v0.10.0` (태그 `v0.10.0` → 커밋 `98d3d00`, 8개 에셋 GitHub SHA256 검증 완료).
  - **CPU ZIP:** `BMK-AI-Studio-0.10.0-Windows-x64-CPU.zip` (222,954,389 bytes, 3,607 files, `cpu` 10,861 scores PASS)
  - **NVIDIA ZIP:** `BMK-AI-Studio-0.10.0-Windows-x64-NVIDIA.zip` (2,094,659,489 bytes, 3,654 files, `cuda` 10,861 scores PASS)
  - **검증:** GitHub Windows CI(`51050576195`) PASS, 단위 테스트 252개 + Qt 27개 스위트 PASS, 바이트코드 스캔(각 70모듈, 0 findings), Schannel TLS·비로그인 다운로드·`0.9.20 → 0.10.0` 공개 업데이트 감지 PASS.
- **포함된 핵심 기능:**
  - **TagOrganizer 시맨틱 태깅 & 태깅 탭 UX 개편:** 4종 프리셋(`캐릭터 디자인`+소품·무기 / `씬 전체` / `포즈 · 구도` / `전체 원본`), 16섹션 의미 정렬·컬러 칩·우클릭 영구 제외·프리셋 제외 태그 펼침(무절단), `NAI`/`로컬 \( \)`/`Anima` 3종 문법, 태그 팩(`bmk_studio/tagpack/tagpack.json.gz`, 352,112 tags) 번들, `WD ConvNeXt v3` 다운로드 추가.
  - **6종 VLM 심층 보강 (`V5 보강`):** `Gemini`·`OpenAI`·`OpenRouter`·`Ollama`·`LM Studio`·`Custom`, API 키 DPAPI 격리(`vlm-secrets.private.json`), 가중치 슬라이더(0.1~2.0), 클라우드 거절 시 로컬 폴백, 원본/크롭 선택·일괄 보강·SQLite 캐시·노트/검색/의미 검색/재연결 연동.
  - **0.9.20 후속 안정화:** 원본 누락 정리·재연결, `열림` 배지로 선택 잔상 수정, 160px 온디맨드 썸네일, 캐시 정리·백업 기반 초기화(`maintenance.py`).
- **로컬 정리:** `release-0.9.20`, `validation-0.9.20`, `portable/BMK-AI-Studio-0.9.20-CPU`, `package-0.10.0-{cpu,nvidia}`, `build/windows-*`를 `H:\_삭제대기`로 이동.

## 직전 완료 요약 (Wave 0~3 · `v0.9.19`~`v0.9.20`)
- 3-Tier 구축, 기동 49.6% 단축, SQLite v4 FTS5·파생 컬럼, ONNX single-flight·벡터화 의미 검색, `notes_ui.py`/`image_edit_ui.py` 분리, 크롭 변 핸들·ICC/HDR 미리보기·WebP/JPEG 빠른 내보내기·가중치 단축키.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **즉시 확인:** 실사용 바로가기(`BMK AI Studio.lnk`, `BMK AI Studio (Standalone).lnk`)를 `portable\BMK-AI-Studio-0.10.0-NVIDIA\BMK-AI-Studio.exe`로 전환할지 사용자 결정 → 전환 완료 후 `portable\BMK-AI-Studio-0.9.20-NVIDIA` 정리.
- **후속 선택:** 별도 물리 PC(타 드라이버/GPU) 실기 실행 확인, 별도 `booru-tag-extractor` 프로젝트 후속 개선 검토.

## 열린 결정 / 주의사항
- **바로가기 보존:** `BMK AI Studio.lnk`와 `BMK AI Studio (Standalone).lnk`가 아직 `portable\BMK-AI-Studio-0.9.20-NVIDIA\BMK-AI-Studio.exe`를 가리키므로 해당 폴더를 보존 중.
- **고위험 영역:** `tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py` 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
