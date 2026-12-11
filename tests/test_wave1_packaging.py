"""Wave 1-4 회귀 테스트: 패키징 안전 슬림화 훅·빌드 정리·통합 릴리스 스크립트 8종 검증."""
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import tifffile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'scripts'
RELEASE_DIR = SCRIPTS_DIR / 'release'
HAS_PYINSTALLER = importlib.util.find_spec('PyInstaller') is not None


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Wave1PackagingSlimmingTests(unittest.TestCase):
    def test_pyinstaller_hooks_static_policy_without_pyinstaller(self):
        """PyInstaller가 설치되지 않은 CI 환경에서도 훅 정책·상수를 항상 검증합니다."""
        ic_path = SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-imagecodecs.py'
        ic_src = ic_path.read_text(encoding='utf-8')
        self.assertIn('include_py_files=False', ic_src)
        self.assertIn('imagecodecs._imcd', ic_src)
        self.assertIn('imagecodecs._ccitt', ic_src)
        self.assertNotIn('imagecodecs._avif', ic_src)
        self.assertNotIn('imagecodecs._brunsli', ic_src)

        ps_src = (SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-PySide6.py').read_text(encoding='utf-8')
        self.assertIn('opengl32sw.dll', ps_src)

        qc_src = (SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-PySide6.QtCore.py').read_text(encoding='utf-8')
        self.assertIn('_ko.qm', qc_src)
        self.assertIn('_en.qm', qc_src)

        ort_src = (SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-onnxruntime.py').read_text(encoding='utf-8')
        for prefix in ('onnxruntime.datasets', 'onnxruntime.transformers', 'onnxruntime.quantization', 'onnxruntime.tools'):
            self.assertIn(prefix, ort_src)

    @unittest.skipUnless(HAS_PYINSTALLER, 'PyInstaller 빌드 환경 전용 검증')
    def test_pyinstaller_hooks_runtime_collection(self):
        # 1. PySide6 훅: opengl32sw.dll 제외
        pyside_hook = _load_module('hook_pyside6', SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-PySide6.py')
        self.assertFalse(
            any(Path(src).name.lower() == 'opengl32sw.dll' for src, _ in getattr(pyside_hook, 'binaries', [])),
            'hook-PySide6.py에서 opengl32sw.dll이 제외되어야 합니다.',
        )

        # 2. PySide6.QtCore 훅: ko/en 번역(.qm)만 유지
        qtcore_hook = _load_module('hook_qtcore', SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-PySide6.QtCore.py')
        qm_names = [Path(src).name.lower() for src, _ in qtcore_hook.datas if Path(src).suffix.lower() == '.qm']
        self.assertTrue(qm_names, '한국어/영어 Qt 번역 파일이 최소 1개 이상 남아야 합니다.')
        self.assertTrue(all(name.endswith(('_ko.qm', '_en.qm')) for name in qm_names), qm_names)
        self.assertIn('qtbase_ko.qm', qm_names)

        # 3. imagecodecs 훅: hiddenimports 화이트리스트 + datas/binaries에 .py/.pyd 미포함 검증
        ic_hook = _load_module('hook_imagecodecs', SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-imagecodecs.py')
        hidden = set(ic_hook.hiddenimports)
        for required in (
            'imagecodecs._shared',
            'imagecodecs._imcd',
            'imagecodecs._ccitt',
            'imagecodecs._deflate',
            'imagecodecs._zlib',
            'imagecodecs._zstd',
            'imagecodecs._lzma',
            'imagecodecs._jpeg8',
            'imagecodecs._jpeg2k',
            'imagecodecs._webp',
            'imagecodecs._lerc',
        ):
            self.assertIn(required, hidden)
        for excluded in ('imagecodecs._avif', 'imagecodecs._brunsli', 'imagecodecs._tiff', 'imagecodecs._exr'):
            self.assertNotIn(excluded, hidden)
        for src, _ in ic_hook.datas + ic_hook.binaries:
            suffix = Path(src).suffix.lower()
            self.assertNotIn(suffix, ('.py', '.pyd', '.dll'), f'imagecodecs datas/binaries에 코드/바이너리 누출: {src}')

        # 4. onnxruntime 훅: datasets/transformers/quantization/tools 제외
        ort_hook = _load_module('hook_onnxruntime', SCRIPTS_DIR / 'pyinstaller_hooks' / 'hook-onnxruntime.py')
        leaked = [
            name
            for name in ort_hook.hiddenimports
            if name.startswith(('onnxruntime.datasets', 'onnxruntime.transformers', 'onnxruntime.quantization', 'onnxruntime.tools'))
        ]
        self.assertEqual(leaked, [])

    def test_build_windows_exclusions_and_post_build_prune(self):
        build_mod = _load_module('build_windows_mod', ROOT / 'build_windows.py')
        for mod in ('folder_paths', 'comfy', 'tkinter', '_tkinter', 'hf_xet', 'networkx'):
            self.assertIn(mod, build_mod.EXCLUDED_MODULES)
        # torch 핵심 의존성(sympy 등)은 절대 제외 목록에 들어가면 안 됨
        for keep in ('sympy', 'torch', 'timm', 'torchvision', 'OpenEXR', 'tokenizers'):
            self.assertNotIn(keep, build_mod.EXCLUDED_MODULES)

        with tempfile.TemporaryDirectory(prefix='bmk-prune-') as tmp:
            bundle = Path(tmp) / 'BMK-AI-Studio'
            protoc = bundle / '_internal' / 'torch' / 'bin' / 'protoc.exe'
            cuda_dll = bundle / '_internal' / 'torch' / 'lib' / 'cudart64_13.dll'
            protoc.parent.mkdir(parents=True)
            cuda_dll.parent.mkdir(parents=True)
            protoc.write_bytes(b'protoc')
            cuda_dll.write_bytes(b'cuda')
            removed = build_mod.prune_build_only_artifacts(bundle)
            self.assertEqual(removed, ['_internal/torch/bin/protoc.exe'])
            self.assertFalse(protoc.exists())
            self.assertTrue(cuda_dll.exists(), 'CUDA DLL은 절대 삭제되면 안 됩니다.')

    def test_tifffile_compressed_codecs_work_with_whitelist(self):
        pixels = (np.arange(8 * 6 * 3, dtype=np.uint16).reshape(6, 8, 3) * 500)
        with tempfile.TemporaryDirectory(prefix='bmk-tiff-') as tmp:
            for codec in ('lzw', 'deflate', 'zstd', 'packbits', 'lzma'):
                path = Path(tmp) / f'{codec}.tif'
                tifffile.imwrite(path, pixels, photometric='rgb', compression=codec)
                loaded = tifffile.imread(path)
                np.testing.assert_array_equal(loaded, pixels)


class Wave1ReleaseScriptsTests(unittest.TestCase):
    EXPECTED_SCRIPTS = (
        'common.py',
        'package_verify.py',
        'probe_release.py',
        'scan_compiled.py',
        'snapshot_and_ci.py',
        'finalize.py',
        'github_release.py',
        'verify_public.py',
        'probe_public_updates.py',
    )

    def _prepare_release_repo(self, root: Path, version: str = '0.9.99'):
        package_verify = _load_module('release_pkg_verify', RELEASE_DIR / 'package_verify.py')
        package_release = _load_module('package_release_mod', SCRIPTS_DIR / 'package_release.py')

        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=root, check=True)
        subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=root, check=True)
        (root / '.gitignore').write_text('package-*\nrelease-*\nvalidation-*\nportable/\n', encoding='utf-8')
        (root / 'README.md').write_text('synthetic\n', encoding='utf-8')
        subprocess.run(['git', 'add', '.gitignore', 'README.md'], cwd=root, check=True)
        subprocess.run(['git', 'commit', '-q', '-m', 'init'], cwd=root, check=True)
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()

        evidence = root / f'validation-{version}'
        evidence.mkdir()
        (evidence / 'commit.txt').write_text(head + '\n', encoding='utf-8')

        for flavor in ('CPU', 'NVIDIA'):
            bundle = root / f'package-{version}-{flavor.lower()}' / 'BMK-AI-Studio'
            bundle.mkdir(parents=True)
            for req in package_release.REQUIRED:
                (bundle / req).write_text('ok', encoding='utf-8')
            (bundle / '_internal').mkdir()
            (bundle / '_internal' / 'runtime.dll').write_bytes(b'bin')
            (bundle / 'licenses').mkdir()
            (bundle / 'licenses' / 'MIT.txt').write_text('MIT', encoding='utf-8')
            (bundle / 'build-info.json').write_text(
                json.dumps({
                    'version': version,
                    'source_commit': head,
                    'source_dirty': False,
                    'cuda': None if flavor == 'CPU' else '13.0',
                }),
                encoding='utf-8',
            )
            summary = package_verify.verify_package(version, flavor, root=root)
            self.assertTrue(summary['passed'])
            archive = root / f'release-{version}' / f'BMK-AI-Studio-{version}-Windows-x64-{flavor}.zip'
            manifest = json.loads(archive.with_suffix('.manifest.json').read_text(encoding='utf-8'))
            (evidence / flavor / 'result.json').write_text(
                json.dumps({
                    'passed': True,
                    'flavor': flavor,
                    'source_commit': head,
                    'archive': archive.name,
                    'archive_bytes': manifest['archive_bytes'],
                    'archive_sha256': manifest['archive_sha256'],
                }),
                encoding='utf-8',
            )

        (evidence / 'ci.json').write_text(
            json.dumps({'id': 12345, 'head_sha': head, 'status': 'completed', 'conclusion': 'success', 'html_url': 'https://example.invalid/run/1'}),
            encoding='utf-8',
        )
        (evidence / 'compiled-scan.json').write_text(
            json.dumps({
                'cpu': {'app_modules_scanned': 10, 'private_marker_findings': 0, 'legacy_ui_bundled': False, 'installer_worker_bundled': False},
                'nvidia': {'app_modules_scanned': 10, 'private_marker_findings': 0, 'legacy_ui_bundled': False, 'installer_worker_bundled': False},
            }),
            encoding='utf-8',
        )
        rel_dir = root / f'release-{version}'
        (rel_dir / 'qt-everywhere-src-6.11.2.tar.xz').write_bytes(b'qt')
        (rel_dir / 'pyside-setup-everywhere-src-6.11.2.tar.xz').write_bytes(b'pyside')
        return head, rel_dir, evidence

    def test_all_eight_release_scripts_exist_and_expose_help(self):
        for filename in self.EXPECTED_SCRIPTS:
            script = RELEASE_DIR / filename
            self.assertTrue(script.is_file(), f'누락된 릴리스 스크립트: {filename}')
            text = script.read_text(encoding='utf-8')
            self.assertNotIn('ComfyUI-Easy-Install', text, f'로컬 PC 경로 하드코딩 금지: {filename}')
            if filename == 'common.py':
                continue
            proc = subprocess.run(
                [sys.executable, str(script), '--help'],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f'--help 실패({filename}): {proc.stderr}')
            self.assertIn('--version', proc.stdout, filename)

    def test_common_validation_guards_against_path_traversal(self):
        common = _load_module('release_common', RELEASE_DIR / 'common.py')
        self.assertEqual(common.normalize_version('v0.9.19'), '0.9.19')
        self.assertEqual(common.normalize_version('1.0.0-beta.1'), '1.0.0-beta.1')
        for bad in ('../evil', '0.9/19', '0.9\\19', '', 'abc'):
            with self.assertRaises(ValueError, msg=bad):
                common.normalize_version(bad)
        self.assertEqual(common.normalize_flavor('cpu'), 'CPU')
        with self.assertRaises(ValueError):
            common.normalize_flavor('rocm')

    def test_package_verify_package_only_then_extract_resume(self):
        package_verify = _load_module('release_pkg_verify', RELEASE_DIR / 'package_verify.py')
        package_release = _load_module('package_release_mod', SCRIPTS_DIR / 'package_release.py')
        with tempfile.TemporaryDirectory(prefix='bmk-pkg-resume-') as tmp:
            root = Path(tmp).resolve()
            ver = '0.9.99'
            sha = '1' * 40
            ev = root / f'validation-{ver}'
            ev.mkdir()
            (ev / 'commit.txt').write_text(sha, encoding='utf-8')
            bundle = root / f'package-{ver}-cpu' / 'BMK-AI-Studio'
            bundle.mkdir(parents=True)
            for req in package_release.REQUIRED:
                (bundle / req).write_text('ok', encoding='utf-8')
            (bundle / '_internal').mkdir()
            (bundle / '_internal' / 'runtime.dll').write_bytes(b'bin')
            (bundle / 'licenses').mkdir()
            (bundle / 'licenses' / 'MIT.txt').write_text('MIT', encoding='utf-8')
            (bundle / 'build-info.json').write_text(
                json.dumps({'version': ver, 'source_commit': sha, 'source_dirty': False, 'cuda': None}),
                encoding='utf-8',
            )
            # 1차 --package-only → ZIP만 생성
            r1 = package_verify.verify_package(ver, 'CPU', package_only=True, root=root)
            self.assertTrue(r1['package_only'])
            self.assertFalse((root / 'portable' / f'BMK-AI-Studio-{ver}-CPU').exists())
            # 2차 전체 검증 재실행 → 기존 ZIP·manifest 검증 후 압축 해제 완료
            r2 = package_verify.verify_package(ver, 'CPU', package_only=False, root=root)
            self.assertTrue(r2['passed'])
            self.assertTrue((ev / 'CPU' / 'extraction.json').is_file())

    def test_finalize_end_to_end_and_rejects_tampering_or_stray_files(self):
        finalize_mod = _load_module('release_finalize', RELEASE_DIR / 'finalize.py')
        with tempfile.TemporaryDirectory(prefix='bmk-rel-e2e-') as tmp:
            root = Path(tmp).resolve()
            version = '0.9.99'
            head, rel_dir, evidence = self._prepare_release_repo(root, version)

            # 1. 불명 로그 파일 혼입 시 RELEASE_VALIDATION.json 생성 전에 거부
            stray = rel_dir / 'debug.log'
            stray.write_text('private path leak', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                finalize_mod.finalize_release(
                    version, 180, 26, 'review', '리뷰', qt_version='6.11.2', pyside_version='6.11.2', root=root,
                )
            self.assertFalse((rel_dir / 'RELEASE_VALIDATION.json').exists(), '실패 시 결과 파일을 먼저 쓰면 안 됩니다.')
            stray.unlink()

            # 2. compiled-scan.json이 한쪽 flavor만 있으면 거부
            scan_file = evidence / 'compiled-scan.json'
            full_scan = json.loads(scan_file.read_text(encoding='utf-8'))
            scan_file.write_text(json.dumps({'cpu': full_scan['cpu']}), encoding='utf-8')
            with self.assertRaises(RuntimeError):
                finalize_mod.finalize_release(
                    version, 180, 26, 'review', '리뷰', qt_version='6.11.2', pyside_version='6.11.2', root=root,
                )
            scan_file.write_text(json.dumps(full_scan), encoding='utf-8')

            # 3. ZIP이 검증 이후 다른 내용으로 교체되면(SHA256 불일치) 거부
            cpu_zip = rel_dir / f'BMK-AI-Studio-{version}-Windows-x64-CPU.zip'
            orig_bytes = cpu_zip.read_bytes()
            cpu_zip.write_bytes(orig_bytes + b'tampered')
            with self.assertRaises(RuntimeError):
                finalize_mod.finalize_release(
                    version, 180, 26, 'review', '리뷰', qt_version='6.11.2', pyside_version='6.11.2', root=root,
                )
            cpu_zip.write_bytes(orig_bytes)

            # 4. 정상 상태에서는 8종 자산 확정 및 릴리스 노트 생성 성공
            out = finalize_mod.finalize_release(
                version,
                unit_tests=180,
                qt_suites=26,
                review='Cross-reviewed by Codex and Claude',
                review_ko='Codex와 Claude 교차 리뷰를 통과했습니다.',
                previous_version='0.9.18',
                summary_line='테스트 릴리스입니다.',
                changes_markdown='- 패키징 슬림화 검증',
                qt_version='6.11.2',
                pyside_version='6.11.2',
                root=root,
            )
            self.assertTrue(out['ready'])
            self.assertEqual(out['source_commit'], head)
            self.assertEqual(out['assets'], 8)
            self.assertTrue((rel_dir / 'RELEASE_VALIDATION.json').is_file())
            self.assertTrue((rel_dir / 'SHA256SUMS.txt').is_file())
            notes = (evidence / 'release-notes.md').read_text(encoding='utf-8')
            self.assertIn('0.9.99 베타', notes)
            self.assertIn('100%·125%·150%', notes)

    def test_probe_release_requires_explicit_model_dir_and_validates_cuda_flavor(self):
        probe_mod = _load_module('release_probe_mod', RELEASE_DIR / 'probe_release.py')
        with tempfile.TemporaryDirectory(prefix='bmk-probe-req-') as tmp:
            root = Path(tmp).resolve()
            ver = '0.9.99'
            (root / f'release-{ver}').mkdir()
            manifest_path = root / f'release-{ver}' / f'BMK-AI-Studio-{ver}-Windows-x64-CPU.manifest.json'
            ev = root / f'validation-{ver}' / 'CPU'
            ev.mkdir(parents=True)
            (ev / 'extraction.json').write_text('{"passed": true}', encoding='utf-8')

            # CPU 후보인데 CUDA 빌드가 기록되어 있으면 즉시 거부
            manifest_path.write_text(json.dumps({'build': {'cuda': '13.0'}}), encoding='utf-8')
            with self.assertRaises(RuntimeError):
                probe_mod.probe_release(ver, 'CPU', model_dir=root, root=root)

            # 정상 CPU 빌드 manifest에서는 --model 미지정 시 ValueError
            manifest_path.write_text(json.dumps({'build': {'cuda': None}}), encoding='utf-8')
            with patch.dict(os.environ, {'BMK_TAGGER_MODEL': ''}, clear=False):
                with self.assertRaises(ValueError):
                    probe_mod.probe_release(ver, 'CPU', model_dir=None, root=root)

    def test_scan_compiled_inspects_tuple_frozenset_and_bytes_constants(self):
        scan_mod = _load_module('release_scan_mod', RELEASE_DIR / 'scan_compiled.py')
        synthetic_path = 'C:' + '\\' + 'Users' + '\\' + 'alice' + '\\' + 'secret.txt'
        code = compile(
            f"PATHS = ({synthetic_path!r},)\n"
            "TAGS = frozenset({'token_in_set'})\n"
            "RAW = b'bytes_secret_marker'\n",
            'synthetic.py',
            'exec',
        )
        extracted = list(scan_mod.iter_code_strings(code))
        self.assertTrue(any('alice' in s for s in extracted), extracted)
        self.assertIn('token_in_set', extracted)
        self.assertIn('bytes_secret_marker', extracted)

    def test_snapshot_previous_releases_excludes_drafts(self):
        snap_mod = _load_module('release_snap_mod', RELEASE_DIR / 'snapshot_and_ci.py')
        fake_releases = [
            {'id': 1, 'tag_name': 'v0.9.18', 'draft': False, 'assets': [{'id': 10, 'name': 'a.zip', 'size': 1, 'digest': 'sha256:00'}]},
            {'id': 2, 'tag_name': 'v0.9.20', 'draft': True, 'assets': []},
        ]
        with tempfile.TemporaryDirectory(prefix='bmk-snap-') as tmp:
            root = Path(tmp).resolve()
            with patch.object(snap_mod, 'api_get', return_value=fake_releases):
                recorded = snap_mod.snapshot_previous_releases('0.9.19', root=root, headers={'User-Agent': 'test'})
            self.assertEqual([r['tag_name'] for r in recorded], ['v0.9.18'])

    def test_verify_public_uses_anonymous_fetcher_and_validates_payloads(self):
        verify_mod = _load_module('release_verify_pub', RELEASE_DIR / 'verify_public.py')
        with tempfile.TemporaryDirectory(prefix='bmk-vpub-') as tmp:
            root = Path(tmp).resolve()
            ver = '0.9.99'
            prev = '0.9.18'
            sha = 'a' * 40
            ev = root / f'validation-{ver}'
            ev.mkdir()
            (ev / 'commit.txt').write_text(sha, encoding='utf-8')
            small_bytes = b'hello-release-file'
            small_hash = hashlib.sha256(small_bytes).hexdigest()
            big_size = 10 * 1024 * 1024
            big_hash = 'b' * 64
            (ev / 'asset-index.json').write_text(
                json.dumps([
                    {'name': 'SHA256SUMS.txt', 'size': len(small_bytes), 'sha256': small_hash},
                    {'name': 'app.zip', 'size': big_size, 'sha256': big_hash},
                ]),
                encoding='utf-8',
            )
            (ev / 'previous-releases.json').write_text(
                json.dumps([{'id': 1, 'tag_name': f'v{prev}', 'assets': [{'id': 10, 'name': 'old.zip', 'size': 5, 'digest': 'sha256:00'}]}]),
                encoding='utf-8',
            )

            release_obj = {
                'tag_name': f'v{ver}',
                'html_url': f'https://github.com/qoalsrb88/BMK-AI-Studio/releases/tag/v{ver}',
                'draft': False,
                'prerelease': True,
                'assets': [
                    {'name': 'SHA256SUMS.txt', 'state': 'uploaded', 'size': len(small_bytes), 'digest': 'sha256:' + small_hash, 'browser_download_url': 'https://dl/sums'},
                    {'name': 'app.zip', 'state': 'uploaded', 'size': big_size, 'digest': 'sha256:' + big_hash, 'browser_download_url': 'https://dl/app.zip'},
                ],
            }

            class FakeResp(io.BytesIO):
                def __init__(self, data: bytes, status: int = 200, headers: dict | None = None):
                    super().__init__(data)
                    self.status = status
                    self.headers = headers or {}
                def __enter__(self): return self
                def __exit__(self, *args): self.close()

            def fake_fetch(url: str, method: str = 'GET'):
                if url.endswith(f'/releases/tags/v{ver}'):
                    return FakeResp(json.dumps(release_obj).encode())
                if url == 'https://dl/sums':
                    return FakeResp(small_bytes)
                if url == 'https://dl/app.zip' and method == 'HEAD':
                    return FakeResp(b'', status=200, headers={'Content-Length': str(big_size)})
                if url.endswith(f'/git/ref/tags/v{ver}'):
                    return FakeResp(json.dumps({'object': {'type': 'commit', 'sha': sha}}).encode())
                if url.endswith('/bmk_studio/__init__.py'):
                    return FakeResp(f"__version__ = '{ver}'\n".encode())
                if url.endswith('/releases?per_page=100'):
                    return FakeResp(json.dumps([release_obj]).encode())
                if url.endswith('/releases/1'):
                    return FakeResp(json.dumps({'assets': [{'id': 10, 'name': 'old.zip', 'size': 5, 'digest': 'sha256:00'}]}).encode())
                if url.endswith('/pulls?state=open'):
                    return FakeResp(b'[]')
                raise AssertionError(f'예상치 못한 요청: {method} {url}')

            summary = verify_mod.verify_public_release(ver, prev, root=root, fetcher=fake_fetch)
            self.assertTrue(summary['passed'])
            self.assertEqual(summary['source_commit'], sha)
            self.assertTrue((ev / 'anonymous-publication.json').is_file())


if __name__ == '__main__':
    unittest.main()
