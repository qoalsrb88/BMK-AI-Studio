"""한국어·영어 Qt 번역(.qm)만 포함하고 미사용 다국어 번역 파일을 제외합니다."""
from pathlib import Path
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

ALLOWED_TRANSLATION_SUFFIXES = ("_ko.qm", "_en.qm")

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
datas = [
    (source, target)
    for source, target in datas
    if not (
        Path(source).suffix.lower() == ".qm"
        and not Path(source).name.lower().endswith(ALLOWED_TRANSLATION_SUFFIXES)
    )
]
