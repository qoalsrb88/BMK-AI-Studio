"""TagOrganizer-Public 정본에서 Python 코어와 tagpack.json.gz를 단방향 동기화합니다."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def resolve_tagorg_source(cli_source: str = '') -> Path:
    candidates = [
        cli_source,
        os.environ.get('TAGORG_SOURCE', ''),
        str(ROOT.parent / 'TagOrganizer-Public'),
        str(ROOT.parent.parent / 'TagOrganizer-Public'),
    ]
    for raw in candidates:
        if not raw:
            continue
        candidate = Path(raw).resolve()
        if (candidate / 'bmk_tag_organizer_core.py').is_file():
            return candidate
    raise FileNotFoundError(
        'TagOrganizer-Public 폴더를 찾지 못했습니다. --source <경로> 또는 TAGORG_SOURCE 환경변수를 지정하세요.'
    )


def find_pack_file(source_root: Path) -> Path:
    for rel in ('build/tagpack.json.gz', 'extension/data/tagpack.json.gz'):
        candidate = source_root / rel
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        'tagpack.json.gz를 찾지 못했습니다. TagOrganizer-Public에서 먼저 팩을 빌드하세요.'
    )


def load_core_module(core_path: Path):
    name = '_tagorg_sync_verify'
    spec = importlib.util.spec_from_file_location(name, core_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f'코어 모듈을 로드할 수 없습니다: {core_path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(name, None)
    return mod


def sync_tagorg(source_dir: str = '') -> dict:
    source_root = resolve_tagorg_source(source_dir)
    core_src = source_root / 'bmk_tag_organizer_core.py'
    pack_src = find_pack_file(source_root)

    core_text = core_src.read_text(encoding='utf-8').replace('\r\n', '\n')
    core_bytes = core_text.encode('utf-8')
    pack_gz = pack_src.read_bytes()
    pack_json = json.loads(gzip.decompress(pack_gz).decode('utf-8'))
    if not isinstance(pack_json.get('tags'), list) or not pack_json['tags']:
        raise ValueError('tagpack.json.gz의 tags 필드가 비어 있거나 올바르지 않습니다.')

    core_mod = load_core_module(core_src)
    verified_pack = core_mod.TagPack(pack_json)
    if len(verified_pack) == 0:
        raise ValueError('TagPack 검증에 실패했습니다(유효 태그 0개).')

    vendor_dir = ROOT / 'bmk_studio' / 'vendor'
    data_dir = ROOT / 'bmk_studio' / 'tagpack'
    vendor_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    (vendor_dir / 'bmk_tag_organizer_core.py').write_bytes(core_bytes)
    (data_dir / 'tagpack.json.gz').write_bytes(pack_gz)

    info = {
        'format': 'bmk-studio-tagorg-sync',
        'schema': 1,
        'sourceRepo': 'qoalsrb88/TagOrganizer-Public',
        'packVersion': str(pack_json.get('version', '')),
        'tagCount': len(pack_json['tags']),
        'aliasCount': len(pack_json.get('aliases') or {}),
        'packBytes': len(pack_gz),
        'coreSha256': sha256_hex(core_bytes),
        'packSha256': sha256_hex(pack_gz),
        'syncedAt': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
    }
    (data_dir / 'pack_info.json').write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description='TagOrganizer-Public 코어 및 태그 팩 동기화')
    parser.add_argument('--source', default='', help='TagOrganizer-Public 저장소 경로')
    args = parser.parse_args()
    info = sync_tagorg(args.source)
    print(
        f"TagOrganizer 동기화 완료: {info['tagCount']:,} tags, "
        f"{info['packBytes'] / 1048576:.2f} MiB, v{info['packVersion']}"
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
