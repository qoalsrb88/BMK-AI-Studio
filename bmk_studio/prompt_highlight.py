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
LORA_TAG = re.compile(r'<lora:[^>\r\n]+>', re.IGNORECASE)
EMPHASIS = re.compile(r'[{}\[\]()]')

_A1111_WRAPPED = re.compile(r'^\((.+):\s*(-?\d+(?:\.\d+)?)\)$', re.DOTALL)
_NAI_OPEN = re.compile(r'(?<![\w.])([+-]?(?:\d+(?:\.\d+)?|\.\d+))::')
_NAI_WRAPPED = re.compile(r'^([+-]?(?:\d+(?:\.\d+)?|\.\d+))::(.+)::$', re.DOTALL)
_OUTER_A1111_TAIL = re.compile(r'^:\s*(-?\d+(?:\.\d+)?)\)')
_OUTER_NAI_HEAD = re.compile(r'(?<![\w.])([+-]?(?:\d+(?:\.\d+)?|\.\d+))::$')
_BRACKET_PAIRS = {'(': ')', '[': ']', '{': '}'}
_CLOSING_BRACKETS = {')': '(', ']': '[', '}': '{'}

_instances = weakref.WeakSet()


def _format_weight(value: float) -> str:
    rounded = round(float(value), 2)
    if abs(rounded) < 1e-9:
        return '0'
    text = f'{rounded:.2f}'.rstrip('0').rstrip('.')
    return text or '0'


def _is_escaped(text: str, idx: int) -> bool:
    slashes = 0
    j = idx - 1
    while j >= 0 and text[j] == '\\':
        slashes += 1
        j -= 1
    return (slashes % 2) == 1


def _iter_nai_groups(text: str):
    """NovelAI 가중치 블록 (start, end) 구간을 순회합니다(본문 끝 숫자와 닫는 :: 구분)."""
    i = 0
    n = len(text)
    while i < n:
        m = _NAI_OPEN.search(text, i)
        if not m:
            break
        close_idx = text.find('::', m.end())
        if close_idx < 0:
            break
        yield m.start(), close_idx + 2
        i = close_idx + 2


def _is_single_a1111_group(core: str) -> bool:
    if not _A1111_WRAPPED.match(core) or _is_escaped(core, len(core) - 1):
        return False
    depth = 0
    for i, ch in enumerate(core):
        if ch in '()' and _is_escaped(core, i):
            continue
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0 and i != len(core) - 1:
                return False
            if depth < 0:
                return False
    return depth == 0


def _is_single_nai_group(core: str) -> bool:
    if not _NAI_WRAPPED.match(core):
        return False
    groups = list(_iter_nai_groups(core))
    return len(groups) == 1 and groups[0] == (0, len(core))


def _has_balanced_syntax(segment: str) -> bool:
    stack = []
    for i, ch in enumerate(segment):
        if ch in '()[]{}' and _is_escaped(segment, i):
            continue
        if ch in _BRACKET_PAIRS:
            stack.append(ch)
        elif ch in _CLOSING_BRACKETS:
            if not stack or stack[-1] != _CLOSING_BRACKETS[ch]:
                return False
            stack.pop()
    if stack:
        return False
    # 완전한 NovelAI 블록 구간을 제외한 영역에 닫히지 않은/남은 :: 기호가 없어야 합니다.
    pos = 0
    for s, e in _iter_nai_groups(segment):
        if '::' in segment[pos:s]:
            return False
        pos = e
    return '::' not in segment[pos:]


def _find_enclosing_weight_group(text: str, pos: int):
    """커서 위치를 감싸는 가장 안쪽 A1111 `(inner:w)` 또는 NAI `w::inner::` 범위를 반환합니다."""
    candidates = []
    paren_stack = []
    for i, ch in enumerate(text):
        if ch in '()' and _is_escaped(text, i):
            continue
        if ch == '(':
            paren_stack.append(i)
        elif ch == ')' and paren_stack:
            s = paren_stack.pop()
            e = i + 1
            if s <= pos <= e and _A1111_WRAPPED.match(text[s:e]):
                candidates.append((s, e))
    for s, e in _iter_nai_groups(text):
        if s <= pos <= e:
            candidates.append((s, e))
    if not candidates:
        return None
    return min(candidates, key=lambda pair: (pair[1] - pair[0], -pair[0]))


