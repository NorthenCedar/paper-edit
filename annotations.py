"""Lightweight PDF vector annotations (highlight, box, arrow, check, cross, circle)
and true physical PDF redaction (destroying underlying text and raster image pixels)."""
import math
import pymupdf as pdf
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPen, QBrush, QPolygonF

MARKUP_TOOLS = (
    ('highlight', '荧光高亮', '拖动覆盖文字添加半透明荧光高亮'),
    ('rect', '矩形框注', '拖动绘制矢量矩形框标出重点'),
    ('arrow', '箭头指引', '从起点拖到目标位置绘制矢量箭头'),
    ('check', '打勾 ✓', '单击勾选表单方框，或拖出指定大小的勾号'),
    ('cross', '叉号 ✗', '单击或拖出指定大小的叉号'),
    ('circle', '圆圈 ○', '单击或拖出椭圆/圆圈标出选项'),
)

MARKUP_COLORS = (
    ('荧光黄', 0xf7d83b),
    ('朱砂红', 0xd93829),
    ('北杉绿', 0x266b3b),
    ('湖水蓝', 0x1f6fd6),
    ('炭墨黑', 0x1e2521),
)


def _rgb(c):
    return (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)


def _stamp_rect(start, end, page_rect, default_size=16.0):
    """Build a target rect from click/drag: small drag becomes a crisp square centered at click."""
    x0, y0 = start
    x1, y1 = end
    if math.hypot(x1 - x0, y1 - y0) < 6.0:
        half = default_size * 0.5
        r = pdf.Rect(x0 - half, y0 - half, x0 + half, y0 + half)
    else:
        r = pdf.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    return r & page_rect


def _arrow_head_pts(start, end, stroke_w):
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return None
    ux, uy = dx / length, dy / length
    vx, vy = -uy, ux
    head_len = min(length * 0.45, max(8.0, stroke_w * 4.2))
    head_w = head_len * 0.52
    tip = (end[0], end[1])
    base_x, base_y = end[0] - ux * head_len, end[1] - uy * head_len
    left = (base_x + vx * head_w, base_y + vy * head_w)
    right = (base_x - vx * head_w, base_y - vy * head_w)
    return tip, left, right, (base_x, base_y)


def apply_annotation(raw, page_index, tool, start, end, color=0xd93829, stroke_width=2.0):
    """Commit one crisp vector annotation/checkmark onto the PDF copy and return new raw bytes."""
    with pdf.open(stream=raw, filetype='pdf') as doc:
        page = doc[page_index]
        pr = page.rect
        rgb = _rgb(int(color))
        sw = max(0.8, min(10.0, float(stroke_width)))
        shape = page.new_shape()

        if tool == 'highlight':
            r = pdf.Rect(min(start[0], end[0]), min(start[1], end[1]),
                         max(start[0], end[0]), max(start[1], end[1])) & pr
            if r.width < 3 or r.height < 3:
                raise ValueError('请拖出要高亮的区域。')
            shape.draw_rect(r)
            shape.finish(color=None, fill=rgb, fill_opacity=0.34)

        elif tool == 'rect':
            r = pdf.Rect(min(start[0], end[0]), min(start[1], end[1]),
                         max(start[0], end[0]), max(start[1], end[1])) & pr
            if r.width < 3 or r.height < 3:
                raise ValueError('请拖出矩形框的范围。')
            shape.draw_rect(r)
            shape.finish(color=rgb, fill=None, width=sw, lineJoin=1)

        elif tool == 'arrow':
            if math.hypot(end[0] - start[0], end[1] - start[1]) < 6.0:
                raise ValueError('请按住拖动以绘制箭头方向。')
            head = _arrow_head_pts(start, end, sw)
            if not head:
                raise ValueError('箭头长度太短。')
            tip, left, right, base = head
            shape.draw_line(pdf.Point(*start), pdf.Point(*base))
            shape.finish(color=rgb, width=sw, lineCap=1, closePath=False)
            shape.draw_polyline([pdf.Point(*tip), pdf.Point(*left), pdf.Point(*right)])
            shape.finish(color=rgb, fill=rgb, closePath=True, width=0.5, lineJoin=1)

        elif tool == 'check':
            r = _stamp_rect(start, end, pr, default_size=16.0)
            if r.is_empty:
                raise ValueError('选区无效。')
            p1 = pdf.Point(r.x0 + r.width * 0.14, r.y0 + r.height * 0.54)
            p2 = pdf.Point(r.x0 + r.width * 0.40, r.y0 + r.height * 0.82)
            p3 = pdf.Point(r.x0 + r.width * 0.88, r.y0 + r.height * 0.18)
            w_eff = max(sw, min(4.5, min(r.width, r.height) * 0.14))
            shape.draw_polyline([p1, p2, p3])
            shape.finish(color=rgb, fill=None, width=w_eff, lineCap=1, lineJoin=1, closePath=False)

        elif tool == 'cross':
            r = _stamp_rect(start, end, pr, default_size=15.0)
            if r.is_empty:
                raise ValueError('选区无效。')
            pad_x, pad_y = r.width * 0.18, r.height * 0.18
            w_eff = max(sw, min(4.5, min(r.width, r.height) * 0.14))
            shape.draw_line(pdf.Point(r.x0 + pad_x, r.y0 + pad_y), pdf.Point(r.x1 - pad_x, r.y1 - pad_y))
            shape.draw_line(pdf.Point(r.x1 - pad_x, r.y0 + pad_y), pdf.Point(r.x0 + pad_x, r.y1 - pad_y))
            shape.finish(color=rgb, fill=None, width=w_eff, lineCap=1, closePath=False)

        elif tool == 'circle':
            r = _stamp_rect(start, end, pr, default_size=22.0)
            if r.is_empty:
                raise ValueError('选区无效。')
            shape.draw_oval(r)
            shape.finish(color=rgb, fill=None, width=sw)

        else:
            raise ValueError(f'未知标注工具：{tool}')

        shape.commit(overlay=True)
        return doc.tobytes()


