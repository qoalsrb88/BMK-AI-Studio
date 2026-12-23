# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-23 · **브랜치/버전:** `main` · **최신 공개 배포:** `v0.10.1` 베타 (`e4c6c61`)
- **현재 단계:** **`v0.10.1` 베타 핫픽스(Windows 패키지 Python SSL 수정 · 공식 Python 3.12.10 재빌드) 공개 GitHub Release 게시·비로그인 공개 검증·실사용 바로가기 전환 및 0.10.0 로컬 산출물 정리 완료**

## 방금 끝난 일 (2026-12-23 · `v0.10.1` 핫픽스 공개 릴리스 완료)
- **원인 해결:** `v0.10.0` EXE가 Codex 사설 캐시 Python(`3.12.14`)으로 빌드되어 패치된 `ssl.py`가 번들 미포함 파일(`codex-rejected-cas.pem`)을 요구하며 패키징 EXE에서 클라우드 VLM 연결·모델 다운로드가 `[Errno 2] No such file or directory`로 실패하던 문제를 해결.
- **재발 방지 게이트:** `build_windows.py` 비표준 Python·상대 `.pem` 패치 사전 차단, `diagnostics.py`(`--self-test`)·`probe_bundle.py`·`probe_release.py`·`scan_compiled.py`·`finalize.py` 전 단계 Python SSL 검증 추가, `update_network.py` `import ssl` 선행 로드, `docs/BINARY_README.md`·`docs/DEPENDENCY_SOURCES.md` `0.10.1` 갱신.
- **개발·빌드 환경 교체:** Codex 기반 구 `.venv`·`build/cpu-env`를 `_삭제대기`로 이동하고, 공식 표준 Python `3.12.10` 기반으로 새 `.venv`(CUDA 13.0, `torch 2.14.0+cu130`, `PySide6 6.11.2`)와 `build/cpu-env-312`(`torch 2.14.0+cpu`, `PySide6 6.11.2`) 구축.
- **GitHub Release (`v0.10.1`):** `https://github.com/qoalsrb88/BMK-AI-Studio/releases/tag/v0.10.1` (태그 `v0.10.1` → 커밋 `e4c6c61`, 8개 에셋 GitHub SHA256 검증 완료).
  - **CPU ZIP:** `BMK-AI-Studio-0.10.1-Windows-x64-CPU.zip` (222,922,299 bytes, 3,651 files, `cpu` 10,861 scores, `python_ssl.ok: true` / `OpenSSL 3.0.16` PASS)
  - **NVIDIA ZIP:** `BMK-AI-Studio-0.10.1-Windows-x64-NVIDIA.zip` (2,094,378,684 bytes, 3,682 files, `cuda` 10,861 scores, `python_ssl.ok: true` / `OpenSSL 3.0.16` PASS)
  - **검증:** 모드 B 3계열 교차 리뷰(Codex + Claude 1차 5건 반영 → Codex 2차 증분 리뷰 발견 없음), GitHub Windows CI(`51296107621`) PASS, 단위 테스트 254개 + Qt 27개 스위트 PASS, 바이트코드 스캔(각 70모듈, `python_ssl_clean: true`, 0 findings), Schannel TLS·비로그인 다운로드·`0.10.0 → 0.10.1` 공개 업데이트 감지 PASS.
- **로컬 정리 & 바로가기 전환:** `BMK AI Studio.lnk`·`BMK AI Studio (Standalone).lnk`를 `portable\BMK-AI-Studio-0.10.1-NVIDIA\BMK-AI-Studio.exe`로 전환하고, 기존 바로가기·`release-0.10.0`·`validation-0.10.0`·`portable/BMK-AI-Studio-0.10.0-{CPU,NVIDIA}`·`package-0.10.1-{cpu,nvidia}`·`build/windows-*`를 `_삭제대기`로 이동.

## 직전 완료 요약 (`v0.10.0` · Wave 0~3)
- `v0.10.0`: TagOrganizer 시맨틱 태깅(4종 프리셋·16섹션·3종 문법·352k 태그 팩·WD ConvNeXt v3), 6종 VLM 심층 보강(`V5 보강`, DPAPI 키 격리·가중치·로컬 폴백·일괄 보강·캐시), 원본 누락 정리·재연결, `열림` 배지, 캐시/초기화.
- Wave 0~3: 3-Tier 구축, 기동 49.6% 단축, SQLite v4 FTS5, ONNX single-flight·벡터화 의미 검색, 크롭·ICC/HDR·빠른 내보내기.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **후속 선택:** `v0.10.1` EXE에서 OpenAI/Gemini VLM 연결 테스트 실기 확인, 별도 물리 PC(타 드라이버/GPU) 실기 실행 확인, 별도 `booru-tag-extractor` 프로젝트 후속 개선 검토.

## 열린 결정 / 주의사항
- **고위험 영역:** `tagger.py`, `vlm.py`, `vlm_secrets.py`, `tag_format.py`, `semantic.py`, `core.py`, `note_sync.py`, `maintenance.py`, `data_location.py`, `relink.py` 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로 `Studio` 파사드 유지.
- `build/cpu-env-312`는 공식 Python 3.12.10 기반 CPU 빌드 환경으로 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
