# BMK AI Studio

Windows용 독립 이미지·프롬프트 작업실. 현재 버전 **0.11.0**, Windows 베타입니다. 소스와 실행 파일을 무료로 공개하는 개인용 유틸리티입니다. ComfyUI 서버 없이 실행하며 사용자 원본 이미지를 덮어쓰지 않습니다.

## 기능

- **UI · 워크플로 (0.11.0):** 3종 테마(라이트·다크 Midnight Slate·그래파이트)와 6카테고리 통합 설정 허브(글꼴 크기 13~16px 비례 스케일링 · Windows DirectWrite 안티앨리어싱), 슬림 헤더 `WD`/`VLM` 상태 필, 다중 선택 플로팅 일괄 액션 바, 좌측 1클릭 빠른 필터 필, 오프라인 영·한 태그 대조 토글, `Ctrl+K` 커맨드 팔레트, `Space` 퀵룩.
- **파일 탐색:** 클릭형 브레드크럼 바·비동기 주소창 폴더 자동완성·폴더 트리·썸네일, 원본 미리보기와 메타데이터 확인.
- **이미지 라이브러리:** SQLite FTS5·파생 컬럼 고속 검색(원본·작업·태그·VLM 보강)·필터·컬렉션·로컬 WD 태깅(`EVA02 Large`/`ViT`/`SwinV2`/`ConvNeXt v3`)·TagOrganizer 시맨틱 추출 프리셋 4종(`캐릭터 디자인`+소품·무기/`씬 전체`/`포즈 · 구도`/`전체 원본`)·16섹션 의미 정렬 컬러 칩·`NAI`/`로컬 \( \)`/`Anima` 3종 문법·실시간 복사 미리보기, **클라우드·로컬 6종 VLM 심층 보강**(Gemini·OpenAI·OpenRouter·Ollama·LM Studio·Custom, DPAPI 키 격리·SQLite 영구 캐시·크롭본 분석·일괄 보강·로컬 폴백), 의미/유사 이미지 썸네일 및 유사도순 갤러리 연동, 프롬프트 가중치 단축키(`Ctrl+↑`/`↓`)·글자/태그 카운터·와일드카드 삽입/랜덤 시드, 크롭(4방향 변 핸들·비율 스왑·중앙정렬)·ICC/HDR 실시간 미리보기·PNG/WebP/JPEG 및 빠른 내보내기(`Ctrl+Shift+E`).
- **노트:** 독립 프롬프트 작성·폴더·다중 문서·이력, 문서 탭 우클릭으로 탭 닫기·닫은 탭 다시 열기·끌어서 순서 변경, 노트 목록 우클릭 메뉴(이름 바꾸기·복제·보관 등)와 폴더 접힘 유지, 클릭·↑↓로 훑어보는 미리보기 탭과 열린 탭 개수 상한, 이미지에서 저장 위치를 골라 명시적으로 가져오기, BMK 노트 JSON 파일·폴더 가져오기(앱 노트 목록으로 복사), ComfyUI `bmk_notes` 폴더와의 양방향 노트 동기화, LoRA 설정이 있는 노트의 LoRA 텍스트 표시, 노트 목록 우클릭으로 빈 폴더·하위 폴더 만들기(이 셋은 0.9.17부터).
- **Windows 편의:** 파일 탐색·라이브러리 우클릭 메뉴(탐색기에서 위치 열기·기본 앱으로 열기·경로 복사), Ctrl+N/W/Tab 등 단축키, Ctrl+휠 썸네일 크기 조절, 창 크기·화면 폭 복원.
- 원본 프롬프트·추정 태그·작업 텍스트 구분, 로컬 WD 태깅과 다국어 텍스트 의미 검색.
- 사용자 데이터 폴더 지정, 원본 누락 정리·재연결, 160px 온디맨드 썸네일·캐시 정리·안전 백업 초기화, 편집 작업 보관/복구.

[사용 안내](docs/USAGE.md) · [개발/검증](docs/DEVELOPMENT.md) · [유지보수 핸드오프](docs/HANDOFF.md) · [배포 준비](docs/RELEASING.md)

## 다운로드하고 실행