def _find_cursor_tag_span(text: str, pos: int):
    """커서가 속한 줄에서 괄호·NAI 그룹 바깥의 쉼표 경계로 토큰 범위를 찾습니다."""
    n = len(text)
    line_start = text.rfind('\n', 0, pos) + 1
    nl = text.find('\n', pos)
    line_end = n if nl < 0 else nl
    if line_end > line_start and text[line_end - 1] == '\r':
        line_end -= 1
    line = text[line_start:line_end]
    if COMMENT.match(line):
        return None
    nai_spans = dict(_iter_nai_groups(line))
    splits = [0]
    bracket_depth = 0
    i = 0
    L = len(line)
    while i < L:
        if i in nai_spans:
            i = nai_spans[i]
            continue
        ch = line[i]
        if ch in '()[]{}' and _is_escaped(line, i):
            i += 1
            continue
        if ch in _BRACKET_PAIRS:
            bracket_depth += 1
        elif ch in _CLOSING_BRACKETS:
            bracket_depth = max(0, bracket_depth - 1)
        elif ch == ',' and bracket_depth == 0:
            splits.append(i)
            splits.append(i + 1)
        i += 1
    splits.append(L)
    rel = pos - line_start
    for idx in range(0, len(splits), 2):
        seg_s, seg_e = splits[idx], splits[idx + 1]
        if seg_s <= rel <= seg_e:
            a = line_start + seg_s
            b = line_start + seg_e
            while a < b and text[a] in ' \t':
                a += 1
            while b > a and text[b - 1] in ' \t':
                b -= 1
            return (a, b) if a < b else None
    return None


def _adjust_core_segment(core: str, delta: float):
    """앞뒤 공백이 제거된 핵심 구간에 가중치 증감을 적용합니다(불균형 문법 시 None)."""
    if _is_single_a1111_group(core):
        m_a1111 = _A1111_WRAPPED.match(core)
        inner, cur = m_a1111.group(1), float(m_a1111.group(2))
        new_val = round(cur + delta, 2)
        return inner if abs(new_val - 1.0) < 1e-6 else f'({inner}:{_format_weight(new_val)})'
    if _is_single_nai_group(core):
        m_nai = _NAI_WRAPPED.match(core)
        cur, inner = float(m_nai.group(1)), m_nai.group(2)
        new_val = round(cur + delta, 2)
        return inner if abs(new_val - 1.0) < 1e-6 else f'{_format_weight(new_val)}::{inner}::'
    if not _has_balanced_syntax(core):
        return None
    new_val = round(1.0 + delta, 2)
    return core if abs(new_val - 1.0) < 1e-6 else f'({core}:{_format_weight(new_val)})'


