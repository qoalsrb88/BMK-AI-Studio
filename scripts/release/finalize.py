"""RELEASE_VALIDATION.json, SHA256SUMS.txt, asset-index.json, release-notes.md 생성."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from release.common import (  # noqa: E402
    DEFAULT_REPO,
    FLAVORS,
    REPO_ROOT,
    git_head,
    git_is_clean,
    normalize_repo,
    normalize_version,
    read_commit,
    release_paths,
    sha256_file,
)


def _resolve_runtime_versions(
    manifests: dict[str, dict],
    qt_version: str | None,
    pyside_version: str | None,
) -> tuple[str, str]:
    """배포 후보 manifest의 build.qt / build.pyside를 기준으로 소스 아카이브 버전을 확정·대조합니다."""
    build_qts = {m.get('build', {}).get('qt') for m in manifests.values() if m.get('build', {}).get('qt')}
    build_pysides = {m.get('build', {}).get('pyside') for m in manifests.values() if m.get('build', {}).get('pyside')}
    if len(build_qts) > 1:
        raise RuntimeError(f'CPU/NVIDIA 배포 후보의 Qt 버전이 서로 다릅니다: {sorted(build_qts)}')
    if len(build_pysides) > 1:
        raise RuntimeError(f'CPU/NVIDIA 배포 후보의 PySide6 버전이 서로 다릅니다: {sorted(build_pysides)}')

    manifest_qt = next(iter(build_qts), None)
    manifest_pyside = next(iter(build_pysides), None)
    if qt_version and manifest_qt and qt_version != manifest_qt:
        raise RuntimeError(f'지정한 --qt-version({qt_version})이 배포 빌드({manifest_qt})와 다릅니다.')
    if pyside_version and manifest_pyside and pyside_version != manifest_pyside:
        raise RuntimeError(f'지정한 --pyside-version({pyside_version})이 배포 빌드({manifest_pyside})와 다릅니다.')

    resolved_qt = qt_version or manifest_qt
    resolved_pyside = pyside_version or manifest_pyside
    if not resolved_qt or not resolved_pyside:
        raise ValueError('manifest에 qt/pyside 버전이 없으면 --qt-version과 --pyside-version을 지정하세요.')
    return resolved_qt, resolved_pyside


def finalize_release(
    version: str,
    unit_tests: int,
    qt_suites: int,
    review: str,
    review_ko: str,
    *,
    repo: str = DEFAULT_REPO,
    commit: str | None = None,
    previous_version: str | None = None,
    summary_line: str = '',
    changes_markdown: str = '',
    dpi_checked: bool = True,
    qt_version: str | None = None,
    pyside_version: str | None = None,
    extra_assets: tuple[str, ...] = (),
    root: Path = REPO_ROOT,
) -> dict:
    """모든 로컬·CI 검증 증거와 릴리스 폴더 자산 집합을 선행 검증한 뒤 최종 매니페스트·해시·노트를 생성합니다."""
    info = release_paths(version, root)
    ver = info['version']
    tag = info['tag']
    repo = normalize_repo(repo)
    folder = info['release_dir']
    evidence = info['evidence_dir']

    if unit_tests <= 0 or qt_suites <= 0:
        raise ValueError('unit_tests와 qt_suites는 1 이상이어야 합니다.')
    if not review.strip() or not review_ko.strip():
        raise ValueError('review와 review_ko 요약이 모두 필요합니다.')
    if not folder.is_dir():
        raise FileNotFoundError(f'릴리스 폴더가 없습니다: {folder}')

    expected_commit = read_commit(evidence, commit)
    revision = git_head(info['root'])
    if revision != expected_commit:
        raise RuntimeError(f'현재 HEAD({revision})가 검증 커밋({expected_commit})과 다릅니다.')
    if not git_is_clean(info['root']):
        raise RuntimeError('릴리스 확정 전 작업 트리가 깨끗해야 합니다.')

    ci = json.loads((evidence / 'ci.json').read_text(encoding='utf-8'))
    if ci.get('head_sha') != revision or ci.get('conclusion') != 'success':
        raise RuntimeError(f'CI 검증 결과가 일치하지 않습니다: {ci}')

    # 파일 쓰기 전에 두 후보의 manifest를 먼저 읽어 배포 런타임의 Qt/PySide 버전과 파일 집합을 검증합니다.
    validation_file = folder / 'RELEASE_VALIDATION.json'
    sums_file = folder / 'SHA256SUMS.txt'
    if validation_file.exists() or sums_file.exists():
        raise FileExistsError('기존 RELEASE_VALIDATION.json 또는 SHA256SUMS.txt를 보존합니다.')

    expected_core = set()
    manifests = {}
    for flavor in FLAVORS:
        zip_name = f'BMK-AI-Studio-{ver}-Windows-x64-{flavor}.zip'
        manifest_name = f'BMK-AI-Studio-{ver}-Windows-x64-{flavor}.manifest.json'
        expected_core.add(zip_name)
        expected_core.add(manifest_name)
        manifest_path = folder / manifest_name
        if not manifest_path.is_file():
            raise RuntimeError(f'필수 manifest 파일이 누락되었습니다: {manifest_name}')
        manifests[flavor] = json.loads(manifest_path.read_text(encoding='utf-8'))

    qt_ver, pyside_ver = _resolve_runtime_versions(manifests, qt_version, pyside_version)
    expected_sources = {
        f'qt-everywhere-src-{qt_ver}.tar.xz',
        f'pyside-setup-everywhere-src-{pyside_ver}.tar.xz',
    }
    clean_extras = set()
    for name in extra_assets:
        if not name or Path(name).name != name or name in ('RELEASE_VALIDATION.json', 'SHA256SUMS.txt'):
            raise ValueError(f'유효하지 않은 추가 자산 파일명입니다: {name!r}')
        clean_extras.add(name)
    expected_before_write = expected_core | expected_sources | clean_extras

    existing_files = {p.name for p in folder.iterdir() if p.is_file()}
    missing = sorted(expected_before_write - existing_files)
    if missing:
        raise RuntimeError(f'필수 릴리스 자산이 누락되었습니다: {missing}')
    unexpected = sorted(existing_files - expected_before_write)
    if unexpected:
        raise RuntimeError(f'허용되지 않은 파일이 릴리스 폴더에 있습니다: {unexpected}')

    # 후보 result.json, manifest.json, 실제 디스크 ZIP의 커밋·크기·SHA256·CUDA 구성을 3자 대조합니다.
    candidates = {}
    manifest_exe_hashes = {}
    for flavor in FLAVORS:
        item = json.loads((evidence / flavor / 'result.json').read_text(encoding='utf-8'))
        expected_archive = f'BMK-AI-Studio-{ver}-Windows-x64-{flavor}.zip'
        archive_path = folder / expected_archive
        manifest_path = folder / f'BMK-AI-Studio-{ver}-Windows-x64-{flavor}.manifest.json'
        manifest = manifests[flavor]
        build = manifest.get('build', {})
        if (
            not item.get('passed')
            or item.get('source_commit') != revision
            or item.get('archive') != expected_archive
            or not (item.get('python_ssl') or {}).get('ok')
            or build.get('version') != ver
            or build.get('source_commit') != revision
            or build.get('source_dirty') is not False
        ):
            raise RuntimeError(f'{flavor} 후보 검증 결과 또는 manifest 빌드 출처가 일치하지 않습니다.')
        if flavor == 'CPU' and build.get('cuda') is not None:
            raise RuntimeError(f'CPU 배포 manifest에 CUDA 빌드가 기록되어 있습니다: {build.get("cuda")!r}')
        if flavor == 'NVIDIA' and not build.get('cuda'):
            raise RuntimeError(f'NVIDIA 배포 manifest에 CUDA 정보가 없습니다: {build!r}')
        actual_size = archive_path.stat().st_size
        actual_sha = sha256_file(archive_path)
        actual_manifest_sha = sha256_file(manifest_path)
        exe_entry = next((entry for entry in manifest.get('files', []) if entry.get('path') == 'BMK-AI-Studio.exe'), None)
        if not exe_entry or not exe_entry.get('sha256'):
            raise RuntimeError(f'{flavor} manifest에 BMK-AI-Studio.exe 해시가 없습니다.')
        manifest_exe_hashes[flavor.lower()] = exe_entry['sha256']
        if (
            actual_size != item.get('archive_bytes')
            or actual_size != manifest.get('archive_bytes')
            or actual_sha != item.get('archive_sha256')
            or actual_sha != manifest.get('archive_sha256')
            or item.get('manifest_sha256') != actual_manifest_sha
            or item.get('exe_sha256') != exe_entry['sha256']
        ):
            raise RuntimeError(f'{flavor} ZIP/manifest/EXE가 검증 시점 해시와 일치하지 않습니다: {expected_archive}')
        candidates[flavor] = item

    scan = json.loads((evidence / 'compiled-scan.json').read_text(encoding='utf-8'))
    expected_scan_keys = {flavor.lower() for flavor in FLAVORS}
    if set(scan) != expected_scan_keys:
        raise RuntimeError(f'compiled-scan.json에 모든 배포 구성({sorted(expected_scan_keys)})이 필요합니다: 실제 {sorted(scan)}')
    for key, item in scan.items():
        if not (
            isinstance(item, dict)
            and isinstance(item.get('app_modules_scanned'), int)
            and item['app_modules_scanned'] > 0
            and item.get('private_marker_findings') == 0
            and item.get('python_ssl_clean') is True
            and item.get('legacy_ui_bundled') is False
            and item.get('installer_worker_bundled') is False
            and item.get('exe_sha256') == manifest_exe_hashes[key]
        ):
            raise RuntimeError(f'컴파일된 EXE 검사({key}) 위반 또는 현재 배포 EXE와 해시 불일치: {item}')

    report = {
        'version': ver,
        'source_commit': revision,
        'passed': True,
        'signed': False,
        'distribution': 'public-zip',
        'unit_tests': unit_tests,
        'qt_suites': qt_suites,
        'layout_checked_by_offscreen_captures': True,
        'layout_checked_at_display_scaling_above_100_percent': bool(dpi_checked),
        'review': review.strip(),
        'github_ci_run_id': ci['id'],
        'github_ci_url': ci['html_url'],
        'github_ci_conclusion': 'success',
        'candidates': candidates,
        'compiled_privacy_scan': scan,
        'another_physical_pc_tested': False,
        'qt_version': qt_ver,
        'pyside_version': pyside_ver,
    }

    with validation_file.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)

    verified_names_for_sums = sorted(expected_before_write | {'RELEASE_VALIDATION.json'})
    with sums_file.open('x', encoding='utf-8') as stream:
        stream.write(''.join(f'{sha256_file(folder / name)}  {name}\n' for name in verified_names_for_sums))

    final_names = sorted(expected_before_write | {'RELEASE_VALIDATION.json', 'SHA256SUMS.txt'})
    assets = [
        {'name': name, 'size': (folder / name).stat().st_size, 'sha256': sha256_file(folder / name)}
        for name in final_names
    ]
    (evidence / 'asset-index.json').write_text(json.dumps(assets, indent=2), encoding='utf-8')

    rows = '\n'.join(
        f"| {flavor} | [{item['archive']}](https://github.com/{repo}/releases/download/{tag}/{item['archive']}) | {item['archive_bytes']:,} bytes |"
        for flavor, item in candidates.items()
    )
    intro = f'Windows x64용 BMK AI Studio **{ver} 베타**입니다.'
    if summary_line.strip():
        intro += ' ' + summary_line.strip()
    changes_body = changes_markdown.strip() or '- 세부 변경 사항을 게시 전 확인하세요.'
    dpi_line = (
        '화면은 합성 이미지와 노트로 띄운 오프스크린 캡처(라이트·다크 테마, 100%·125%·150% 배율 및 최소 창 크기)로 확인했습니다.'
        if dpi_checked
        else '화면은 합성 이미지와 노트로 띄운 오프스크린 캡처(라이트·다크 테마)로 확인했습니다. **화면 배율 125%·150%와 모든 화면의 실사용 확인은 포함하지 않았습니다.**'
    )
    prev_note = f' 기존 {normalize_version(previous_version)} Release는 보관합니다.' if previous_version else ''

    notes = f'''{intro}

## 변경 사항

{changes_body}

## 다운로드와 실행

| 구성 | 받을 파일 | 크기 |
| --- | --- | --- |
{rows}

1. GPU가 없거나 작은 배포 파일이 필요하면 **CPU** ZIP을 받으세요. NVIDIA GPU 태깅을 사용하려면 **NVIDIA** ZIP과 호환되는 드라이버가 필요합니다.
2. ZIP **전체를 새 폴더**에 풀고 `BMK-AI-Studio.exe`를 실행하세요. `_internal`을 포함한 폴더 전체를 함께 유지합니다.
3. Python·ComfyUI 설치나 GitHub 로그인은 필요하지 않습니다. 태깅 모델 가중치는 별도로 설치합니다. `Source code (zip)`은 실행 파일이 아닌 개발용 소스입니다.

다른 PC에서는 이 Release의 ZIP을 내려받으면 됩니다. 기존 노트·설정도 옮기려면 기존 PC에서 앱을 정상 종료하고 데이터 폴더를 백업·복사한 뒤 새 PC에서 해당 데이터 위치를 지정하세요. 기본 데이터 위치는 `%LOCALAPPDATA%/BMK-AI-Studio`이며, 직접 지정한 데이터 폴더와 외부 원본 이미지·모델은 별도로 옮겨야 합니다.

같은 PC에서 업데이트할 때도 기존 앱을 정상 종료하고 데이터를 백업한 뒤 새 폴더에서 실행하세요. 이전 프로그램 폴더에 덮어쓰지 않고, 바로가기를 새 EXE로 변경합니다.{prev_note}

코드 서명되지 않은 베타이므로 Windows에서 게시자 확인 경고가 나타날 수 있습니다. 공식 Release 파일의 해시를 `SHA256SUMS.txt`와 비교할 수 있습니다. 해시는 파일 일치 확인용이며 게시자 서명을 대체하지 않습니다. 업데이트는 새 버전 확인 후 Release 페이지에서 ZIP을 받는 방식입니다.

## 검증 범위

- 소스 `{revision}`: 단위 검사 {unit_tests}개와 Qt 검사 {qt_suites}개 통과. [GitHub Windows 검사]({ci['html_url']})도 성공했습니다.
- {dpi_line}
- {review_ko.strip()}
- CPU/NVIDIA ZIP 전체 파일을 새 폴더에 압축 해제하고 manifest의 SHA256과 대조했습니다. OS PATH와 격리 데이터에서 frozen 진단, native 창 실행·정상 종료, 데이터 복사·재시작 검사를 통과했습니다.
- 실제 WD EVA02 Large v3 모델과 합성 이미지로 CPU판 `cpu`, NVIDIA판 `cuda`에서 각각 태그 점수를 확인했습니다. Schannel TLS 초기화와 공개 업데이트 화면도 확인했습니다.
- 소스·패키지 정책과 실행 파일 내 앱 모듈 검사에서 개인정보·인증정보 패턴 위반이 없었습니다. 사용자 이미지·노트·모델·개인 설정은 배포물에 포함하지 않습니다.
- **이번 {ver}을 다른 물리 PC에서 실행한 검증은 아직 하지 않았습니다.** 해당 PC의 드라이버·GPU에 따른 호환성 확인은 별도로 필요합니다.

세부 결과는 `RELEASE_VALIDATION.json`, ZIP 내부 전체 파일 해시는 각 `manifest.json`에 있습니다.

## 라이선스

BMK 소스는 MIT입니다. Qt/PySide와 NVIDIA 및 기타 라이브러리는 별도 조건이 적용됩니다. 실행 파일 옆의 라이선스·고지를 유지하세요. 함께 제공하는 Qt/PySide 소스 아카이브는 해당 라이브러리 수정·재빌드용이며 앱 실행에는 필요하지 않습니다.
'''
    (evidence / 'release-notes.md').write_text(notes, encoding='utf-8')
    summary = {'ready': True, 'version': ver, 'source_commit': revision, 'assets': len(assets), 'ci': ci['html_url']}
    print(json.dumps(summary, indent=2))
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--unit-tests', required=True, type=int, help='통과한 단위 테스트 수')
    parser.add_argument('--qt-suites', required=True, type=int, help='통과한 Qt 스모크 스위트 수')
    parser.add_argument('--review', required=True, help='RELEASE_VALIDATION.json용 리뷰 요약(영문)')
    parser.add_argument('--review-ko', required=True, help='release-notes.md용 리뷰 요약(한국어)')
    parser.add_argument('--summary', default='', help='릴리스 노트 첫 문단 요약 문장')
    parser.add_argument('--changes-file', type=Path, help='변경 사항 본문 마크다운 파일 경로')
    parser.add_argument('--previous-version', help='보관 안내에 적을 직전 버전 (예: 0.9.18)')
    parser.add_argument('--no-dpi-check', action='store_true', help='125%%/150%% 배율 미검증 표시')
    parser.add_argument('--qt-version', help='Qt 버전 문자열 (생략 시 현재 환경 자동 조회)')
    parser.add_argument('--pyside-version', help='PySide6 버전 문자열 (생략 시 현재 환경 자동 조회)')
    parser.add_argument('--extra-asset', action='append', default=[], help='표준 6종 외 명시적으로 허용할 추가 공개 자산 파일명(반복 지정 가능)')
    parser.add_argument('--repo', default=DEFAULT_REPO, help='GitHub 저장소 (owner/name)')
    parser.add_argument('--commit', help='대상 40자 커밋 SHA (생략 시 validation-<버전>/commit.txt)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    changes = args.changes_file.read_text(encoding='utf-8') if args.changes_file else ''
    finalize_release(
        args.version,
        args.unit_tests,
        args.qt_suites,
        args.review,
        args.review_ko,
        repo=args.repo,
        commit=args.commit,
        previous_version=args.previous_version,
        summary_line=args.summary,
        changes_markdown=changes,
        dpi_checked=not args.no_dpi_check,
        qt_version=args.qt_version,
        pyside_version=args.pyside_version,
        extra_assets=tuple(args.extra_asset),
        root=args.root,
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
