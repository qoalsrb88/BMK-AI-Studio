# 결정 기록 (Decisions — ≤ 100줄)

한 줄에 결정 하나. 날짜 · 결정 · 이유(근거).
100줄을 넘거나 대형 마일스톤이 완료되면 이전 기록을 `docs/archive/decisions-<단계>.md`로 `git mv`하고 현재 유효한 핵심 결정만 남긴다.

- 2026-10-07 · 무료 공개 ZIP(CPU/NVIDIA) + 비로그인 수동 업데이트 전환, 유료 서명·로그인·자동설치 범위 제외 · 개인·지인 무료 공유 목적과 유지보수 단순화
- 2026-10-26 · `main` 중심 선형 히스토리(순차 유지보수) + 대형/병렬 작업만 `codex/` 임시 브랜치·별도 worktree 사용 · 1인 유지보수 마찰 최소화 및 병렬 격리
- 2026-11-11 · 배포·공개 검증 완료 후 이전 버전 로컬 산출물은 영구 삭제 대신 드라이브 `_삭제대기`로 이동(실사용 바로가기 대상 제외) · 디스크 관리와 사고 복구 균형
- 2026-11-28 · 태깅/의미검색(`tagger.py`, `semantic.py`), 노트 가져오기·동기화(`core.py`, `note_sync.py`), 디스크 탐색 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 의무화 · 미승인 필터/상한 혼입 및 회귀 방지
- 2026-12-11 · 3-Tier 컨텍스트 체계(`AGENTS.md` + `STATE.md` + `docs/decisions.md` + `docs/archive/`) 정식 도입 및 `.gitignore`/`check_repository.py` 화이트리스트 동기화 · 장기 기능·UX 반복 개발 시 Context Rot 방지
- 2026-12-11 · 오프스크린 UI 캡처(`scripts/capture_ui.py`, 고DPI 125%/150% 포함) + 개발 프로필 합성 샘플 생성기(`scripts/seed_dev_profile.py`)를 `scripts/`에서 추적 관리 · A/B PC 공용 시각 회귀 검증 체계화
- 2026-12-11 · 비공개 로그인·서명·자동설치 레거시 14개 + 구형 `tests/release_gate.py` + 미사용 vendor 2개(`bmk_nai_to_anima.py`, `bmk_tag_subtractor.py`) 완전 제거 · 배포 EXE(`PYZ.pyz`) 레거시 누출 차단 및 드리프트 제거(과거 코드는 Git 이력/`archive/checkpoint-20260914-141509` 보존)
- 2026-12-11 · 구조 리팩토링은 점진적 안전 분할 원칙 채택(순환 import·`Viewer`·`QSettings` 격리·DB `user_version` 선행 정리, 대형 영역·`;` 압축 해제는 기능별 수정 시 `Studio` 파사드 유지하며 점진 분리) · 30개 기존 회귀 테스트 100% 보존
- 2026-12-11 · EXE 빌드·릴리스는 큰 마일스톤 단위(Wave 1+2 등 대형 묶음 완료 또는 치명적 장애 수정 시)로 낮은 빈도로 묶어 진행 · 배포 오버헤드 최소화 및 2 GiB 자산 한도(여유 18.9 MiB)는 Wave 1-4 단기 슬림화(~30–42 MiB)로 선제 해소
- 2026-12-11 · Wave 3 핵심 기준 확정: SQLite v4(`image_index_meta`+trigram FTS5·비동기 `BEGIN IMMEDIATE` 백필), 의미 검색 ONNX single-flight 캐싱·청크 행렬곱, 비파괴 내보내기(PNG/WebP `exact=True`/JPEG·RGB ICC 선별·이미지 귀속 본문 분리), 주소창 자동완성 비동기·무절단(원격 드라이브·UNC 제외) · 대형 라이브러리 성능·원본 불변·미승인 제한 금지 동시 충족
- 2026-12-22 · 썸네일·데이터 유지보수 정책 확정: `folder-thumbnails`는 SHA256(64 hex) `.png`만 정리, 160px 기본 썸네일은 비운 뒤 백그라운드 온디맨드 재생성(`SmallThumbnails`), 사용자 데이터 초기화는 BMK 관리 항목 화이트리스트만 `os.rename`으로 `.reset-backup-<시각>` 백업 이동(`exports`/`models`/`wildcards` 기본 유지·부분 실패 역순 롤백·종료 중 DB 재생성 차단) · 원본 불변·데이터 유실 방지와 캐시 제어 양립
- 2026-12-22 · 시맨틱 태깅(TagOrganizer) + 6종 VLM 심층 보강 아키텍처 확정: API 키는 Windows DPAPI 전용 `vlm-secrets.private.json`에 격리(실패 시 평문 폴백 금지·SQLite 실패 시 롤백·`package_release.py` 차단), VLM 결과는 `vlm_cache`/`vlm_runs`/`vlm_search`로 원본·WD 태그와 3계층 분리, 태그 팩은 `data/` 금지 경로와 분리된 `bmk_studio/tagpack/` 번들(`BMK_REQUIRE_TAGPACK=1` 릴리스 강제·Git 미추적) · 보안·배포 경계·원본 불변·CI 호환 동시 충족
- 2026-12-23 · UI/UX 대개편(Phase 0~5) 기준 확정: PySide6 네이티브 디자인 시스템(`bmk_studio/ui/`, `light`/`dark`/`graphite` 3종 테마 · 기본값 `light` 유지), 6카테고리 통합 설정 허브(`merge_providers` 기반 DPAPI 미복호화 키 보존 · 타 계정 호스트 변경 교차 전송 차단), 오프라인 한글 태그 사전(`tag_ko.py`, 표시 전용 · 영문 복사 불변), `FloatingBatchBar`·빠른 필터 필·크롭 비율 필·`Ctrl+K` 팔레트·`Space` 퀵룩을 `Studio` 파사드 호환 유지하며 도입 · 기존 28개 Qt 스모크·254개 단위 테스트 무변경 통과 및 고DPI 시각 품질 확보
- 2026-12-24 · `booru-tag-extractor` 영감 Prompt Remix 3단계 도입 기준 확정: 순수 Python 코어(`bmk_studio/remix_core/`, JS/WebView 미번들·레시피 JSON `schemaVersion: 1` 상호 호환) + `vlm.py` `call_vlm_multimodal` 공용 계층 + 4번째 메인 탭 `프롬프트 리믹스`(`Ctrl+4`, 기존 `0/1/2` 인덱스 불변) + SQLite v5 저장 · 2 GiB 배포 자산 한도·원본 불변·DPAPI 시크릿 격리·기존 회귀 계약 동시 충족
