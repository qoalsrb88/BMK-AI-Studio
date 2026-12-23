"""Shared card painting for image grids: rounded hover/selection, two-line captions, badges."""
from PySide6.QtCore import Qt, QRect, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QFont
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
    selected = bool(option.state & QStyle.StateFlag.State_Selected)
    hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
    is_dark = bool(t.get('is_dark', False))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    if selected or hover or current:
        card_path = QPainterPath()
        card_path.addRoundedRect(QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5), 10, 10)
        if selected:
            tint = QColor(t['accent'])
            tint.setAlpha(44 if is_dark else 30)
            painter.fillPath(card_path, tint)
            painter.setPen(QPen(QColor(t['accent']), 2.0))
            painter.drawPath(card_path)
        elif current:
            # 현재 열려 있는 이미지는 파란 선택 프레임 대신 중립 테두리로 구분해 다중 선택 착시를 막습니다.
            painter.fillPath(card_path, QColor(t['surface2']))
            painter.setPen(QPen(QColor(t.get('border_strong', t['border'])), 1.4))
            painter.drawPath(card_path)
        else:
            painter.fillPath(card_path, QColor(t['surface2']))
            painter.setPen(QPen(QColor(t['border']), 1.0))
            painter.drawPath(card_path)

    metrics = option.fontMetrics
    text_height = caption_height(metrics)
    spacing = metrics.lineSpacing()
    content = rect.adjusted(PAD + 2, PAD, -PAD - 2, -text_height)

    # 썸네일 영역에 둥근 클리핑(radius=8px) + 미세 매트 프레임을 적용해 흰 배경 일러스트도 깔끔히 안착합니다.
    if content.width() > 8 and content.height() > 8:
        mat_rect = QRectF(content)
        mat_path = QPainterPath()
        mat_path.addRoundedRect(mat_rect, 8, 8)
        painter.fillPath(mat_path, QColor(t.get('thumb_mat', t.get('well', t['bg']))))
        painter.save()
        painter.setClipPath(mat_path)
        draw_content(painter, content)
        painter.restore()
        mat_border = QColor(t['border'])
        mat_border.setAlpha(150 if is_dark else 185)
        painter.setPen(QPen(mat_border, 1.0))
        painter.drawPath(mat_path)
    else:
        draw_content(painter, content)

    caption_font = QFont(option.font)
    caption_font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    caption_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    painter.setFont(caption_font)
    painter.setPen(QColor(t['fg']))
    lines = wrap_lines(metrics, title, rect.width() - 2 * PAD)
    y = rect.bottom() - text_height + (text_height - len(lines) * spacing) // 2
    for line in lines:
        painter.drawText(
            QRect(rect.left() + PAD, y, rect.width() - 2 * PAD, spacing),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            line,
        )
        y += spacing

    # 배지: 반투명 다크 백드롭 + 선명한 대비 텍스트 (밝은/어두운 썸네일 모두에서 판독성 유지)
    badge_font = QFont(caption_font)
    if badge_font.pixelSize() > 0:
        badge_font.setPixelSize(max(11, badge_font.pixelSize() - 2))
    elif badge_font.pointSizeF() > 0:
        badge_font.setPointSizeF(max(8.5, badge_font.pointSizeF() - 1.0))
    badge_font.setBold(True)
    painter.setFont(badge_font)
    inset = 5

    if badge and content.width() >= 28 and content.height() >= 24:
        b_metrics = painter.fontMetrics()
        width = b_metrics.horizontalAdvance(badge) + 12
        box = QRectF(content.left() + inset, content.top() + inset, min(width, max(24, content.width() - inset * 2)), 20)
        pill = QPainterPath()
        pill.addRoundedRect(box, 10, 10)
        if badge.startswith('★'):
            painter.fillPath(pill, QColor(15, 23, 42, 208))
            painter.setPen(QPen(QColor(251, 191, 36, 150), 1.0))
            painter.drawPath(pill)
            painter.setPen(QColor('#fbbf24'))
        else:
            painter.fillPath(pill, QColor(15, 23, 42, 205))
            painter.setPen(QPen(QColor(t['accent']), 1.0))
            painter.drawPath(pill)
            painter.setPen(QColor('#f8fafc'))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, badge)

    secondary_right = content.left() + inset
    if secondary_badge and content.width() >= 28 and content.height() >= 24:
        b_metrics = painter.fontMetrics()
        width = max(22, b_metrics.horizontalAdvance(secondary_badge) + 12)
        box = QRectF(content.left() + inset, max(content.top() + inset, content.bottom() - 20 - inset), width, 20)
        pill = QPainterPath()
        pill.addRoundedRect(box, 10, 10)
        painter.fillPath(pill, QColor(180, 83, 9, 224))
        painter.setPen(QPen(QColor(253, 224, 71, 140), 1.0))
        painter.drawPath(pill)
        painter.setPen(QColor('#ffffff'))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, secondary_badge)
        secondary_right = box.right() + 4

    if current and content.height() >= 26:
        open_label = '열림'
        b_metrics = painter.fontMetrics()
        dot_space = 9
        width = max(38, b_metrics.horizontalAdvance(open_label) + 12 + dot_space)
        left = content.right() - inset - width
        if left >= secondary_right:
            box = QRectF(left, max(content.top() + inset, content.bottom() - 19 - inset), width, 19)
            pill = QPainterPath()
            pill.addRoundedRect(box, 9.5, 9.5)
            # 기존 회귀 계약(#0f766e 틸 배지)을 유지하면서 인디케이터 도트를 결합합니다.
            painter.fillPath(pill, QColor('#0f766e'))
            painter.setPen(QPen(QColor(94, 234, 212, 165), 1.0))
            painter.drawPath(pill)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#5eead4'))
            dot_r = 2.8
            painter.drawEllipse(QRectF(box.left() + 6.5, box.center().y() - dot_r, dot_r * 2, dot_r * 2))
            painter.setPen(QColor('#ffffff'))
            text_box = QRectF(box.left() + 13, box.top(), box.width() - 16, box.height())
            painter.drawText(text_box, Qt.AlignmentFlag.AlignCenter, open_label)

    painter.restore()
