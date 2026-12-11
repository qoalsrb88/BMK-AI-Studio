# 아카이브 (`docs/archive/`)

완료되었거나 비대해진 과거 문서(`AGENTS.md` > 200줄, `STATE.md` > 100줄, `docs/decisions.md` > 100줄 등)를 `git mv`로 보관하는 폴더입니다.

- 평소 작업 세션에서는 읽지 않고, 과거 결정이나 완료 단계의 상세 이력이 필요할 때만 온디맨드로 조회합니다.
- 저장소 정책(`scripts/check_repository.py`)은 `.md` 등 허용된 텍스트 확장자만 추적하므로 빈 폴더 유지에는 `.gitkeep` 대신 이 안내 파일을 사용합니다.
