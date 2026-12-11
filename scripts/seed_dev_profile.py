"""개발 전용 프로필(%LOCALAPPDATA%/BMK-AI-Studio-dev)용 100% 합성 샘플 시드 스크립트.

실사용 데이터 폴더(%LOCALAPPDATA%/BMK-AI-Studio 및 data-location.json 지정 경로)는
안전 가드로 차단하며, 기존 개발 프로필 데이터는 덮어쓰지 않고 멱등하게 보강합니다.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bmk_studio import data_location
from bmk_studio.core import Store, file_stamp, inspect_image, json_text
from bmk_studio.organize import set_favorites, set_rating
from scripts.capture_ui import create_synthetic_images


def default_dev_profile() -> Path:
    return (Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'BMK-AI-Studio-dev').resolve()


def forbidden_production_roots() -> list[Path]:
    """실사용 데이터 폴더 후보를 수집해 오동작으로 실사용 프로필에 쓰는 것을 막습니다."""
    roots = [data_location.default_directory().resolve()]
    cfg_path = data_location.config_path()
    if cfg_path.is_file():
        try:
            saved = json.loads(cfg_path.read_text(encoding='utf-8')).get('directory', '')
            if saved:
                roots.append(Path(saved).resolve())
        except Exception:
            pass
    return roots


def is_same_or_inside(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def assert_safe_dev_target(target: Path) -> None:
    resolved = target.resolve()
    for prod in forbidden_production_roots():
        if is_same_or_inside(resolved, prod) or is_same_or_inside(prod, resolved):
            raise SystemExit(
                f'[차단] 대상 경로가 실사용 데이터 폴더와 겹칩니다: {resolved} (보호 대상: {prod})'
            )


def _make_thumb_png(path: Path) -> bytes:
    with Image.open(path) as im:
        thumb = ImageOps.exif_transpose(im).convert('RGBA')
    thumb.thumbnail((160, 160))
    buf = io.BytesIO()
    thumb.save(buf, format='PNG')
    return buf.getvalue()


def seed_dev_profile(profile: Path) -> dict[str, int]:
    assert_safe_dev_target(profile)
    profile.mkdir(parents=True, exist_ok=True)

    sample_dir = profile / 'dev-samples'
    sample_dir.mkdir(parents=True, exist_ok=True)
    image_paths = create_synthetic_images(sample_dir)

    store = Store(profile)
    try:
        indexed = 0
        for img_path in image_paths:
            resolved = img_path.resolve()
            key = str(resolved)
            stamp = file_stamp(resolved)
            info = inspect_image(resolved)
            searchable = (resolved.name + '\n' + json_text(info)).casefold()
            store.index_image(key, stamp, searchable, _make_thumb_png(resolved))
            indexed += 1

        # 즐겨찾기·별점·컬렉션(멱등)
        resolved_keys = [str(p.resolve()) for p in image_paths]
        set_favorites(store.db, [resolved_keys[0], resolved_keys[2]], True)
        set_rating(store.db, [resolved_keys[0]], 5)
        set_rating(store.db, [resolved_keys[1]], 4)
        set_rating(store.db, [resolved_keys[2]], 3)

        with store.db:
            for col_name, items in [
                ('개발_베스트', [resolved_keys[0], resolved_keys[2]]),
                ('개발_배경시안', [resolved_keys[1], resolved_keys[3], resolved_keys[5]]),
            ]:
                store.db.execute('INSERT OR IGNORE INTO collections VALUES(?)', (col_name,))
                store.db.executemany(
                    'INSERT OR IGNORE INTO collection_items VALUES(?,?)',
                    [(col_name, item) for item in items],
                )

        # 노트 시드 (같은 분류+제목이 이미 있으면 건너뜀)
        existing = {
            (row[3], row[1])
            for archived in (False, True)
            for row in store.note_entries('', archived=archived)
        }
        note_specs = [
            (
                '캐릭터/의상',
                '개발샘플_은발기사',
                {
                    'prompt': 'masterpiece, 1girl, silver hair, ornate armor, moonlight, cinematic rim light',
                    'negative': 'lowres, bad anatomy, watermark, blurry',
                    'notes': '개발 테스트용 LoRA 포함 노트',
                    'loras': [
                        {'name': 'styles/silver_knight_v2.safetensors', 'strength': 0.85, 'enabled': True},
                        {'name': 'lighting/rim_light_xl.safetensors', 'strength': 0.55, 'enabled': True},
                        {'name': 'unused/test_disabled.safetensors', 'strength': 0.30, 'enabled': False},
                    ],
                    'params': {'steps': 28, 'cfg': 6.0, 'sampler': 'euler_ancestral'},
                },
            ),
            (
                '배경/야경',
                '개발샘플_네온빗길',
                {
                    'prompt': 'cyberpunk alley, rain reflections, neon signs, volumetric fog, wet asphalt',
                    'negative': 'daylight, cartoon, washed out',
                    'notes': '야경 테스트 노트',
                },
            ),
            (
                '공통/퀄리티',
                '개발샘플_공통프리셋',
                {
                    'prompt': 'masterpiece, best quality, absurdres, intricate details',
                    'negative': 'worst quality, low quality, text, watermark',
                    'notes': '공통 품질 태그 프리셋',
                },
            ),
            (
                '배경/자연',
                '개발샘플_해안선구도',
                {
                    'prompt': 'wide panoramic coastal cliff, golden hour clouds, turquoise sea',
                    'negative': 'cropped, overexposed, blur',
                    'notes': '와이드 구도 참고',
                },
            ),
        ]
        notes_created = 0
        for category, title, body in note_specs:
            if (category, title) in existing:
                continue
            nid = store.save_note(title, body, category=category)
            if title == '개발샘플_은발기사':
                revised = dict(body, notes=body['notes'] + ' (개정 v2)')
                store.save_note(title, revised, note_id=nid, category=category)
            notes_created += 1

        # 와일드카드 시드 (존재하면 건너뜀)
        wc_dir = profile / 'wildcards'
        wc_dir.mkdir(parents=True, exist_ok=True)
        wildcards = {
            'dev_mood.txt': 'quiet moonlight\ngolden hour\nneon rain\ncandlelit interior\n',
            'dev_camera.txt': '35mm portrait lens\nwide panoramic shot\nlow angle dramatic view\n',
        }
        wildcards_created = 0
        for name, content in wildcards.items():
            target = wc_dir / name
            if not target.exists():
                target.write_text(content, encoding='utf-8')
                wildcards_created += 1

        # 개발 프로필 초기 창 상태가 비어 있을 때만 샘플 이미지 참조 등록
        state = store.state('window') or {}
        if not state.get('paths'):
            state['paths'] = resolved_keys
            state['current'] = resolved_keys[0]
            store.state('window', state)
    finally:
        store.db.close()

    return {
        'images': indexed,
        'notes_created': notes_created,
        'wildcards_created': wildcards_created,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description='개발 프로필용 100% 합성 테스트 샘플 생성기')
    parser.add_argument('--profile', default='', help='대상 개발 프로필 폴더 (생략 시 %LOCALAPPDATA%/BMK-AI-Studio-dev)')
    args = parser.parse_args()
    profile = Path(args.profile).resolve() if args.profile else default_dev_profile()
    result = seed_dev_profile(profile)
    print(f'개발 프로필 샘플 준비 완료 ({profile}): {result}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