1. [GitHub 배포 페이지](https://github.com/qoalsrb88/BMK-AI-Studio/releases)에서 **0.11.0 CPU 또는 NVIDIA ZIP**을 받습니다. GPU가 없거나 가볍게 시작하려면 CPU판을 선택하세요. NVIDIA판은 호환 드라이버가 필요합니다.
2. ZIP 전체를 새 폴더에 압축 해제합니다.
3. `BMK-AI-Studio.exe`를 실행합니다. `_internal`을 포함한 폴더 전체를 함께 보관하세요.

Python·ComfyUI 설치나 GitHub 로그인이 필요하지 않습니다. `Source code (zip)`은 개발용 소스이며 실행 파일이 아닙니다. 배포본에는 유료 코드 서명을 사용하지 않아 Windows 게시자/보안 경고가 표시될 수 있습니다. 공식 Release의 파일명과 SHA256을 확인하세요. [실행·업데이트 안내](docs/BINARY_README.md)를 참고하세요.

## 소스에서 실행

Windows x64, Python 3.12 기준입니다. PowerShell에서 프로젝트 폴더를 열고 실행하세요.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-ai.txt
.\.venv\Scripts\python.exe -m pip install torch==2.14.0 torchvision==0.29.0 --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m bmk_studio.app
```

위 명령은 CPU 구성이며 GPU가 없어도 사용할 수 있습니다. CUDA 구성은 [개발 안내](docs/DEVELOPMENT.md)를 참고하세요. 설치 후 `Start.cmd` 또는 콘솔 없는 `Start.vbs`로도 실행할 수 있습니다. 다른 PC의 가상환경을 그대로 복사하지 마세요.

## 데이터와 모델

기본 데이터 위치는 `%LOCALAPPDATA%/BMK-AI-Studio`입니다. 설정에서 별도 폴더를 선택하거나 `--user-directory` 실행 옵션을 사용할 수 있습니다. 업데이트/백업 시 사용자 데이터 폴더와 외부 원본/모델을 따로 보존하세요.

모델 가중치는 저장소에 포함하지 않습니다. 앱에서 지원 모델을 다운로드하거나 기존 로컬 모델을 선택합니다. 모델 설치에는 네트워크가 필요하지만 로컬 WD 태깅·의미 검색은 오프라인으로 동작하며, 사용자가 직접 실행하는 클라우드 VLM 보강 외에는 이미지·프롬프트를 외부로 업로드하지 않습니다(로컬 Ollama/LM Studio VLM 사용 시 완전 로컬 처리). 모델별 이용 조건은 별도입니다.

## 검증과 제한

현재 소스 검사는 폴더 복사·업로드 제외 정책·배포 패키지·성능/고DPI·Wave 2/3·시맨틱 태깅/VLM 및 UI 대개편 회귀 검사를 포함해 단위 테스트 254개, Qt 스위트 28개입니다. 실행 파일의 GPU·압축 해제 검증 범위는 각 Release 안내에 기록합니다. [GitHub Actions 검사 결과](https://github.com/qoalsrb88/BMK-AI-Studio/actions/workflows/windows-tests.yml)는 각 커밋에서 확인할 수 있습니다. CI는 CPU·합성 데이터를 사용하며 실제 GPU/로컬 모델 검사는 별도입니다. 검증 결과가 모든 PC에서의 호환성을 보장하지는 않습니다.

설정 → 업데이트에서 로그인 없이 새 버전을 확인하고 GitHub 배포 페이지를 엽니다. 새 ZIP을 새 폴더에 풀고 기존 앱을 종료한 뒤 실행하는 수동 업데이트 방식입니다. 유료 서명과 자동 설치는 현재 배포 범위에 포함하지 않으며, 이전 비공개 로그인·서명 업데이트 코드는 소스에서 정리했습니다(과거 기록은 Git 이력 및 `archive/checkpoint-20260914-141509` 태그에 보관). Windows HTTPS는 Schannel을 사용합니다. PixAI 연동은 보류합니다. 자세한 이력은 [배포 개선 기록](docs/DISTRIBUTION_PROGRESS.md)을 참고하세요. 의미 검색은 프롬프트/태그 텍스트 대상이며 이미지 픽셀 CLIP 검색이 아닙니다. 파일 탐색에는 원본 삭제·이동 기능이 없습니다. 기록되지 않은 생성 프롬프트나 실제 실행 분기를 추측하지 않습니다.

노트 가져오기는 JSON을 앱의 노트 목록으로 복사하며 원래 폴더와 실시간으로 동기화하지 않습니다. 0.9.16부터 BMK 노트로 보이지 않는 JSON(워크플로·설정·데이터 파일)과 `.trash`·`.bmk_*` 파일을 건너뛰고, 같은 폴더·제목의 기존 노트는 덮어쓰거나 중복으로 만들지 않으며, 새 노트가 200개 이상이면 먼저 확인을 받습니다. 0.9.15 이하에는 이 안전장치가 없으니 노트 폴더(예: ComfyUI `bmk_notes`)만 골라 가져오세요. 자세한 기준은 [사용 안내](docs/USAGE.md)를 참고하세요.

0.9.17부터 설정에서 ComfyUI `bmk_notes` 폴더 동기화를 켤 수 있습니다. 분류는 하위 폴더, 제목은 `<제목>.json`으로 맞추고, 앱 저장 약 2초 뒤·창으로 돌아올 때·10초마다 양쪽 변경을 반영합니다. 처음 켤 때 바뀔 내용을 보여 주고 폴더를 ZIP으로 백업하며, 양쪽에서 모두 바뀐 노트는 덮어쓰지 않고 충돌로 남깁니다. 파일은 지우지 않고 폴더의 `.trash`로 옮깁니다. ComfyUI 노드 화면은 자동으로 다시 읽지 않으므로 앱에서 고친 노트는 ComfyUI에서 ↻(R)를 누른 뒤 고쳐야 합니다. 자세한 규칙은 [사용 안내](docs/USAGE.md)를 참고하세요.

## 라이선스

[MIT](LICENSE), copyright 2026 qoalsrb88. 외부 코드·라이브러리·모델에는 각각의 조건이 적용됩니다. [Third-party notices](THIRD_PARTY_NOTICES.md)를 참고하세요.
