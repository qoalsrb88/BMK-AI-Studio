"""오프스크린 UI 시각 회귀 캡처 도구 (라이트/다크 × 창 크기 × 고DPI 100/125/150%).

실사용 데이터와 레지스트리를 건드리지 않고 임시 폴더의 100% 합성 이미지·노트로
주요 화면(파일 탐색·라이브러리·큰 미리보기·노트·설정)을 PNG로 일괄 캡처합니다.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_ROOT = ROOT / '.local' / 'ui-captures'
ALL_SCREENS = ('explorer', 'library', 'library_batch', 'work', 'tagging', 'edit', 'notes', 'settings', 'settings_vlm', 'palette')


def create_synthetic_images(folder: Path) -> list[Path]:
    """다양한 비율·메타데이터·한글 파일명을 가진 100% 합성 PNG 샘플을 생성합니다."""
    from PIL import Image, ImageDraw
    from PIL.PngImagePlugin import PngInfo

    sub_portraits = folder / '캐릭터_시안'
    sub_scenes = folder / '배경_야경'
    sub_portraits.mkdir(parents=True, exist_ok=True)
    sub_scenes.mkdir(parents=True, exist_ok=True)

    specs = [
        (
            folder / 'moonlight_mountain_01.png',
            (832, 1216),
            ('#1a3548', '#ecc88c', '#122531'),
            'a1111',
            'masterpiece, moonlight mountain valley, quiet atmosphere, cinematic rim light',
            'lowres, blurry, watermark, extra fingers',
        ),
        (
            folder / 'cyberpunk_alley_wide_02.png',
            (1280, 720),
            ('#1f1938', '#4cc2ff', '#ff5da2'),
            'comfy',
            'neon rain street, wet asphalt reflections, volumetric fog, ultra detailed',
            'washed out, jpeg artifacts, text',
        ),
        (
            folder / '한글_긴_파일명_캐릭터_초상화_테스트_03.png',
            (1024, 1024),
            ('#3a2736', '#f4b6c2', '#261a24'),
            'a1111',
            '1girl, silver hair, studio softbox lighting, intricate lace collar, portrait',
            'bad anatomy, low quality, cropped head',
        ),
        (
            folder / 'panoramic_coastline_04.png',
            (1600, 640),
            ('#1c4257', '#f7d694', '#2c6b78'),
            'a1111',
            'wide panoramic coastal cliff, golden hour clouds, turquoise waves',
            'oversaturated, haze, blur',
        ),
        (
            sub_portraits / 'studio_portrait_sample_05.png',
            (768, 1152),
            ('#2a3140', '#d8e2f0', '#586985'),
            'comfy',
            'editorial fashion portrait, warm tungsten key light, sharp eyes',
            'blur, noise, duplicate',
        ),
        (
            sub_scenes / 'night_library_interior_06.png',
            (1152, 896),
            ('#2b211a', '#e8b366', '#4a3525'),
            'a1111',
            'ancient wooden library at night, warm candle lamps, floating dust motes',
            'modern furniture, daylight, lowres',
        ),
    ]

    paths: list[Path] = []
    for index, (path, (width, height), (bg, accent, fg), kind, pos, neg) in enumerate(specs, start=1):
        img = Image.new('RGB', (width, height), bg)
        draw = ImageDraw.Draw(img)
        draw.ellipse(
            (int(width * 0.18), int(height * 0.14), int(width * 0.82), int(height * 0.62)),
            fill=accent,
        )
        draw.polygon(
            [
                (0, height),
                (int(width * 0.25), int(height * 0.56)),
                (int(width * 0.55), int(height * 0.72)),
                (int(width * 0.8), int(height * 0.48)),
                (width, int(height * 0.82)),
                (width, height),
            ],
            fill=fg,
        )
        meta = PngInfo()
        if kind == 'a1111':
            meta.add_text(
                'parameters',
                f'{pos}\nNegative prompt: {neg}\n'
                f'Steps: 28, Sampler: Euler a, CFG scale: 6.5, Seed: {10000 + index * 37}, '
                f'Size: {width}x{height}, Model: synth_v1',
            )
        else:
            graph = {
                '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'synth_comfy_xl.safetensors'}},
                '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': pos, 'clip': ['1', 1]}},
                '3': {'class_type': 'CLIPTextEncode', 'inputs': {'text': neg, 'clip': ['1', 1]}},
                '4': {
                    'class_type': 'KSampler',
                    'inputs': {
                        'seed': 20000 + index * 53,
                        'steps': 24,
                        'cfg': 5.5,
                        'sampler_name': 'dpmpp_2m',
                        'positive': ['2', 0],
                        'negative': ['3', 0],
                    },
                },
            }
            meta.add_text('prompt', json.dumps(graph, ensure_ascii=False))
        img.save(path, pnginfo=meta)
        paths.append(path)
    return paths


def seed_capture_notes(store) -> str:
    """캡처용 중첩 카테고리·LoRA 포함 합성 노트를 생성하고 첫 번째 LoRA 노트 ID를 반환합니다."""
    lora_note_id = store.save_note(
        '은발 기사 초상',
        {
            'prompt': (
                'masterpiece, best quality, 1girl, silver hair, ornate armor,\n'
                'dramatic moonlight, volumetric mist, sharp focus, (cinematic lighting:1.15)'
            ),
            'negative': 'lowres, bad anatomy, watermark, blurry background, jpeg artifacts',
            'notes': '고DPI·최소창 캡처용 LoRA 포함 샘플 노트입니다.',
            'loras': [
                {'name': 'styles/silver_knight_v2.safetensors', 'strength': 0.85, 'enabled': True},
                {'name': 'lighting/rim_light_xl.safetensors', 'strength': 0.60, 'enabled': True},
                {'name': 'experimental/old_lineart.safetensors', 'strength': 0.40, 'enabled': False},
            ],
            'params': {'steps': 28, 'cfg': 6.0, 'sampler': 'euler_ancestral'},
        },
        category='캐릭터/의상',
    )
    store.save_note(
        '네온 빗길 배경',
        {
            'prompt': 'cyberpunk alley, rain reflections, neon kanji signs, moody blue shadows',
            'negative': 'daylight, cartoon, flat shading',
            'notes': '배경 프롬프트 베이스',
        },
        category='배경/야경',
    )
    store.save_note(
        '공통 퀄리티 프리셋',
        {
            'prompt': 'masterpiece, best quality, absurdres, intricate details',
            'negative': 'worst quality, low quality, signature, text, error',
            'notes': '여러 작업에서 재사용하는 공통 프롬프트',
        },
        category='공통/퀄리티',
    )
    store.save_note(
        '초광각 해안선 구도',
        {
            'prompt': 'wide panoramic coastal cliff, golden hour sky, layered clouds, deep ocean',
            'negative': 'cropped, tilted horizon, overexposed',
            'notes': '16:9 이상 배너 구도용 메모',
        },
        category='배경/자연',
    )
    return lora_note_id


def parse_size(spec: str) -> tuple[int, int]:
    parts = spec.lower().split('x')
    if len(parts) != 2:
        raise ValueError(f'잘못된 크기 형식: {spec} (예: 1500x960)')
    return int(parts[0]), int(parts[1])


def pump(app, duration: float = 0.08) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def run_worker(args: argparse.Namespace) -> int:
    """단일 스케일 팩터 환경에서 오프스크린 캡처를 수행합니다."""
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    os.environ['QT_SCALE_FACTOR'] = str(args.scale)
    sys.path.insert(0, str(ROOT))

    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QDialog
    from bmk_studio import app as studio_app
    from bmk_studio.organize import set_favorites, set_rating

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    themes = [t.strip() for t in args.themes.split(',') if t.strip()]
    sizes = [parse_size(s.strip()) for s in args.sizes.split(',') if s.strip()]
    screens = [s.strip() for s in args.screens.split(',') if s.strip()]
    scale_label = f'dpi{int(round(args.scale * 100))}'

    records = []
    with tempfile.TemporaryDirectory(prefix='bmk-capture-ui-', ignore_cleanup_errors=True) as tmp:
        tmp_root = Path(tmp).resolve()
        sample_dir = tmp_root / 'samples'
        data_dir = tmp_root / 'data'
        ini_path = tmp_root / 'qsettings.ini'
        sample_dir.mkdir(parents=True, exist_ok=True)

        image_paths = create_synthetic_images(sample_dir)

        def isolated_qsettings(*_a, **_kw):
            return QSettings(str(ini_path), QSettings.Format.IniFormat)

        app = QApplication([])
        studio_app.configure_app(app)

        with patch.object(studio_app, 'QSettings', side_effect=isolated_qsettings):
            win = studio_app.Studio(data_dir)
            try:
                win.show()
                win.add_paths(image_paths)
                # 백그라운드 썸네일 색인이 끝날 때까지 대기해 실제 갤러리 카드가 그려진 상태로 캡처
                wait_end = time.monotonic() + 8.0
                while getattr(win, 'index_job', None) and win.index_job.isRunning() and time.monotonic() < wait_end:
                    app.processEvents()
                    time.sleep(0.01)
                pump(app, 0.2)

                # 별점·즐겨찾기·노트 시드
                set_favorites(win.store.db, [str(image_paths[0]), str(image_paths[2])], True)
                set_rating(win.store.db, [str(image_paths[0])], 5)
                set_rating(win.store.db, [str(image_paths[1])], 4)
                set_rating(win.store.db, [str(image_paths[2])], 3)
                win.refresh_favorite_badges()
                lora_note_id = seed_capture_notes(win.store)
                win.refresh_notes()
                win.load(image_paths[0])
                win.disk_browser.navigate(str(sample_dir))
                pump(app, 0.25)

                for theme in themes:
                    win.appearance['theme'] = theme
                    win.apply_appearance()
                    pump(app, 0.12)

                    for width, height in sizes:
                        win.resize(width, height)
                        pump(app, 0.12)
                        size_label = f'{width}x{height}'
                        actual = (win.width(), win.height())

                        for screen in screens:
                            filename = f'{scale_label}_{theme}_{size_label}_{screen}.png'
                            dest = out_dir / filename
                            if screen == 'explorer':
                                win.main_tabs.setCurrentIndex(0)
                                win.disk_browser.navigate(str(sample_dir))
                                pump(app, 0.25)
                                if win.disk_browser.proxy.rowCount() > 0:
                                    # 폴더가 아닌 첫 번째 이미지 항목을 선택해 우측 미리보기·프롬프트 패널까지 캡처
                                    target_idx = win.disk_browser.proxy.index(0, 0)
                                    for r in range(win.disk_browser.proxy.rowCount()):
                                        cand = win.disk_browser.proxy.index(r, 0)
                                        item_name = win.disk_browser.proxy.data(cand, 0)  # Qt.DisplayRole
                                        if isinstance(item_name, str) and item_name.lower().endswith('.png'):
                                            target_idx = cand
                                            break
                                    win.disk_browser.view.setCurrentIndex(target_idx)
                                    # 우측 원본 미리보기 백그라운드 디코딩 완료까지 대기
                                    preview_end = time.monotonic() + 3.0
                                    while win.disk_browser.viewer.pixmap_item is None and time.monotonic() < preview_end:
                                        app.processEvents()
                                        time.sleep(0.01)
                                    pump(app, 0.1)
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen == 'library':
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(0)
                                win.library.clearSelection()
                                pump(app, 0.2)
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen == 'library_batch':
                                from PySide6.QtCore import QItemSelectionModel
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(0)
                                sel = win.library.selectionModel()
                                sel.clear()
                                for row_idx in range(min(2, win.library.proxy.rowCount())):
                                    sel.select(win.library.proxy.index(row_idx, 0), QItemSelectionModel.SelectionFlag.Select)
                                pump(app, 0.2)
                                pix = win.grab()
                                pix.save(str(dest))
                                sel.clear()
                            elif screen == 'palette':
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(0)
                                captured = {}

                                def capture_palette(dlg):
                                    dlg.show()
                                    dlg.search_input.setText('테마')
                                    pump(app, 0.12)
                                    p = dlg.grab()
                                    p.save(str(dest))
                                    captured['dialog_size'] = [dlg.width(), dlg.height()]
                                    captured['pixel_size'] = [p.width(), p.height()]
                                    dlg.reject()
                                    return QDialog.DialogCode.Rejected

                                with patch.object(QDialog, 'exec', capture_palette):
                                    win.open_command_palette()
                                records.append({
                                    'file': filename,
                                    'scale': args.scale,
                                    'theme': theme,
                                    'screen': screen,
                                    'requested_window': [width, height],
                                    'actual_window': captured.get('dialog_size', [0, 0]),
                                    'pixel_size': captured.get('pixel_size', [0, 0]),
                                    'min_size_clamped': False,
                                })
                                continue
                            elif screen == 'work':
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(1)
                                win.load(image_paths[0])
                                win.tabs.setCurrentIndex(1)
                                pump(app, 0.2)
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen == 'tagging':
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(0)
                                win.load(image_paths[0])
                                win.tabs.setCurrentIndex(2)
                                win.scores = {
                                    'device': 'cuda',
                                    'model': 'wd-eva02-large-tagger-v3',
                                    'precision': 'fp32',
                                    'scores': [
                                        {'tag': '1girl', 'category': 0, 'score': 0.99},
                                        {'tag': 'solo', 'category': 0, 'score': 0.97},
                                        {'tag': 'witch_hat', 'category': 0, 'score': 0.95},
                                        {'tag': 'coat', 'category': 0, 'score': 0.92},
                                        {'tag': 'black_coat', 'category': 0, 'score': 0.89},
                                        {'tag': 'long_sleeves', 'category': 0, 'score': 0.86},
                                        {'tag': 'short_shorts', 'category': 0, 'score': 0.84},
                                        {'tag': 'pantyhose', 'category': 0, 'score': 0.93},
                                        {'tag': 'black_gloves', 'category': 0, 'score': 0.81},
                                        {'tag': 'eyepatch', 'category': 0, 'score': 0.90},
                                        {'tag': 'black_eyes', 'category': 0, 'score': 0.78},
                                        {'tag': 'brown_hair', 'category': 0, 'score': 0.85},
                                        {'tag': 'medium_hair', 'category': 0, 'score': 0.72},
                                        {'tag': 'looking_at_viewer', 'category': 0, 'score': 0.88},
                                        {'tag': 'simple_background', 'category': 0, 'score': 0.91},
                                        {'tag': 'general', 'category': 9, 'score': 0.98},
                                    ],
                                }
                                win.vlm_result = {
                                    'provider': 'openai',
                                    'model': 'gpt-6.3-astra',
                                    'style': 'phrases',
                                    'depth': 'standard',
                                    'elapsed_ms': 920,
                                    'items': [
                                        {'id': 'd1', 'category': 'material', 'text': 'heavy matte wool coat texture with fine metallic buttons'},
                                        {'id': 'd2', 'category': 'lighting', 'text': 'soft cool rim lighting along coat shoulders and hair edges'},
                                        {'id': 'd3', 'category': 'pose', 'text': 'relaxed standing posture with subtle tilt of the head'},
                                    ],
                                }
                                if hasattr(win, 'preset_seg'):
                                    win.preset_seg.set_current_data('character-design', emit=True)
                                if hasattr(win, 'lang_seg'):
                                    win.lang_seg.set_current_data('ko', emit=True)
                                win.render_tags()
                                pump(app, 0.2)
                                # 시맨틱 칩까지 한눈에 보이도록 약간 아래로 스크롤하지 않고 기본 상단 뷰와 칩 확인
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen == 'edit':
                                win.main_tabs.setCurrentIndex(1)
                                win.image_view_modes.setCurrentIndex(1)
                                win.load(image_paths[0])
                                win.tabs.setCurrentIndex(3)
                                pump(app, 0.2)
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen == 'notes':
                                win.main_tabs.setCurrentIndex(2)
                                win.open_note_id(lora_note_id)
                                pump(app, 0.2)
                                pix = win.grab()
                                pix.save(str(dest))
                            elif screen in ('settings', 'settings_vlm'):
                                captured = {}

                                def capture_exec(dlg):
                                    dlg.show()
                                    pump(app, 0.12)
                                    p = dlg.grab()
                                    p.save(str(dest))
                                    captured['dialog_size'] = [dlg.width(), dlg.height()]
                                    captured['pixel_size'] = [p.width(), p.height()]
                                    dlg.reject()
                                    return QDialog.DialogCode.Rejected

                                with patch.object(QDialog, 'exec', capture_exec):
                                    win.open_settings('vlm' if screen == 'settings_vlm' else None)
                                records.append({
                                    'file': filename,
                                    'scale': args.scale,
                                    'theme': theme,
                                    'screen': screen,
                                    'requested_window': [width, height],
                                    'actual_window': captured.get('dialog_size', [0, 0]),
                                    'pixel_size': captured.get('pixel_size', [0, 0]),
                                    'min_size_clamped': False,
                                })
                                continue
                            else:
                                continue

                            records.append({
                                'file': filename,
                                'scale': args.scale,
                                'theme': theme,
                                'screen': screen,
                                'requested_window': [width, height],
                                'actual_window': [actual[0], actual[1]],
                                'pixel_size': [pix.width(), pix.height()],
                                'min_size_clamped': actual[0] > width or actual[1] > height,
                            })
            finally:
                win.close()
                pump(app, 0.05)
                win.store.db.close()

    part_path = out_dir / f'.manifest_{scale_label}.json'
    part_path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='BMK AI Studio 오프스크린 UI 시각 캡처 도구')
    parser.add_argument('--tag', default=datetime.now().strftime('%Y%m%d_%H%M%S'), help='출력 하위 폴더 이름')
    parser.add_argument('--out', default='', help='직접 지정 출력 폴더 (생략 시 .local/ui-captures/<tag>)')
    parser.add_argument('--themes', default='light,dark', help='캡처할 테마 목록 (쉼표 구분)')
    parser.add_argument('--sizes', default='1500x960,1120x760', help='캡처할 창 논리 크기 목록 (쉼표 구분)')
    parser.add_argument('--scales', default='1.0,1.25,1.5', help='DPI 배율 목록 (쉼표 구분)')
    parser.add_argument('--screens', default=','.join(ALL_SCREENS), help='캡처할 화면 목록 (쉼표 구분)')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--scale', type=float, default=1.0, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        return run_worker(args)

    out_dir = Path(args.out).resolve() if args.out else (DEFAULT_OUT_ROOT / args.tag).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    scales = [float(s.strip()) for s in args.scales.split(',') if s.strip()]

    all_records = []
    for scale in scales:
        cmd = [
            sys.executable,
            __file__,
            '--worker',
            '--scale', str(scale),
            '--out', str(out_dir),
            '--themes', args.themes,
            '--sizes', args.sizes,
            '--screens', args.screens,
        ]
        res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
        if res.returncode != 0:
            print(f'[FAIL] scale={scale}: exit={res.returncode}')
            if res.stdout:
                print(res.stdout)
            if res.stderr:
                print(res.stderr)
            return res.returncode
        scale_label = f'dpi{int(round(scale * 100))}'
        part_path = out_dir / f'.manifest_{scale_label}.json'
        if part_path.is_file():
            all_records.extend(json.loads(part_path.read_text(encoding='utf-8')))
            part_path.unlink()

    manifest = {
        'created_at': datetime.now().isoformat(timespec='seconds'),
        'count': len(all_records),
        'output_dir': str(out_dir),
        'captures': all_records,
    }
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'UI 캡처 완료: {len(all_records)}장 -> {out_dir}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