def adjust_prompt_weight(text: str, sel_start: int, sel_end: int, delta: float = 0.1):
    """선택 영역 또는 커서가 위치한 태그의 가중치를 증감하고 (새 텍스트, 새 선택 시작, 새 선택 끝)을 반환합니다."""
    n = len(text)
    start = max(0, min(n, int(sel_start)))
    end = max(start, min(n, int(sel_end)))

    # 주석 줄(// ...)에 커서가 있거나 선택 전체가 주석 줄이면 수정하지 않습니다.
    line_start = text.rfind('\n', 0, start) + 1
    nl = text.find('\n', end)
    line_end = n if nl < 0 else nl
    selected_lines = text[line_start:line_end].splitlines()
    if selected_lines and all((not ln.strip()) or COMMENT.match(ln) for ln in selected_lines):
        return text, sel_start, sel_end

    # 다중 줄 선택에 주석 줄과 비주석 줄이 섞여 있으면 주석 줄을 원형 유지하고 비주석 줄만 안전 변환합니다.
    if start < end and '\n' in text[start:end] and any(COMMENT.match(ln) for ln in selected_lines):
        # 앞쪽/뒤쪽의 순수 주석·빈 줄은 선택 범위 밖으로 밀어내 단순 1개 비주석 구간이면 일반 경로로 처리합니다.
        pieces = text[start:end].splitlines(keepends=True)
        head_skip = 0
        while pieces and (not pieces[0].strip() or COMMENT.match(pieces[0])):
            head_skip += len(pieces.pop(0))
        tail_skip = 0
        while pieces and (not pieces[-1].strip() or COMMENT.match(pieces[-1])):
            tail_skip += len(pieces.pop())
        if not pieces:
            return text, sel_start, sel_end
        trimmed_start = start + head_skip
        trimmed_end = end - tail_skip
        # 중간에 여전히 주석 줄이 섞여 있으면 줄 단위로 비주석 줄만 치환합니다.
        if any(COMMENT.match(ln) for ln in pieces):
            rebuilt = []
            changed = False
            for ln in pieces:
                body = ln.rstrip('\r\n')
                eol = ln[len(body):]
                if not body.strip() or COMMENT.match(body):
                    rebuilt.append(ln)
                    continue
                lead = body[:len(body) - len(body.lstrip(' \t'))]
                trail = body[len(body.rstrip(' \t')):]
                inner = body[len(lead):len(body) - len(trail)] if trail else body[len(lead):]
                rep = _adjust_core_segment(inner, delta)
                if rep is not None and rep != inner:
                    rebuilt.append(lead + rep + trail + eol)
                    changed = True
                else:
                    rebuilt.append(ln)
            if not changed:
                return text, sel_start, sel_end
            out_seg = ''.join(rebuilt)
            new_text = text[:trimmed_start] + out_seg + text[trimmed_end:]
            return new_text, trimmed_start, trimmed_start + len(out_seg)
        start, end = trimmed_start, trimmed_end

    from_enclosing_group = False
    if start == end:
        group = _find_enclosing_weight_group(text, start)
        if group is not None:
            start, end = group
            from_enclosing_group = True
        else:
            span = _find_cursor_tag_span(text, start)
            if span is None:
                return text, sel_start, sel_end
            start, end = span

    if start >= end:
        return text, sel_start, sel_end

    # 사용자가 내부 텍스트만 선택했을 때 바깥이 "(inner:1.2)" 또는 "1.2::inner::"이면 전체 래퍼로 확장합니다.
    # 커서 자동 탐색으로 이미 가장 안쪽 그룹을 찾은 경우(예: ((cat:1.2):1.4))는 바깥 그룹으로 재확장하지 않습니다.
    if not from_enclosing_group:
        if start > 0 and text[start - 1] == '(' and not _is_escaped(text, start - 1):
            m_tail = _OUTER_A1111_TAIL.match(text[end:])
            if m_tail:
                cand_s, cand_e = start - 1, end + m_tail.end()
                if _is_single_a1111_group(text[cand_s:cand_e]):
                    start, end = cand_s, cand_e
        elif text[end:end + 2] == '::':
            m_head = _OUTER_NAI_HEAD.search(text[:start])
            if m_head:
                cand_s, cand_e = m_head.start(), end + 2
                if _is_single_nai_group(text[cand_s:cand_e]):
                    start, end = cand_s, cand_e

    segment = text[start:end]
    stripped = segment.strip()
    if not stripped:
        return text, sel_start, sel_end

    # 앞뒤 공백은 유지한 채 핵심 토큰만 가중치 변환합니다.
    lead_ws = segment[:len(segment) - len(segment.lstrip(' \t\r\n'))]
    trail_ws = segment[len(segment.rstrip(' \t\r\n')):]
    core = segment[len(lead_ws):len(segment) - len(trail_ws)] if trail_ws else segment[len(lead_ws):]
    start += len(lead_ws)
    end -= len(trail_ws)

    replacement = _adjust_core_segment(core, delta)
    if replacement is None:
        return text, sel_start, sel_end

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
        is_dark = bool(t.get('is_dark', False))
        if COMMENT.match(text):
            comment = QTextCharFormat()
            comment.setForeground(QColor('#7f92ad' if is_dark else '#64748b'))
            comment.setFontItalic(True)
            self.setFormat(0, len(text), comment)
            return
        # 3종 테마(Midnight Slate / Graphite / Crisp Light) well 배경 대비 WCAG AA+ 구문 색상
        marks = QTextCharFormat()
        marks.setForeground(QColor('#fbbf24' if is_dark else '#b45309'))
        for match in EMPHASIS.finditer(text):
            self.setFormat(match.start(), 1, marks)

        nai_fmt = QTextCharFormat()
        nai_fmt.setForeground(QColor('#60a5fa' if is_dark else '#1d4ed8'))
        nai_fmt.setFontWeight(QFont.Weight.Bold)
        for match in NAI_WEIGHT.finditer(text):
            self.setFormat(match.start(), match.end() - match.start(), nai_fmt)

        a1111_fmt = QTextCharFormat()
        a1111_fmt.setForeground(QColor('#c084fc' if is_dark else '#6d28d9'))
        a1111_fmt.setFontWeight(QFont.Weight.Bold)
        for match in A1111_WEIGHT.finditer(text):
            self.setFormat(match.start(), match.end() - match.start(), a1111_fmt)

        lora_fmt = QTextCharFormat()
        lora_fmt.setForeground(QColor('#34d399' if is_dark else '#047857'))
        lora_fmt.setFontWeight(QFont.Weight.Bold)
        for match in LORA_TAG.finditer(text):
            self.setFormat(match.start(), match.end() - match.start(), lora_fmt)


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
        super().__init__(*args)
        self.setProperty('well', True)
        attach(self.document())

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
