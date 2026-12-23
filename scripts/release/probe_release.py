"""압축 해제된 포터블 배포본의 격리 진단, 네이티브 실행/종료, 실제 모델 추론 검증."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from probe_bundle import probe  # noqa: E402
from release.common import REPO_ROOT, flavor_paths, sha256_file  # noqa: E402


def probe_release(
    version: str,
    flavor: str,
    model_dir: Path | None = None,
    root: Path = REPO_ROOT,
) -> dict:
    """포터블 EXE를 OS-only PATH·격리 데이터로 진단하고 실제 WD v3 모델 추론을 검증합니다."""
    paths = flavor_paths(version, flavor, root)
    evidence = paths['flavor_evidence']
    archive = paths['archive_path']
    manifest_path = archive.with_suffix('.manifest.json')
    report = json.loads(manifest_path.read_text(encoding='utf-8'))

    extraction = json.loads((evidence / 'extraction.json').read_text(encoding='utf-8'))
    if not extraction.get('passed'):
        raise RuntimeError('ZIP 압축 해제 해시 검증이 먼저 통과해야 합니다.')

    # 압축 해제 시점의 ZIP·manifest·포터블 EXE 해시가 현재 후보와 동일한지 진단 전에 대조합니다.
    dest = paths['portable_dir']
    actual_archive_bytes = archive.stat().st_size
    actual_archive_sha = sha256_file(archive)
    actual_manifest_sha = sha256_file(manifest_path)
    actual_exe_sha = sha256_file(dest / 'BMK-AI-Studio.exe')
    if (
        actual_archive_bytes != extraction.get('archive_bytes')
        or actual_archive_bytes != report.get('archive_bytes')
        or actual_archive_sha != extraction.get('archive_sha256')
        or actual_archive_sha != report.get('archive_sha256')
        or actual_manifest_sha != extraction.get('manifest_sha256')
        or actual_exe_sha != extraction.get('exe_sha256')
    ):
        raise RuntimeError('압축 해제 검증 이후 ZIP·manifest 또는 포터블 EXE가 변경되었습니다.')

    build = report.get('build', {})
    build_cuda = build.get('cuda')
    if paths['flavor'] == 'CPU' and build_cuda is not None:
        raise RuntimeError(f'CPU 배포 후보에 CUDA 빌드가 혼입되었습니다: cuda={build_cuda!r}')
    if paths['flavor'] == 'NVIDIA' and not build_cuda:
        raise RuntimeError(f'NVIDIA 배포 후보에 CUDA 버전 정보가 없습니다: build={build!r}')

    raw_model = str(model_dir).strip() if model_dir is not None else os.environ.get('BMK_TAGGER_MODEL', '').strip()
    if not raw_model:
        raise ValueError('WD v3 모델 폴더를 --model 인자 또는 BMK_TAGGER_MODEL 환경변수로 지정하세요.')
    model_path = Path(raw_model)
    if not model_path.is_dir():
        raise ValueError(f'WD v3 모델 폴더가 존재하지 않습니다: {model_path}')

    probe(dest, evidence / 'isolated')

    native = subprocess.run(
        [sys.executable, str(paths['root'] / 'tests' / 'probe_windows_package.py'), str(dest / 'BMK-AI-Studio.exe')],
        capture_output=True,
        timeout=60,
    )
    (evidence / 'native.log').write_bytes(native.stdout + native.stderr)
    if native.returncode != 0:
        raise RuntimeError(f'네이티브 실행/종료 검증 실패 ({paths["flavor"]})')
    print('Native launch and normal close passed:', paths['flavor'], flush=True)

    env = os.environ.copy()
    env['PATH'] = str(Path(os.environ['WINDIR']) / 'System32')
    env['BMK_STUDIO_DATA'] = str(evidence / 'model-profile')
    env['QT_QPA_PLATFORM'] = 'offscreen'
    for key in ('PYTHONPATH', 'PYTHONHOME', 'QT_PLUGIN_PATH', 'QML2_IMPORT_PATH', 'CUDA_VISIBLE_DEVICES'):
        env.pop(key, None)
    if paths['flavor'] == 'CPU':
        env['CUDA_VISIBLE_DEVICES'] = '-1'

    model_report = evidence / 'model.json'
    result = subprocess.run(
        [str(dest / 'BMK-AI-Studio.exe'), '--self-test', str(model_report), '--model', str(model_path.resolve())],
        env=env,
        cwd=evidence,
        capture_output=True,
        timeout=300,
    )
    (evidence / 'model.log').write_bytes(result.stdout + result.stderr)
    data = json.loads(model_report.read_text(encoding='utf-8'))

    expected_device = 'cpu' if paths['flavor'] == 'CPU' else 'cuda'
    if (
        result.returncode != 0
        or not data.get('passed')
        or not data.get('public_zip_update_ui')
        or data.get('gpu', {}).get('device') != expected_device
        or data.get('tls_backend') != 'schannel'
        or not (data.get('python_ssl') or {}).get('ok')
        or data.get('version') != paths['version']
        or not data.get('frozen')
        or 'custom_data_copy_restart' not in data.get('advanced_checks', [])
    ):
        raise RuntimeError(f'실제 모델·런타임 진단 검증 실패: {data}')

    receipt = {
        'passed': True,
        'flavor': paths['flavor'],
        'source_commit': report['build']['source_commit'],
        'archive': archive.name,
        'archive_bytes': actual_archive_bytes,
        'archive_sha256': actual_archive_sha,
        'manifest_sha256': actual_manifest_sha,
        'exe_sha256': actual_exe_sha,
        'extracted_files_verified': report['file_count'],
        'native_passed': True,
        'frozen': True,
        'isolated_path': True,
        'data_copy_restart': True,
        'tls_backend': data['tls_backend'],
        'python_ssl': data['python_ssl'],
        'public_zip_update_ui': True,
        'model': data['gpu'],
        'another_physical_pc': False,
    }
    (evidence / 'result.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt, indent=2), flush=True)
    return receipt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--flavor', required=True, choices=['CPU', 'NVIDIA', 'cpu', 'nvidia'], help='배포 구성')
    parser.add_argument('--model', type=Path, help='WD v3 로컬 모델 폴더 경로 (생략 시 BMK_TAGGER_MODEL 환경변수)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    probe_release(args.version, args.flavor, model_dir=args.model, root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
