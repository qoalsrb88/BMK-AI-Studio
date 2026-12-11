# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-11 · **브랜치/기준:** `main` (Wave 0·1·2 + **Wave 3 전체 완료** `f929cad`, 공개 배포 기준 **0.9.19 베타** `v0.9.19`, 원격 미푸시)
- **현재 단계:** **Wave 3 전체 완료 (3-1·3-2·3-3 모두 `main` 병합·교차 리뷰·검증 완료)** — 다음 단계: 사용자 승인 후 `origin/main` 푸시 및 **v0.9.20(Wave 3 통합) EXE 릴리스** 또는 차기 작업 선정

## 방금 끝난 일 (Wave 3 전체 완료 · 3개 트랙 모두 이종 교차 리뷰·회귀 검증 통과)
- **Wave 3-1 검색·색인 심화 가속 (`788f95d`, 3차 리뷰 종결):**
  - `schema.py` v4(`image_index_meta` 파생 검색 컬럼 + `idx_image_index_path_stamp` 커버링 인덱스 + `image_fts` trigram FTS5 + 무효화/dirty 트리거), `core.py` 중단·재개 가능 `BEGIN IMMEDIATE` 배치 백필·FTS 전환 방어·64비트 범위 밖 `mtime_ns` 처리.
  - `library_disk.py`·`discovery.py`·`library_view.py`: FTS5 사전 필터링 + 파생 컬럼 직접 조회(JSON 파싱 0회) + MVCC 읽기 스냅샷; `relink.py`·`data_location.py` 정합성 동기화.
  - `core.py` `inspect_image()` 단일 `Image.open()`·EXIF Orientation 무디코딩 크기 계산·`vendor/bmk_prompt_from_image.py` PNG/APNG 무디코딩 trailing 스캔·RGBA stealth 시그니처 선검사(`tests/test_wave3_search_index.py` 13건).
- **Wave 3-2 AI 태깅·의미 검색 고도화 (`08a8da3`, 2차 리뷰 종결 + GPU 실모델 스모크):**
  - `semantic.py` ONNX 세션 캐싱(single-flight)·벌크 SQL·NumPy 청크 행렬곱 벡터화·거리순 유사 그룹; `discovery_ui.py`/`discovery.py`/`library_view.py`/`workspace.py` 유사·의미 검색 썸네일 지연 로드 및 유사도 점수순 갤러리 연동.
  - `batch.py`·`tagger.py`·`core.py`·`relink.py`·`app.py`: `saved_tags` 선조회·compact JSON·대기열 단일 워커 스트리밍(`batch_pull`)·모델/정밀도 전환 시 VRAM 선해제·SHA256 일치 `tag_runs` 재연결(`tests/test_wave3_ai_tagging.py` 7건, 로컬 `wd-eva02-large-tagger-v3` GPU/FP32·FP16·BF16 스모크 PASS).
- **Wave 3-3 편집·탐색·프롬프트 편의 완성 (`f929cad`, 2차 리뷰 종결 + 150% DPI 시각 확인):**
  - `crop_ui.py`·`image_edit_ui.py`·`app.py`: 크롭 4방향 변 핸들(가장자리 확장 포함)·비율 가로/세로 스왑·중앙정렬, ICC/HDR 색상 정규화 비동기 실시간 미리보기, 150% DPI 크롭·색상·전역 설정 레이아웃 보정(라이트/다크 6장 재캡처 확인).
  - `core.py`·`image_edit_ui.py`·`workspace.py`: PNG/WebP(손실·무손실 `exact=True`)/JPEG(알파 흰배경·RGB ICC 검증) 내보내기, 빠른 내보내기(`Ctrl+Shift+E`, 이미지 작업 탭 격리 및 `_image_work_body()` 분리), `.bmk.json` 사이드카·원본 불변 유지.
  - `disk_browser.py`·`wildcard_dialog.py`·`prompt_highlight.py`: 클릭형 브레드크럼 바·비동기 주소창 폴더 자동완성(UNC/원격 드라이브 제외·임의 절단 없음), 와일드카드 `__이름__` 자동 삽입·랜덤 시드, 프롬프트 가중치 단축키(`Ctrl+↑`/`↓`, A1111/NAI 그룹·주석 보존·클램프 없음)·글자/태그 수 카운터(`tests/test_wave3_ux_polish.py` 5건).

## 직전 완료 요약 (Wave 0 · Wave 1 · Wave 2)
- **Wave 2 (`v0.9.19`):** `notes_ui.py`/`image_edit_ui.py` 분리, 노트 다중검색·동기화 Diff·찾기/바꾸기(2-1), 라이브러리 9종 정렬·A/B 비교·파일 탐색 7종(2-2), `MaskCanvas` 3-레이어·`ToneDialog` 캐싱·회전/반전·Redo(2-3).
- **Wave 1 (1-1~1-4):** 기동 49.6% 단축·SQLite PRAGMA/인덱스·캐시 상한(1-1), 최소 창 `1120×620`·`fit_to_screen`·고DPI/다크 보정(1-2), 전역 단축키·Undo 보존·Stitch/Resize UX(1-3), PyInstaller 안전 슬림화·릴리스 스크립트 8종 `scripts/release/` 통합(1-4).
- **Wave 0:** 3-Tier 구축, 레거시 21개 정리, `capture_ui.py`·`seed_dev_profile.py`, `schema`/`ui_helpers`/`viewer` 분리.

## 마스터 로드맵 & 바로 할 다음 작업 (우선순위 순)
- **Wave 1 · Wave 2:** ~~전체 완료~~ (`v0.9.19` 공개 배포)
- **Wave 3 (3-1 · 3-2 · 3-3):** ~~전체 완료~~ (`main` `f929cad` 반영 완료, 원격 미푸시)
- **다음 검토:** 사용자 승인 시 `origin/main` 푸시 → `docs/USAGE.md`/`README.md` 업데이트 포함 **v0.9.20 EXE 공개 릴리스** 진행 여부 확인.

## 열린 결정 / 주의사항
- **EXE 배포 시점(2026-12-11):** Wave 3(3-1·3-2·3-3) 전 트랙이 완료되어 사용자 체감 개선 폭이 크므로, `origin/main` 푸시 후 **v0.9.20 통합 EXE 릴리스** 검토 적기.
- 고위험 영역(`tagger.py`, `semantic.py`, `core.py`, `note_sync.py`, 디스크 탐색, 패키징/공개 저장소 경계) 변경 시 이종 교차 리뷰 + 블라인드 충실도 검증 필수.
- 기존 회귀 테스트들이 `Studio` 인스턴스 속성/메서드에 직접 접근하므로, 모듈 분리 시 `Studio` 파사드 유지.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙·검증 명령·문서 포인터
- `docs/HANDOFF.md` — 개발/실사용 실행 분리·브랜치/배포 제안 기준·코드 맵
- `docs/RELEASING.md` — 공개 ZIP 빌드·`scripts/release/` 검증·산출물 정리 절차
- `docs/decisions.md` — 확정된 제품·아키텍처 결정 기록
