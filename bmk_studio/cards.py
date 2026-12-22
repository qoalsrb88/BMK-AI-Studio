"""Shared card painting for image grids: rounded hover/selection, two-line captions, badges."""
from PySide6.QtCore import Qt, QRect, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath
from PySide6.QtWidgets import QStyle
from .appearance import tokens

TEXT_LINES = 2
PAD = 8


def caption_height(metrics):
    """Vertical space reserved under the thumbnail for the file name."""
    return metrics.lineSpacing() * TEXT_LINES + 12


SEPARATORS = '_-. ·'


def wrap_lines(metrics, text, width):
    """Split `text` into at most two lines for `width`, preferring a break after _ - . or space; the second line is middle-elided."""
    if metrics.horizontalAdvance(text) <= width: return [text]
    cut = len(text)
    while cut > 1 and metrics.horizontalAdvance(text[:cut]) > width: cut = max(1, int(cut * 0.85)) if cut > 8 else cut - 1
    while cut < len(text) and metrics.horizontalAdvance(text[:cut + 1]) <= width: cut += 1
    # Break at the earliest separator in the second half so the two lines stay balanced ("SkinMaskTest_" / "00001_.png").
    for position in range(cut // 2, cut):
        if text[position] in SEPARATORS: cut = position + 1; break
    return [text[:cut], metrics.elidedText(text[cut:], Qt.TextElideMode.ElideMiddle, width)]


def paint_card(painter, option, rect, draw_content, title, badge=None, current=False, secondary_badge=None):
    """Draw one card: `draw_content(painter, content_rect)` paints the thumbnail area; the caption is laid out from the bottom."""
    t = tokens()
    selected = bool(option.state & QStyle.StateFlag.State_Selected); hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
    painter.save(); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if selected or hover or current:
        path = QPainterPath(); path.addRoundedRect(QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
        painter.fillPath(path, QColor(t['selected'] if selected else t['surface2']))
        if selected:
            painter.setPen(QPen(QColor(t['accent']), 2)); painter.drawPath(path)
        elif current:
            # 현재 열려 있는 이미지는 파란 선택 프레임 대신 중립 테두리로 구분해 다중 선택 착시를 막습니다.
            painter.setPen(QPen(QColor(t['border']), 1.2)); painter.drawPath(path)
    metrics = option.fontMetrics; text_height = caption_height(metrics); spacing = metrics.lineSpacing()
    content = rect.adjusted(PAD + 2, PAD, -PAD - 2, -text_height)
    draw_content(painter, content)
    painter.setFont(option.font); painter.setPen(QColor(t['fg']))
    lines = wrap_lines(metrics, title, rect.width() - 2 * PAD)
    y = rect.bottom() - text_height + (text_height - len(lines) * spacing) // 2
    for line in lines:
        painter.drawText(QRect(rect.left() + PAD, y, rect.width() - 2 * PAD, spacing), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line); y += spacing
    if badge:
        width = metrics.horizontalAdvance(badge) + 12; box = QRectF(content.left(), content.top(), width, 20)
        pill = QPainterPath(); pill.addRoundedRect(box, 10, 10); painter.fillPath(pill, QColor(t['accent']))
        painter.setPen(QColor(t['on_accent'])); painter.drawText(box, Qt.AlignmentFlag.AlignCenter, badge)
    secondary_right = content.left()
    if secondary_badge:
        width = max(22, metrics.horizontalAdvance(secondary_badge) + 12)
        box = QRectF(content.left(), max(content.top(), content.bottom() - 20), width, 20)
        pill = QPainterPath(); pill.addRoundedRect(box, 10, 10); painter.fillPath(pill, QColor('#b45309'))
        painter.setPen(QColor('#ffffff')); painter.drawText(box, Qt.AlignmentFlag.AlignCenter, secondary_badge)
        secondary_right = box.right() + 4
    if current:
        open_label = '열림'
        width = max(30, metrics.horizontalAdvance(open_label) + 10)
        left = content.right() - width
        if left >= secondary_right and content.height() >= 24:
            box = QRectF(left, max(content.top(), content.bottom() - 18), width, 18)
            pill = QPainterPath(); pill.addRoundedRect(box, 9, 9); painter.fillPath(pill, QColor('#0f766e'))
            painter.setPen(QColor('#ffffff')); painter.drawText(box, Qt.AlignmentFlag.AlignCenter, open_label)
    painter.restore()
