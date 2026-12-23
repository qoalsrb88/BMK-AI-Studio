"""태깅 탭 전용 모던 컴포넌트 — SemanticTagChip(카테고리 컬러 칩 + 신뢰도 + ×) & RichPromptPreview(시맨틱 컬러 복사 박스)."""
from __future__ import annotations

import html
from typing import Callable, Optional

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QWidget,
)

from ..appearance import font_size, tokens
from .tokens import rgba


class SemanticTagChip(QFrame):
    """좌측 3px 카테고리 컬러 바 + 틴트 배경 + 태그명 + 신뢰도(%) + 원클릭 × 영구제외 버튼 칩."""

    hovered = Signal(str)
    unhovered = Signal()

    def __init__(
        self,
        display_text: str,
        *,
        accent_color: str,
        score_pct: Optional[int] = None,
        active: bool = True,
        override: bool = False,
        tooltip: str = '',
        hover_text: str = '',
        on_toggle: Optional[Callable[[], None]] = None,
        on_ban: Optional[Callable[[], None]] = None,
        on_context_menu: Optional[Callable[[QWidget, object], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._accent = accent_color
        self._active = active
        self._override = override
        self._hover_text = hover_text
        self._on_toggle = on_toggle
        self._on_context_menu = on_context_menu

        self.setObjectName('semanticTagChip')
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 5 if on_ban else 8, 3)
        lay.setSpacing(5)

        self.text_label = QLabel(display_text)
        self.text_label.setTextFormat(Qt.TextFormat.PlainText)
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.text_label)

        self.score_label: Optional[QLabel] = None
        if score_pct is not None:
            self.score_label = QLabel(f'{score_pct}%')
            self.score_label.setProperty('role', 'micro')
            self.score_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lay.addWidget(self.score_label)

        self.ban_btn: Optional[QPushButton] = None
        if on_ban is not None:
            self.ban_btn = QPushButton('×')
            self.ban_btn.setFixedSize(16, 16)
            self.ban_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.ban_btn.setToolTip('영구 제외 목록에 추가')
            self.ban_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.ban_btn.clicked.connect(lambda _checked=False: on_ban())
            lay.addWidget(self.ban_btn)

        if on_context_menu is not None:
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(lambda pos: on_context_menu(self, pos))

        self._apply_style()

    def _apply_style(self) -> None:
        t = tokens()
        is_dark = bool(t.get('is_dark', False))
        c = self._accent
        bg_alpha = 0.13 if is_dark else 0.09
        hover_alpha = 0.23 if is_dark else 0.16
        border_alpha = 0.32 if is_dark else 0.34
        hover_border = 0.62 if is_dark else 0.58

        fs_chip = max(12, font_size() - 1)
        fs_score = max(12, font_size() - 2)
        fs_ban = font_size()

        if not self._active:
            self.setStyleSheet(
                f"QFrame#semanticTagChip {{"
                f"  background: transparent;"
                f"  border: 1px dashed {t['border']};"
                f"  border-left: 3px solid {rgba(c, 0.38)};"
                f"  border-radius: 7px;"
                f"}}"
                f"QFrame#semanticTagChip:hover {{"
                f"  border-color: {rgba(c, 0.55)};"
                f"}}"
            )
            self.text_label.setStyleSheet(
                f"color: {t['muted']}; font-size: {fs_chip}px; text-decoration: line-through; background: transparent;"
            )
        else:
            border_style = 'dashed' if self._override else 'solid'
            self.setStyleSheet(
                f"QFrame#semanticTagChip {{"
                f"  background: {rgba(c, bg_alpha)};"
                f"  border: 1px {border_style} {rgba(c, border_alpha)};"
                f"  border-left: 3px solid {c};"
                f"  border-radius: 7px;"
                f"}}"
                f"QFrame#semanticTagChip:hover {{"
                f"  background: {rgba(c, hover_alpha)};"
                f"  border: 1px {border_style} {rgba(c, hover_border)};"
                f"  border-left: 3px solid {c};"
                f"}}"
            )
            self.text_label.setStyleSheet(
                f"color: {t['fg']}; font-size: {fs_chip}px; font-weight: 500; background: transparent;"
            )

        if self.score_label is not None:
            self.score_label.setStyleSheet(f"color: {t['muted']}; font-size: {fs_score}px; background: transparent;")

        if self.ban_btn is not None:
            self.ban_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 0; color: {t['muted']}; font-size: {fs_ban}px; padding: 0; min-height: 0; }}"
                f"QPushButton:hover {{ color: {t['danger']}; background: transparent; }}"
            )

    def enterEvent(self, event) -> None:
        if self._hover_text:
            self.hovered.emit(self._hover_text)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_text:
            self.unhovered.emit()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_toggle is not None:
            self._on_toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class RichPromptPreview(QTextEdit):
    """카테고리별 시맨틱 컬러 세그먼트를 렌더하는 읽기 전용 복사 프롬프트 미리보기.

    `toPlainText()`가 복사 문자열과 정확히 일치하도록 plain 텍스트를 보존합니다.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setProperty('well', True)
        self.setAcceptRichText(True)
        self.setFixedHeight(108)
        self.setPlaceholderText('추출된 태그와 VLM 보강 텍스트가 여기에 실시간으로 조합됩니다.')
        self._plain_text = ''

    def set_colored_segments(self, segments: list[tuple[str, str, bool]], full_plain_text: str) -> None:
        """segments: [(text, hex_color, is_newline_after), ...]."""
        self._plain_text = full_plain_text or ''
        if not self._plain_text:
            self.clear()
            return
        t = tokens()
        is_dark = bool(t.get('is_dark', False))
        bg_alpha = 0.17 if is_dark else 0.11
        fg = t['fg']
        parts: list[str] = []
        current_line: list[str] = []

        def flush_line():
            if current_line:
                parts.append(
                    f"<div style='margin:0 0 4px 0; line-height:1.45;'>{''.join(current_line)}</div>"
                )
                current_line.clear()

        for text, color, break_after in segments:
            if not text:
                continue
            bg = rgba(color, bg_alpha) if color else ''
            lines = text.split('\n')
            for line_idx, piece in enumerate(lines):
                if piece:
                    escaped = html.escape(piece)
                    if color:
                        current_line.append(
                            f"<span style='background-color:{bg}; color:{fg};'>{escaped}</span>"
                        )
                    else:
                        current_line.append(f"<span style='color:{fg};'>{escaped}</span>")
                if line_idx < len(lines) - 1:
                    flush_line()
            if break_after:
                flush_line()
        flush_line()
        self.setHtml(''.join(parts))

    def toPlainText(self) -> str:
        # 저장된 정확한 조합 텍스트가 있으면 반환(기존 회귀 테스트 및 복사 일관성 보장)
        if self._plain_text:
            return self._plain_text
        return super().toPlainText()
