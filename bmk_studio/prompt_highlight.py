"""Read-only syntax colouring for prompt editors; the text itself is never modified."""
import re
import weakref
from PySide6.QtCore import Qt
from PySide6.QtGui import QSyntaxHighlighter, QTextCharFormat, QColor, QFont, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit
from .appearance import tokens

COMMENT = re.compile(r'^\s*//.*$')
# NovelAI / BMK style weight markers: "1.4::" opens, "::" closes.
NAI_WEIGHT = re.compile(r'(?<![\w.])-?\d+(?:\.\d+)?::|::')
# A1111 style "(tag:1.2)" weights: colour the ":1.2" part.
A1111_WEIGHT = re.compile(r':\s*-?\d+(?:\.\d+)?(?=\s*[)\]])')
EMPHASIS = re.compile(r'[{}\[\]()]')

_A1111_WRAPPED = re.compile(r'^\((.+):\s*(-?\d+(?:\.\d+)?)\)$', re.DOTALL)
_NAI_WRAPPED = re.compile(r'^(-?\d+(?:\.\d+)?)::(.+)::$', re.DOTALL)
_OUTER_A1111_TAIL = re.compile(r'^:\s*(-?\d+(?:\.\d+)?)\)')
_OUTER_NAI_HEAD = re.compile(r'(-?\d+(?:\.\d+)?)::$')

_instances = weakref.WeakSet()


def _format_weight(value: float) -> str:
    rounded = round(max(-5.0, min(5.0, float(value))), 2)
    if abs(rounded) < 1e-9:
        return '0'
    text = f'{rounded:.2f}'.rstrip('0').rstrip('.')
    return text or '0'


def adjust_prompt_weight(text: str, sel_start: int, sel_end: int, delta: float = 0.1):
    """선택 영역 또는 커서가 위치한 태그의 가중치를 증감하고 (새 텍스트, 새 선택 시작, 새 선택 끝)을 반환합니다."""
    n = len(text)
    start = max(0, min(n, int(sel_start)))
    end = max(start, min(n, int(sel_end)))

    if start == end:
        # 선택이 없으면 커서가 속한 쉼표/줄바꿈 단위 태그 범위를 자동 탐색합니다.
        left = start
        while left > 0 and text[left - 1] not in ',\n\r':
            left -= 1
        right = end
        while right < n and text[right] not in ',\n\r':
            right += 1
        while left < right and text[left] in ' \t':
            left += 1
        while right > left and text[right - 1] in ' \t':
            right -= 1
        start, end = left, right

    if start >= end:
        return text, sel_start, sel_end

    # 선택 영역 바깥이 이미 "(inner:1.2)" 또는 "1.2::inner::"로 감싸져 있으면 전체 래퍼를 대상으로 확장합니다.
    if start > 0 and text[start - 1] == '(':
        m_tail = _OUTER_A1111_TAIL.match(text[end:])
        if m_tail:
            start -= 1
            end += m_tail.end()
    elif text[end:end + 2] == '::':
        m_head = _OUTER_NAI_HEAD.search(text[:start])
        if m_head:
            start = m_head.start()
            end += 2

    segment = text[start:end]
    stripped = segment.strip()
    if not stripped:
        return text, sel_start, sel_end

    # 앞뒤 공백은 유지한 채 핵심 토큰만 가중치 변환합니다.
    lead_ws = segment[:len(segment) - len(segment.lstrip(' \t'))]
    trail_ws = segment[len(segment.rstrip(' \t')):]
    core = segment[len(lead_ws):len(segment) - len(trail_ws)] if trail_ws else segment[len(lead_ws):]
    start += len(lead_ws)
    end -= len(trail_ws)

    m_a1111 = _A1111_WRAPPED.match(core)
    m_nai = _NAI_WRAPPED.match(core)
    if m_a1111:
        inner, cur = m_a1111.group(1), float(m_a1111.group(2))
        new_val = round(max(-5.0, min(5.0, cur + delta)), 2)
        replacement = inner if abs(new_val - 1.0) < 1e-6 else f'({inner}:{_format_weight(new_val)})'
    elif m_nai:
        cur, inner = float(m_nai.group(1)), m_nai.group(2)
        new_val = round(max(-5.0, min(5.0, cur + delta)), 2)
        replacement = inner if abs(new_val - 1.0) < 1e-6 else f'{_format_weight(new_val)}::{inner}::'
    else:
        new_val = round(max(-5.0, min(5.0, 1.0 + delta)), 2)
        replacement = core if abs(new_val - 1.0) < 1e-6 else f'({core}:{_format_weight(new_val)})'

    new_text = text[:start] + replacement + text[end:]
    return new_text, start, start + len(replacement)


