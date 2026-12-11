# BMK AI Studio — 에이전트 기준 문서 (Hot Memory 정본, ≤ 200줄)

> Antigravity · Claude Code · Codex · Gemini CLI 등 모든 에이전트가 따르는 유일한 루트 지침입니다(`CLAUDE.md`·`GEMINI.md`는 `@AGENTS.md` 포인터). 세부 문서는 아래 포인터를 따라 필요할 때만 읽습니다.

## 1. 세션 진입 & 문서 포인터 (Progressive Disclosure)

새 유지보수·개선 세션 시작 시 **`STATE.md`를 가장 먼저** 읽어 현재 단계와 다음 작업을 복원하고, 실제 Git 상태(`git status`, `git branch -vv`, `git worktree list`)와 사용자의 최신 요청을 확인합니다.

| 언제 읽는가 | 파일 | 내용 |
|---|---|---|
| **매 세션 시작 (필수)** | `STATE.md` | 현재 커밋·단계, 방금 끝난 일, 로드맵·다음 작업, 열린 주의사항 |
| 개발·실행 분리·배포 기준·코드 맵 | `docs/HANDOFF.md` | 개발/실사용 프로필 분리, 브랜치·커밋/푸시/EXE 제안 기준, 모듈 지도 |
| 설계·UX 결정 근거 확인 시 | `docs/decisions.md` | 한 줄 결정 기록(규칙·설계 변경 시 함께 갱신) |
| 제품 기능·사용 범위 확인 시 | `README.md`, `docs/USAGE.md` | 현재 구현된 기능과 제한(보류 기능을 구현된 것처럼 서술 금지) |
| 환경·빌드·배포 절차 확인 시 | `docs/DEVELOPMENT.md`, `docs/RELEASING.md` | 가상환경, 저장소 경계, 공개 ZIP 빌드·검증·산출물 정리 절차 |
| 과거 완료 문서 조회 시 | `docs/archive/` | 비대해져 아카이빙된 과거 문서(평소 읽지 않음) |

## 2. 제품 불변 규칙

- **독립 Windows 앱:** ComfyUI 서버, `folder_paths`, 노드 로더를 애플리케이션 코드에서 절대 import하지 않습니다.
- **벤더 스냅샷 격리:** `bmk_studio/vendor/` 스냅샷은 격리 유지하며, 선택적 의존성 import는 계속 선택적으로 둡니다.
- **데이터·출처 분리 및 원본 불변:**
  - 원본 메타데이터·추정 태그·작업 프롬프트를 분리 유지하며, 기록되지 않은 원본 프롬프트를 추측해 만들어내지 않습니다.
  - 편집·내보내기에서 사용자 원본 이미지를 절대 덮어쓰지 않으며, 노트의 알 수 없는 추가 필드를 그대로 보존합니다.
- **사용자 데이터 경계:** 사용자 데이터는 `%LOCALAPPDATA%/BMK-AI-Studio`(또는 `BMK_STUDIO_DATA` / `--user-directory`)에 두며, 데이터·모델·노트·캐시·`local-settings.json`을 Git 추적 소스나 GitHub에 올리지 않습니다. 개발 테스트는 반드시 `scripts/launch_dev.pyw`를 사용합니다.
- **UI 반응성:** 모델 추론·이미지 처리·대량 I/O는 UI 스레드를 막지 않으며, 이미지 선택 변경 이후 오래된 비동기 결과가 적용되지 않도록 가드합니다.
- **요구사항 충실도 & 미승인 제한 금지:** 문서화된 안전장치(`NOTE_IMPORT_CONFIRM=200`, 1 MB 비-BMK JSON 건너뛰기, `.trash` 이동, 원본 이미지 불변, 알 수 없는 필드 보존) 외의 미문서화 필터·임의 파일 개수/크기 상한·과잉 로컬 앱 접근 제한을 버그 수정으로 포장해 넣지 않습니다. 추가 제약이 필요하면 `[미승인 제안]`으로 분리 제시하고, 핵심 데이터·태그 보존은 `scripts/validate.py` 회귀 테스트로 고정합니다.

## 3. 검증·시각 확인·교차 리뷰 기준

```powershell
.\.venv\Scripts\python.exe scripts/check_repository.py
.\.venv\Scripts\python.exe scripts/validate.py
git diff --check
```

- **기본 검증:** 전달 전 위 3개 명령(저장소 정책 + 단위 테스트 + Qt 스모크)을 통과해야 합니다. 태깅 변경 시 선택적 로컬 모델 GPU 스모크(`tests/smoke_gpu.py`)도 실행합니다.
- **UI 시각 확인:** UI·레이아웃·위젯·렌더링 변경은 테스트 통과만으로 완료하지 않고 오프스크린 PNG 캡처(`scripts/capture_ui.py` 등)를 직접 열어 잘림·정렬·고DPI·대비를 확인합니다.
- **고위험 영역 이종 교차 리뷰:** 로컬 태깅·의미 검색(`tagger.py`, `semantic.py`), 노트 가져오기·양방향 동기화(`core.py`, `note_sync.py`), 디스크 탐색 변경은 단일 모델 셀프리뷰가 아닌 **이종 교차 리뷰 및 블라인드·중립 요구사항 충실도 점검**을 거칩니다.

## 4. Git·브랜치·릴리스 및 문서 운영

- **브랜치·worktree:** 작은 순차 유지보수는 `main`에서 직접 진행합니다. 대형 변경·실험·동시 작업에만 임시 `codex/<작업>` 브랜치를 쓰며, 동시 세션은 별도 worktree를 사용합니다. 완료된 임시 브랜치는 커밋이 `main`과 `origin/main`에 포함되고 활성 PR·worktree가 없음을 확인한 뒤 정리합니다. 미병합 checkpoint는 원격 보관 태그 검증 후 브랜치를 정리합니다.
- **변경 규율:** 기능 추가·버그 수정 커밋에 무관한 리팩토링을 섞지 않습니다(리팩토링은 별도 커밋·기존 테스트 무변경 통과 전제). 모든 설명·보고·주석·커밋 메시지는 한국어를 기본으로 합니다.
- **커밋·푸시·EXE 제안:** 각 유지보수 작업을 마치면 `docs/HANDOFF.md` 기준에 따라 **커밋 / 푸시 / EXE 배포** 시점을 각각 짧은 이유와 함께 제안합니다(제안 자체가 실행 승인은 아니며, 이미 사용자가 명시 승인한 단계는 다시 묻지 않고 실행).
- **배포 뒤 로컬 산출물 정리:** 새 Release 게시 및 비로그인 공개 확인이 끝나면 `docs/RELEASING.md` 절차에 따라 이전 버전 로컬 산출물(이전 `portable/`, `release-*`, `validation-*`, `package-*`, `build/windows-*`)을 영구 삭제 대신 드라이브의 `_삭제대기` 폴더로 옮깁니다(`_삭제대기`를 비우지 않으며, 실사용 바로가기가 가리키는 폴더는 전환 전까지 보존).
- **문서 비대화 방지:** 마일스톤 전환 시 `STATE.md`(≤ 100줄)를 덮어쓰기 갱신합니다. `AGENTS.md` > 200줄, `STATE.md` > 100줄, `docs/decisions.md` > 100줄 시 완료·구버전 내용은 `docs/archive/`로 `git mv`해 압축합니다.
