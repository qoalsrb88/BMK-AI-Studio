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

    report = package(paths['bundle_dir'], paths['archive_path'])
    build = report['build']
    if (
        build.get('version') != paths['version']
        or build.get('source_commit') != expected_commit
        or build.get('source_dirty') is not False
    ):
        raise ValueError(f'빌드 출처 정보가 일치하지 않습니다: {build}')

    if package_only:
        return {'passed': True, 'package_only': True, 'files': report['file_count']}

    dest = paths['portable_dir']
    if dest.exists():
        raise FileExistsError(f'기존 포터블 폴더를 보존합니다: {dest}')
    dest.mkdir(parents=True)
    resolved_dest = dest.resolve()

    with zipfile.ZipFile(paths['archive_path']) as packed:
        for entry in packed.infolist():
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

    summary = {'passed': True, 'flavor': paths['flavor'], 'files': report['file_count']}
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
