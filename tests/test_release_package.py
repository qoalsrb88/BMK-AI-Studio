import importlib.util,json,tempfile,unittest,zipfile
from pathlib import Path
spec=importlib.util.spec_from_file_location('package_release',Path(__file__).resolve().parents[1]/'scripts/package_release.py');release=importlib.util.module_from_spec(spec);spec.loader.exec_module(release)
class ReleasePackageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.bundle=self.root/'bundle';self.bundle.mkdir()
        for name in release.REQUIRED:(self.bundle/name).write_text('fixture',encoding='utf-8')
        (self.bundle/'_internal').mkdir();(self.bundle/'_internal/runtime.dll').write_bytes(b'synthetic runtime')
        (self.bundle/'licenses').mkdir();(self.bundle/'licenses/notice.txt').write_text('notice')
        (self.bundle/'build-info.json').write_text(json.dumps({'source_dirty':False,'source_commit':'1'*40,'version':'test'}))
    def tearDown(self):self.temp.cleanup()
    def test_rejects_user_data_weights_and_dirty_source(self):
        for rel in ('local-settings.json','private.sqlite3','model.onnx','_internal/notes/작업.json','_internal/data/user.json',
                    '_internal/user/profile.json','_internal/staging/user/profile.json','_internal/staging/cache/c.json',
                    '_internal/staging/data/secret.json','_internal/staging/models/m.json','_internal/timm/user/secret.json',
                    '_internal/torch/staging/data/session.json','_internal/timm/sub/models/leak.json',
                    '_internal/bmk_studio/data/x.json','_internal/pkg/notes/x.json',
                    '_internal/pkg/.trash/x.json','_internal/pkg/.bmk_meta.json','licenses/data/secret.json'):
            path=self.bundle/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('private',encoding='utf-8')
            with self.assertRaises(ValueError,msg=rel):release.inspect_bundle(self.bundle)
            path.unlink()
        # Legitimate third-party package subdirs under _internal remain allowed.
        for rel in ('_internal/timm/data/imagenet_real_labels.json','_internal/timm/models/resnet.py',
                    '_internal/torch/utils/data/dataset.py','_internal/torch/_vendor/quack/cache/__init__.py',
                    '_internal/sympy/utilities/mathml/data/entities.json'):
            path=self.bundle/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('{}',encoding='utf-8')
        report=release.inspect_bundle(self.bundle)
        paths={item['path'] for item in report['files']}
        self.assertIn('_internal/timm/data/imagenet_real_labels.json',paths)
        self.assertIn('_internal/torch/_vendor/quack/cache/__init__.py',paths)
        (self.bundle/'build-info.json').write_text(json.dumps({'source_dirty':True,'source_commit':'1'*40}))
        with self.assertRaises(ValueError):release.inspect_bundle(self.bundle)
    def test_rejects_excluded_runtime_binaries(self):
        for rel in ('_internal/PySide6/opengl32sw.dll','_internal/PySide6/plugins/imageformats/qpdf.dll',
                    '_internal/PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll',
                    '_internal/torch/bin/protoc.exe',
                    '_internal/imagecodecs/_avif.pyd','_internal/imagecodecs/_avif.cp312-win_amd64.pyd',
                    '_internal/imagecodecs/_brunsli.pyd','_internal/imagecodecs/_brunsli.cp312-win_amd64.pyd'):
            path=self.bundle/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'stub')
            with self.assertRaises(ValueError,msg=rel):release.inspect_bundle(self.bundle)
            path.unlink()
    def test_archive_manifest_matches_and_existing_outputs_survive(self):
        output=self.root/'release.zip';report=release.package(self.bundle,output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(set(archive.namelist()),{'release/'+entry['path'] for entry in report['files']})
        before=release.digest(output)
        with self.assertRaises(FileExistsError):release.package(self.bundle,output)
        self.assertEqual(before,release.digest(output));self.assertEqual(report['archive_sha256'],before)
