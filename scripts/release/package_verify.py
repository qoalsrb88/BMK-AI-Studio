"""릴리스 ZIP 생성, 새 포터블 폴더 압축 해제 및 전체 파일 SHA256 대조 검증."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from package_release import digest, package  # noqa: E402
from release.common import REPO_ROOT, flavor_paths, read_commit  # noqa: E402


def _validate_build_info(build: dict, expected_version: str, expected_commit: str) -> None:
    if (
        build.get('version') != expected_version
        or build.get('source_commit') != expected_commit
        or build.get('source_dirty') is not False
    ):
        raise ValueError(f'빌드 출처 정보가 일치하지 않습니다: {build}')


def verify_package(
    version: str,
    flavor: str,
    commit: str | None = None,
    package_only: bool = False,
    root: Path = REPO_ROOT,
) -> dict:
    """번들을 ZIP으로 묶고 새 폴더에 압축 해제한 뒤 모든 파일 크기·SHA256을 대조합니다."""
    paths = flavor_paths(version, flavor, root)
    expected_commit = read_commit(paths['evidence_dir'], commit)
    evidence = paths['flavor_evidence']
    evidence.mkdir(parents=True, exist_ok=True)

    archive_path = paths['archive_path']
    manifest_path = archive_path.with_suffix('.manifest.json')
    if not package_only and archive_path.is_file() and manifest_path.is_file():
        # --package-only 이후 압축 해제 검증만 이어서 재실행할 때 기존 ZIP·manifest 무결성을 재검증합니다.
        report = json.loads(manifest_path.read_text(encoding='utf-8'))
        _validate_build_info(report.get('build', {}), paths['version'], expected_commit)
        if archive_path.stat().st_size != report.get('archive_bytes') or digest(archive_path) != report.get('archive_sha256'):
            raise ValueError(f'기존 ZIP과 manifest의 크기/SHA256이 일치하지 않습니다: {archive_path}')
    else:
        build_info_file = paths['bundle_dir'] / 'build-info.json'
        if not build_info_file.is_file():
            raise FileNotFoundError(f'build-info.json이 없습니다: {build_info_file}')
        _validate_build_info(json.loads(build_info_file.read_text(encoding='utf-8-sig')), paths['version'], expected_commit)
        report = package(paths['bundle_dir'], archive_path)
        _validate_build_info(report['build'], paths['version'], expected_commit)

    if package_only:
        return {'passed': True, 'package_only': True, 'files': report['file_count']}

    dest = paths['portable_dir']
    if dest.exists():
        raise FileExistsError(f'기존 포터블 폴더를 보존합니다: {dest}')
    dest.mkdir(parents=True)
    resolved_dest = dest.resolve()

    with zipfile.ZipFile(archive_path) as packed:
        for entry in packed.infolist():
            mode = (entry.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError(f'ZIP 내부 심볼릭 링크는 허용하지 않습니다: {entry.filename}')
            parts = Path(entry.filename).parts
            if not parts or parts[0] != report['archive_root'] or '..' in parts or Path(entry.filename).is_absolute():
                raise ValueError(f'안전하지 않은 ZIP 엔트리 경로입니다: {entry.filename}')
            target = (resolved_dest / Path(*parts[1:])).resolve()
            target.relative_to(resolved_dest)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with packed.open(entry) as source, target.open('xb') as output:
                shutil.copyfileobj(source, output, 4 * 1024 * 1024)

    expected_paths = {item['path'] for item in report['files']}
    extracted_paths = {p.relative_to(resolved_dest).as_posix() for p in resolved_dest.rglob('*') if p.is_file()}
    if expected_paths != extracted_paths:
        raise ValueError('압축 해제 파일 목록이 manifest와 일치하지 않습니다.')

    for item in report['files']:
        extracted = resolved_dest / item['path']
        if extracted.stat().st_size != item['bytes'] or digest(extracted) != item['sha256']:
            raise ValueError(f'압축 해제 파일 해시 불일치: {item["path"]}')

    # 압축 해제된 build-info.json도 출처 검증하고 외부 manifest의 build 메타데이터와 대조합니다.
    extracted_build = json.loads((resolved_dest / 'build-info.json').read_text(encoding='utf-8-sig'))
    _validate_build_info(extracted_build, paths['version'], expected_commit)
    manifest_build = report.get('build', {})
    for key in ('version', 'source_commit', 'source_dirty', 'cuda', 'qt', 'pyside'):
        if extracted_build.get(key) != manifest_build.get(key):
            raise ValueError(f'압축 해제 build-info.json과 외부 manifest 불일치({key}): {extracted_build.get(key)!r} != {manifest_build.get(key)!r}')

    summary = {
        'passed': True,
        'flavor': paths['flavor'],
        'files': report['file_count'],
        'archive_bytes': report['archive_bytes'],
        'archive_sha256': report['archive_sha256'],
        'manifest_sha256': digest(manifest_path),
        'exe_sha256': digest(resolved_dest / 'BMK-AI-Studio.exe'),
    }
    (evidence / 'extraction.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print('Extracted hashes passed:', paths['flavor'], report['file_count'], flush=True)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--flavor', required=True, choices=['CPU', 'NVIDIA', 'cpu', 'nvidia'], help='배포 구성')
    parser.add_argument('--commit', help='검증 대상 40자 커밋 SHA (생략 시 validation-<버전>/commit.txt)')
    parser.add_argument('--package-only', action='store_true', help='ZIP 생성·검증만 수행하고 압축 해제를 생략')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    verify_package(args.version, args.flavor, commit=args.commit, package_only=args.package_only, root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
