"""빌드된 EXE 내부 PYZ.pyz 앱 모듈의 개인정보·인증정보 패턴 및 레거시 모듈 미포함 검사."""
from __future__ import annotations

import argparse
import json
import sys
import types
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from check_repository import PATTERNS  # noqa: E402
from release.common import REPO_ROOT, flavor_paths, release_paths, sha256_file  # noqa: E402

FORBIDDEN_LEGACY_MODULES = frozenset({
    'bmk_studio.legacy_update_dialog',
    'bmk_studio.installer_worker',
})
FORBIDDEN_SSL_MARKERS = ('codex-rejected-cas.pem',)


def iter_code_strings(code: types.CodeType):
    """코드 객체와 중첩 상수(tuple·frozenset·bytes 포함)에서 문자열을 재귀적으로 추출합니다."""
    def _walk(value):
        if isinstance(value, types.CodeType):
            yield value.co_filename
            for item in value.co_consts:
                yield from _walk(item)
        elif isinstance(value, str):
            yield value
        elif isinstance(value, (bytes, bytearray)):
            yield value.decode('latin-1')
        elif isinstance(value, (tuple, frozenset)):
            for item in value:
                yield from _walk(item)

    yield from _walk(code)


def scan_ssl_code(code: types.CodeType) -> list[str]:
    """패키징된 stdlib ssl 바이트코드에 번들 누락 위험 사설 CA 마커가 있는지 검사합니다."""
    hits: list[str] = []
    for value in iter_code_strings(code):
        for marker in FORBIDDEN_SSL_MARKERS:
            if marker in value:
                hits.append(marker)
    return hits


def scan_executable(exe_path: Path) -> dict:
    """단일 PyInstaller EXE 내부 PYZ.pyz의 bmk_studio 모듈과 stdlib ssl 모듈을 검사합니다."""
    exe_path = Path(exe_path)
    if not exe_path.is_file():
        raise FileNotFoundError(f'검사할 실행 파일이 없습니다: {exe_path}')
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(exe_path))
    pyz = archive.open_embedded_archive('PYZ.pyz')
    modules = [name for name in pyz.toc if name == 'bmk_studio' or name.startswith('bmk_studio.')]
    if not modules:
        raise RuntimeError(f'PYZ.pyz에서 bmk_studio 모듈을 찾지 못했습니다: {exe_path}')

    findings = []
    for name in modules:
        code = pyz.extract(name)
        for value in iter_code_strings(code):
            for label, pattern in PATTERNS:
                if pattern.search(value):
                    findings.append({'module': name, 'type': label})

    if 'ssl' not in pyz.toc:
        raise RuntimeError(f'PYZ.pyz에서 stdlib ssl 모듈을 찾지 못했습니다: {exe_path}')
    ssl_findings = scan_ssl_code(pyz.extract('ssl'))
    legacy = 'bmk_studio.legacy_update_dialog' in modules
    installer = 'bmk_studio.installer_worker' in modules
    if findings or ssl_findings or legacy or installer:
        raise RuntimeError(
            f'컴파일된 번들 정책 위반({exe_path.name}): findings={findings}, '
            f'ssl_findings={ssl_findings}, legacy={legacy}, installer={installer}'
        )
    return {
        'app_modules_scanned': len(modules),
        'private_marker_findings': 0,
        'python_ssl_clean': True,
        'legacy_ui_bundled': legacy,
        'installer_worker_bundled': installer,
        'exe_sha256': sha256_file(exe_path),
    }


def scan_compiled(version: str, flavors: tuple[str, ...] = ('CPU', 'NVIDIA'), root: Path = REPO_ROOT) -> dict:
    """지정 배포 구성들의 빌드 EXE를 검사하고 compiled-scan.json에 병합 기록합니다."""
    info = release_paths(version, root)
    info['evidence_dir'].mkdir(parents=True, exist_ok=True)
    output = info['evidence_dir'] / 'compiled-scan.json'
    result = json.loads(output.read_text(encoding='utf-8')) if output.is_file() else {}
    for flavor in flavors:
        fp = flavor_paths(version, flavor, root)
        exe = fp['bundle_dir'] / 'BMK-AI-Studio.exe'
        result[fp['flavor'].lower()] = scan_executable(exe)

    ordered = {k: result[k] for k in sorted(result)}
    output.write_text(json.dumps(ordered, indent=2), encoding='utf-8')
    print(json.dumps(ordered, indent=2))
    return ordered


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--flavors', nargs='+', default=['CPU', 'NVIDIA'], help='검사할 구성 목록 (기본: CPU NVIDIA)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scan_compiled(args.version, tuple(args.flavors), root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