def count_prompt_stats(text: str) -> tuple[int, int]:
    """프롬프트 텍스트의 (글자 수, 주석 제외 쉼표/줄바꿈 기준 태그 수)를 계산합니다."""
    if not text:
        return 0, 0
    chars = len(text)
    tags = 0
    for line in text.splitlines():
        if COMMENT.match(line):
            continue
        for part in line.split(','):
            if part.strip():
                tags += 1
    return chars, tags


def format_prompt_stats(text: str) -> str:
    """프롬프트 헤더에 표시할 간결한 글자·태그 수 요약 문자열을 반환합니다."""
    chars, tags = count_prompt_stats(text)
    return f'{chars:,}자 · {tags:,}태그' if chars else '0자 · 0태그'


class PromptHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document); _instances.add(self)

    def highlightBlock(self, text):
        t = tokens()
        if COMMENT.match(text):
            comment = QTextCharFormat(); comment.setForeground(QColor(t['muted'])); comment.setFontItalic(True)
            self.setFormat(0, len(text), comment); return
        weight = QTextCharFormat(); weight.setForeground(QColor(t['accent'])); weight.setFontWeight(QFont.Weight.Bold)
        for match in NAI_WEIGHT.finditer(text): self.setFormat(match.start(), match.end() - match.start(), weight)
        for match in A1111_WEIGHT.finditer(text): self.setFormat(match.start(), match.end() - match.start(), weight)
        marks = QTextCharFormat(); marks.setForeground(QColor(t['muted']))
        for match in EMPHASIS.finditer(text): self.setFormat(match.start(), 1, marks)


def attach(document):
    """One highlighter per document, even when documents are swapped between editors."""
    existing = document.findChild(PromptHighlighter)
    return existing or PromptHighlighter(document)


def refresh_all():
    """Re-run every live highlighter, e.g. after the theme changed."""
    for highlighter in list(_instances): highlighter.rehighlight()


def _utf16_offset_to_py(text: str, utf16_pos: int) -> int:
    if utf16_pos <= 0:
        return 0
    units = 0
    for idx, ch in enumerate(text):
        if units >= utf16_pos:
            return idx
        units += 2 if ord(ch) > 0xFFFF else 1
    return len(text)


def _py_offset_to_utf16(text: str, py_pos: int) -> int:
    return len(text[:py_pos].encode('utf-16-le')) // 2


class PromptEdit(QPlainTextEdit):
    """QPlainTextEdit whose current document is always highlighted, including swapped-in documents."""
    def __init__(self, *args):
        super().__init__(*args); attach(self.document())

    def setDocument(self, document):
        super().setDocument(document); attach(document)

    def adjust_weight(self, delta: float) -> bool:
        """현재 선택 영역 또는 커서 위치 태그의 가중치를 조절합니다(단일 Ctrl+Z 복원 지원)."""
        if self.isReadOnly():
            return False
        text = self.toPlainText()
        cursor = self.textCursor()
        py_start = _utf16_offset_to_py(text, cursor.selectionStart())
        py_end = _utf16_offset_to_py(text, cursor.selectionEnd())
        new_text, new_start, new_end = adjust_prompt_weight(text, py_start, py_end, delta)
        if new_text == text:
            return False
        # 변경된 구간만 최소 치환해 스크롤 위치와 Ctrl+Z 단일 Undo 블록을 깔끔하게 유지합니다.
        prefix = 0
        limit = min(len(text), len(new_text))
        while prefix < limit and text[prefix] == new_text[prefix]:
            prefix += 1
        old_tail = len(text)
        new_tail = len(new_text)
        while old_tail > prefix and new_tail > prefix and text[old_tail - 1] == new_text[new_tail - 1]:
            old_tail -= 1
            new_tail -= 1
        u_start = _py_offset_to_utf16(text, prefix)
        u_end = _py_offset_to_utf16(text, old_tail)
        edit = self.textCursor()
        edit.beginEditBlock()
        edit.setPosition(u_start)
        edit.setPosition(u_end, QTextCursor.MoveMode.KeepAnchor)
        edit.insertText(new_text[prefix:new_tail])
        edit.endEditBlock()
        sel = self.textCursor()
        sel.setPosition(_py_offset_to_utf16(new_text, new_start))
        sel.setPosition(_py_offset_to_utf16(new_text, new_end), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(sel)
        return True

    def keyPressEvent(self, event):
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if not self.isReadOnly() and mods == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Up:
                self.adjust_weight(0.1)
                event.accept()
                return
            if event.key() == Qt.Key.Key_Down:
                self.adjust_weight(-0.1)
                event.accept()
                return
        super().keyPressEvent(event)
