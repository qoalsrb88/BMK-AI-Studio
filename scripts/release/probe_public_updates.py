"""비로그인 상태의 앱 UpdateDialog 및 Windows Schannel TLS 공개 업데이트 조회 검증."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT_DIR = SCRIPTS_DIR.parent
for entry in (str(SCRIPTS_DIR), str(REPO_ROOT_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from release.common import REPO_ROOT, normalize_version, release_paths  # noqa: E402


def probe_public_updates(version: str, previous_version: str, root: Path = REPO_ROOT) -> dict:
    """오프스크린 UpdateDialog로 최신/구버전 안내 문구와 Schannel TLS 백엔드를 검증합니다."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    info = release_paths(version, root)
    ver = info['version']
    prev_ver = normalize_version(previous_version)
    tag = info['tag']
    info['evidence_dir'].mkdir(parents=True, exist_ok=True)

    from PySide6.QtNetwork import QSslSocket
    from PySide6.QtWidgets import QApplication
    from bmk_studio import app as studio_app, update_dialog  # noqa: F401

    result: dict = {'passed': False, 'version': ver, 'previous_version': prev_ver}
    original_version = update_dialog.__version__
    try:
        app = QApplication.instance() or QApplication([])
        dialog = update_dialog.UpdateDialog()
        dialog.show()

        def check() -> str:
            dialog.check.click()
            end = time.monotonic() + 20
            while dialog.reply is not None and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            if dialog.reply is not None or not dialog.check.isEnabled():
                raise RuntimeError(f'업데이트 조회 타임아웃: {dialog.status.text()}')
            return dialog.status.text()

        update_dialog.__version__ = ver
        result['current_version_message'] = check()
        if '새로운 버전이 없습니다' not in result['current_version_message']:
            raise RuntimeError(f'최신 버전 안내 불일치: {result["current_version_message"]}')

        update_dialog.__version__ = prev_ver
        result['older_version_message'] = check()
        if ver not in result['older_version_message']:
            raise RuntimeError(f'구버전 업데이트 안내에 {ver} 누락: {result["older_version_message"]}')
        if not dialog.destination.endswith('/tag/' + tag):
            raise RuntimeError(f'업데이트 이동 URL 불일치: {dialog.destination}')

        tls_backend = QSslSocket.activeBackend()
        if tls_backend != 'schannel':
            raise RuntimeError(f'예상 TLS 백엔드(schannel)와 다름: {tls_backend}')

        result.update(
            passed=True,
            anonymous=True,
            tls_backend=tls_backend,
            destination=dialog.destination,
            pythonw=True,
        )
        dialog.reject()
        app.processEvents()
    except Exception:
        result['error'] = traceback.format_exc()
    finally:
        update_dialog.__version__ = original_version

    output = info['evidence_dir'] / 'anonymous-update.json'
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='검증 대상 릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--previous-version', required=True, help='구버전 시뮬레이션 버전 (예: 0.9.18)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = probe_public_updates(args.version, args.previous_version, root=args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get('passed') else 1


if __name__ == '__main__':
    raise SystemExit(main())
