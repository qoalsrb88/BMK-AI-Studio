"""공용 Qt UI 헬퍼.

`app.py`, `workspace.py`, `note_sync_ui.py` 등 여러 화면 모듈이 순환 import 없이
공용 위젯·텍스트 편집 보조 함수를 공유하도록 분리했습니다.
"""
from __future__ import annotations

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget


def button(text, fn, primary=False):
    """텍스트 버튼을 생성합니다. 아이콘은 호출자가 필요 시 decorate()로 명시 지정합니다."""
    btn = QPushButton(text)
    btn.setProperty('primary', primary)
    btn.clicked.connect(fn)
    return btn


def row(*widgets):
    """여백 없는 수평 행 컨테이너에 위젯을 순서대로 배치합니다."""
    host = QWidget()
    layout = QHBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    for item in widgets:
        layout.addWidget(item)
    return host


def replace_text(editor, text):
    """에디터 전체 텍스트를 단일 Undo 편집 블록으로 교체합니다(Ctrl+Z 복구 유지)."""
    cursor = editor.textCursor()
    cursor.beginEditBlock()
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.insertText(text)
    cursor.endEditBlock()


def fit_to_screen(window, width, height, margin_x=48, margin_y=72):
    """창·다이얼로그 크기를 현재 모니터의 availableGeometry 이내로 안전하게 제한합니다."""
    parent = window.parentWidget()
    screen = (parent.screen() if parent is not None else None) or window.screen() or QApplication.primaryScreen()
    target_w, target_h = int(width), int(height)
    if screen is not None:
        avail = screen.availableGeometry()
        if avail.width() > 0 and avail.height() > 0:
            max_w = max(320, avail.width() - int(margin_x))
            max_h = max(240, avail.height() - int(margin_y))
            if window.minimumWidth() > max_w:
                window.setMinimumWidth(max_w)
            if window.minimumHeight() > max_h:
                window.setMinimumHeight(max_h)
            target_w = min(target_w, max_w)
            target_h = min(target_h, max_h)
    target_w = max(target_w, window.minimumWidth())
    target_h = max(target_h, window.minimumHeight())
    window.resize(target_w, target_h)
    return target_w, target_h