def paint_preview(painter, z, tool, start, end, color, stroke_width):
    """Paint crisp live preview on Paper while user is dragging an annotation."""
    painter.save()
    painter.setRenderHint(painter.RenderHint.Antialiasing)
    col = QColor(f'#{int(color):06x}')
    sw = max(1.0, float(stroke_width) * z)

    if tool == 'highlight':
        r = QRectF(min(start[0], end[0]) * z, min(start[1], end[1]) * z,
                   abs(end[0] - start[0]) * z, abs(end[1] - start[1]) * z)
        fill = QColor(col); fill.setAlpha(90)
        painter.setPen(QPen(col, 1.0, Qt.DashLine))
        painter.setBrush(QBrush(fill))
        painter.drawRect(r)

    elif tool == 'rect':
        r = QRectF(min(start[0], end[0]) * z, min(start[1], end[1]) * z,
                   abs(end[0] - start[0]) * z, abs(end[1] - start[1]) * z)
        painter.setPen(QPen(col, sw, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(r)

    elif tool == 'arrow':
        head = _arrow_head_pts(start, end, float(stroke_width))
        if head:
            tip, left, right, base = head
            painter.setPen(QPen(col, sw, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLine(QPointF(start[0] * z, start[1] * z), QPointF(base[0] * z, base[1] * z))
            painter.setBrush(QBrush(col))
            painter.drawPolygon(QPolygonF([
                QPointF(tip[0] * z, tip[1] * z),
                QPointF(left[0] * z, left[1] * z),
                QPointF(right[0] * z, right[1] * z),
            ]))

    elif tool in ('check', 'cross', 'circle'):
        x0, y0 = start; x1, y1 = end
        if math.hypot(x1 - x0, y1 - y0) < 6.0:
            half = (22.0 if tool == 'circle' else 16.0) * 0.5
            r = QRectF((x0 - half) * z, (y0 - half) * z, half * 2 * z, half * 2 * z)
        else:
            r = QRectF(min(x0, x1) * z, min(y0, y1) * z, abs(x1 - x0) * z, abs(y1 - y0) * z)
        painter.setPen(QPen(col, max(sw, min(4.5 * z, min(r.width(), r.height()) * 0.14)),
                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        if tool == 'check':
            p1 = QPointF(r.left() + r.width() * 0.14, r.top() + r.height() * 0.54)
            p2 = QPointF(r.left() + r.width() * 0.40, r.top() + r.height() * 0.82)
            p3 = QPointF(r.left() + r.width() * 0.88, r.top() + r.height() * 0.18)
            painter.drawPolyline(QPolygonF([p1, p2, p3]))
        elif tool == 'cross':
            px, py = r.width() * 0.18, r.height() * 0.18
            painter.drawLine(QPointF(r.left() + px, r.top() + py), QPointF(r.right() - px, r.bottom() - py))
            painter.drawLine(QPointF(r.right() - px, r.top() + py), QPointF(r.left() + px, r.bottom() - py))
        else:
            painter.drawEllipse(r)

    painter.restore()


def apply_secure_redaction(raw, page_index, rect, fill_color=(0.08, 0.08, 0.08)):
    """Physically destroy underlying PDF text, touched vector strokes, AND bitmap image pixels
    inside `rect` (true cryptographic/privacy-grade redaction, NOT a visual overlay)."""
    with pdf.open(stream=raw, filetype='pdf') as doc:
        page = doc[page_index]
        clip = pdf.Rect(rect) & page.rect
        if clip.is_empty or clip.width < 2 or clip.height < 2:
            raise ValueError('涂黑脱敏区域过小，请重新拖框。')
        before_txt = page.get_text('text', clip=clip).strip()
        page.add_redact_annot(clip, fill=fill_color, cross_out=False)
        img_mode = getattr(pdf, 'PDF_REDACT_IMAGE_PIXELS', 2)
        gfx_mode = getattr(pdf, 'PDF_REDACT_LINE_ART_IF_TOUCHED', 2)
        txt_mode = getattr(pdf, 'PDF_REDACT_TEXT_REMOVE', 0)
        page.apply_redactions(images=img_mode, graphics=gfx_mode, text=txt_mode)
        after_txt = page.get_text('text', clip=clip).strip()
        return doc.tobytes(), len(before_txt), len(after_txt)
