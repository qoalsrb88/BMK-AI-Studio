"""Build a new Windows bundle; never replace an existing application folder."""
import importlib.metadata as metadata
import json,os,re,shutil,ssl,subprocess,sys,uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parent

# PyInstaller가 자동 수집하지 않는 비표준 패치 Python 런타임(예: Codex 사설 캐시 런타임)을 빌드 전 차단합니다.
_FORBIDDEN_RUNTIME_MARKERS=('codex-runtimes',)
_FORBIDDEN_SSL_MARKERS=('codex-rejected-cas.pem',)
_PEM_LITERAL_PATTERN=re.compile(r'''['"][^'"\r\n]+\.pem['"]''',re.IGNORECASE)

def verify_build_python_ssl(ssl_file=None,base_prefix=None):
    """빌드 Python 런타임의 ssl 모듈이 번들에서 누락될 동반 CA 파일에 의존하지 않는지 검증합니다."""
    check_runtime=ssl_file is None and base_prefix is None
    prefix=Path(base_prefix if base_prefix is not None else sys.base_prefix).resolve()
    prefix_parts={part.lower() for part in prefix.parts}
    for marker in _FORBIDDEN_RUNTIME_MARKERS:
        if marker in prefix_parts:
            raise RuntimeError(
                f'비표준 사설 Python 런타임({prefix})에서는 Windows 패키지를 빌드할 수 없습니다. '
                '공식 표준 Python 3.12 가상환경으로 빌드해 주세요.'
            )
    resolved_ssl=Path(ssl_file if ssl_file is not None else ssl.__file__).resolve()
    if resolved_ssl.is_file():
        src=resolved_ssl.read_text(encoding='utf-8',errors='replace')
        for marker in _FORBIDDEN_SSL_MARKERS:
            if marker in src:
                raise RuntimeError(
                    f'패치된 ssl.py({resolved_ssl})가 PyInstaller 번들에 포함되지 않는 외부 파일({marker})을 요구합니다. '
                    '공식 표준 Python 3.12 가상환경으로 빌드해 주세요.'
                )
        if '__file__' in src and _PEM_LITERAL_PATTERN.search(src):
            raise RuntimeError(
                f'패치된 ssl.py({resolved_ssl})가 모듈 경로(__file__) 기준 .pem 파일을 직접 참조합니다. '
                '공식 표준 Python 3.12 가상환경으로 빌드해 주세요.'
            )
    if check_runtime:
        ctx=ssl.create_default_context()
        if ctx.verify_mode!=ssl.CERT_REQUIRED or not ctx.check_hostname:
            raise RuntimeError('빌드 Python의 기본 SSL 컨텍스트 검증 설정이 올바르지 않습니다.')
    return {'base_prefix':str(prefix),'ssl_file':str(resolved_ssl)}

# 런타임에서 전혀 사용하지 않는 모듈만 안전 제외합니다(CUDA·torch 핵심·sympy·timm·OpenEXR·tokenizers는 보존).
EXCLUDED_MODULES=(
    'folder_paths','comfy',
    'tkinter','_tkinter',
    'hf_xet','networkx',
    'pydoc_data','idlelib','lib2to3',
    'onnxruntime.datasets','onnxruntime.transformers','onnxruntime.quantization','onnxruntime.tools',
)
# 빌드 타임 전용 실행 도구만 빌드 직후 정리합니다(CUDA DLL·런타임 라이브러리는 절대 제거하지 않음).
POST_BUILD_PRUNE_RELATIVE=(
    Path('_internal')/'torch'/'bin'/'protoc.exe',
)

def prune_build_only_artifacts(bundle):
    """번들 내부에서 런타임에 불필요한 명시적 빌드 도구만 안전하게 제거합니다."""
    bundle=Path(bundle).resolve()
    removed=[]
    for rel in POST_BUILD_PRUNE_RELATIVE:
        target=(bundle/rel).resolve()
        target.relative_to(bundle)
        if target.is_file():
            target.unlink()
            removed.append(rel.as_posix())
    return removed

