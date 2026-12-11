"""Qt Widgets 전용 앱이므로 소프트웨어 OpenGL 렌더러(opengl32sw.dll)를 제외합니다."""
from pathlib import Path
from PyInstaller.utils.hooks import check_requirement
from PyInstaller.utils.hooks.qt import ensure_single_qt_bindings_package, pyside6_library_info

ensure_single_qt_bindings_package("PySide6")

EXCLUDED_EXTRA_BINARIES = frozenset({"opengl32sw.dll"})

if pyside6_library_info.version is not None:
    hiddenimports = ["shiboken6", "inspect"]
    if check_requirement("PySide6 >= 6.4.0"):
        hiddenimports += ["PySide6.support.deprecated"]
    binaries = [
        (source, target)
        for source, target in pyside6_library_info.collect_extra_binaries()
        if Path(source).name.lower() not in EXCLUDED_EXTRA_BINARIES
    ]