def main():
    verify_build_python_ssl()
    from bmk_studio import __version__
    destination=(ROOT/os.environ.get('BMK_BUILD_FOLDER','package')).resolve()
    destination.relative_to(ROOT)
    bundle=destination/'BMK-AI-Studio'
    if bundle.exists():raise FileExistsError('Choose a new BMK_BUILD_FOLDER; existing bundles are preserved.')
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip())
    if os.environ.get('BMK_RELEASE_BUILD')=='1' and dirty:raise RuntimeError('Release builds require a clean source commit.')
    work=ROOT/'build'/('windows-'+uuid.uuid4().hex);work.mkdir(parents=True)
    licenses=work/'third_party_licenses';licenses.mkdir()
    inventory=[]
    for dist in metadata.distributions():
        name=dist.metadata['Name']
        inventory.append({'name':name,'version':dist.version,'license':dist.metadata.get('License-Expression') or dist.metadata.get('License','')})
        for item in dist.files or []:
            if not any(part.lower().startswith(('license','copying','notice')) for part in item.parts):continue
            src=Path(dist.locate_file(item))
            if src.is_file() and src.suffix.lower() not in ('.py','.pyc','.pyd','.dll'):
                target=licenses/name/str(item).replace('..','_');target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,target)
    (licenses/'inventory.json').write_text(json.dumps(inventory,indent=2),encoding='utf-8')
    python_license=Path(sys.base_prefix)/'LICENSE.txt'
    if python_license.is_file():shutil.copy2(python_license,licenses/'PYTHON-LICENSE.txt')
    version=tuple(int(v) for v in __version__.split('.'))+(0,)
    version_file=work/'version-info.txt'
    version_file.write_text(f'''VSVersionInfo(ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f, flags=0x2, OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)), kids=[StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName','qoalsrb88'),StringStruct('FileDescription','BMK AI Studio'),StringStruct('FileVersion','{__version__}'),StringStruct('ProductName','BMK AI Studio'),StringStruct('ProductVersion','{__version__}'),StringStruct('OriginalFilename','BMK-AI-Studio.exe'),StringStruct('LegalCopyright','Copyright 2026 qoalsrb88')])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])''',encoding='utf-8')
    env=os.environ.copy();env['PYINSTALLER_CONFIG_DIR']=str(work/'cache')
    # Do not resolve DLLs from unrelated tools (for example Poppler/Conda ICU)
    # on the caller's PATH. Qt uses the compatible Windows ICU implementation.
    windows=Path(os.environ.get('WINDIR',r'C:\Windows'))
    env['PATH']=os.pathsep.join(map(str,(Path(sys.executable).parent,Path(sys.base_prefix),windows/'System32',windows)))
    for key in ('PYTHONPATH','PYTHONHOME','QT_PLUGIN_PATH','QML2_IMPORT_PATH'):
        env.pop(key,None)
    command=[sys.executable,'-m','PyInstaller','--onedir','--windowed','--noupx','--name','BMK-AI-Studio',
        '--distpath',str(destination),'--workpath',str(work),'--specpath',str(work),
        '--version-file',str(version_file),'--additional-hooks-dir',str(ROOT/'scripts/pyinstaller_hooks'),
        '--collect-all','timm','--collect-all','safetensors','--copy-metadata','torch','--copy-metadata','torchvision',
        '--hidden-import','imagecodecs','--collect-all','OpenEXR','--collect-all','tokenizers',
        '--copy-metadata','huggingface_hub','--copy-metadata','timm',
        '--add-data',str(licenses)+':third_party_licenses',
        '--add-data',str(ROOT/'bmk_studio/vendor/BMK_LICENSE.txt')+':bmk_studio/vendor']
    tagpack=ROOT/'bmk_studio/tagpack/tagpack.json.gz'
    if os.environ.get('BMK_REQUIRE_TAGPACK')=='1' and not tagpack.is_file():
        raise FileNotFoundError('BMK_REQUIRE_TAGPACK=1 requires bmk_studio/tagpack/tagpack.json.gz (run scripts/sync_tagorg.py first).')
    if tagpack.is_file():
        command.extend(['--add-data',str(tagpack)+':bmk_studio/tagpack'])
    pack_info=ROOT/'bmk_studio/tagpack/pack_info.json'
    if pack_info.is_file():
        command.extend(['--add-data',str(pack_info)+':bmk_studio/tagpack'])
    for module in EXCLUDED_MODULES:
        command.extend(['--exclude-module',module])
    command.append(str(ROOT/'package_entry.py'))
    vision=Path(metadata.distribution('torchvision').locate_file('torchvision'))
    for binary in sorted(vision.iterdir()):
        if binary.suffix.lower() in ('.pyd','.dll'):command.extend(['--add-binary',str(binary)+':torchvision'])
    destination.mkdir(parents=True,exist_ok=True)
    with (destination/'build.log').open('w',encoding='utf-8') as log:
        subprocess.run(command,env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    prune_build_only_artifacts(bundle)
    for source,target in [('LICENSE','LICENSE'),('THIRD_PARTY_NOTICES.md','THIRD_PARTY_NOTICES.md'),
                          ('docs/BINARY_README.md','README.txt'),('docs/DEPENDENCY_SOURCES.md','DEPENDENCY_SOURCES.md')]:
        shutil.copy2(ROOT/source,bundle/target)
    shutil.copytree(ROOT/'docs/licenses',bundle/'licenses')
    import torch
    import PySide6
    from PySide6.QtCore import qVersion
    info={'version':__version__,'source_commit':revision,'source_dirty':dirty,'python':sys.version.split()[0],
          'qt':qVersion(),'pyside':PySide6.__version__,'torch':torch.__version__,'cuda':torch.version.cuda,'signed':False,
          'model_weights_included':False,'tagpack_included':tagpack.is_file(),'repository':'https://github.com/qoalsrb88/BMK-AI-Studio','distribution':'public-zip'}
    (bundle/'build-info.json').write_text(json.dumps(info,indent=2),encoding='utf-8')
    print(bundle/'BMK-AI-Studio.exe',flush=True)

if __name__=='__main__':main()
