"""Explicit, bounded alternatives to automatic paragraph displacement."""
from dataclasses import replace
import pymupdf as pdf


def borrow(page,b,text,metric,size,alignment):
    """Use free space above/below in the same column, never move a neighbour."""
    from engine import native
    from paragraph_flow import barriers,right_edge
    from paragraphs import list_start
    from typeset import break_lines
    from flow_edit import map_rows,validate
    if not text.strip():return pdf.Rect(b.box),[],b.baseline,()
    if len(text)>60000:raise ValueError('单次修改请控制在 6 万字以内。')
    if any(not metric.has_glyph(ord(c)) for c in set(text)-{' ','\n'}):
        raise ValueError('当前字体缺字，请先调整字体。')
    error='上下留白不足，已保留原位。可改选适应原框或自动续页。'
    r=pdf.Rect(b.box)
    top=(b.baseline/b.size if b.baseline else .84)*size
    indent=max(0,b.members[1][2].x0-r.x0) if len(b.members)>1 and list_start(text) and not alignment else 0
    right=right_edge(page,b)
    pad=max(3,size*.38)
    low,high=6,page.rect.y1-6
    walls=list(barriers(page))
    for other in native(page):
        if any((other.box&a).get_area()>.7*other.box.get_area() for a in b.areas or (b.box,)):continue
        walls.append((other.box,'text'))
    for a,k in walls:
        if a.x1<=r.x0 or a.x0>=right:continue
        if k in ('fill-path','stroke-path') and a.contains(r):
            inset=max(pad,min(12,(r.x0-a.x0)*.7))
            low=max(low,a.y0+inset);high=min(high,a.y1-inset)
            right=min(right,a.x1-inset)
        elif a.y1<=r.y0+.1:low=max(low,a.y1+pad)
        elif a.y0>=r.y1-.1:high=min(high,a.y0-pad)
        elif a.x0>=r.x1-.1:right=min(right,a.x0-pad)
        else:raise OverflowError(error)
    # Preserve the original measure if that already fits; widen only as needed.
    for limit in (r.x1,right):
        if limit>right+.1 or limit-r.x0-indent<size:continue
        rows=break_lines(text,metric,size,limit-r.x0,indent)
        height=top+.21*size+(len(rows)-1)*b.leading*size
        y=min(r.y0,high-height)
        if y<low:continue
        frame=pdf.Rect(r.x0,y,limit,y+height)
        planned=map_rows(text,rows,frame,top,size,b.leading,alignment,metric,indent)
        if frame.x1>limit+.25:continue
        validate(page,b,planned,top,size)
        return frame,rows,top,planned
    raise OverflowError(error)


def borrow_row(doc,index,b,text,family,size,color,styles,alignment,report):
    """Grow one row into a neighbouring row. The outside border stays fixed."""
    import cells,grid_edit
    from engine import native,edit
    if b.cell is None or b.kind not in ('text','add') or not text.strip():
        raise ValueError('借用行高仅用于带清晰框线的普通文字表格。')
    page=doc[index]
    rects=cells.locate(page)
    rows,i,j=grid_edit.matrix(rects,b.cell)
    frame=rows[0][0]|rows[-1][-1]
    if any(pdf.Rect(img['bbox']).intersects(frame) for img in page.get_image_info()):
        raise ValueError('表格含图片或扫描底图，请保留表格外框并调整字号。')
    if any(s['font'].startswith(('Type3','PaperOutline')) and pdf.Rect(s['bbox']).intersects(frame)
           for s in page.get_texttrace()):
        raise ValueError('表内含特殊矢量字形，暂不调整行高。')
    original=native(page)
    if any(l.styles and any(f&4 for _,_,f,_ in l.styles) for l in original if l.box.intersects(frame)):
        raise ValueError('表内含独立下划线，请手动调整行高。')
    edge=grid_edit.boundaries([pdf.Rect(row[0].y0,0,row[0].y1,1) for row in rows])
    extra=None
    for points in range(0,1+int(frame.height),2):
        cell=b.cell+(0,0,0,points)
        if cell.height<size+2:continue
        try:cells.layout_cell(replace(b,cell=cell),text,family,size,'固定字号')
        except ValueError:continue
        extra=points;break
    if extra is None:raise OverflowError('格内文字过长，请减少内容。')
    if not extra:return edit(doc,index,b,text,family,size,color,'固定字号',report=report,styles=styles,alignment=alignment)
    extra+=2
    for k in (i+1,i-1):
        if not 0<=k<len(rows):continue
        spare=rows[k][0].height-extra
        if spare<15:continue
        for cell in rows[k]:
            ink=[l for l in original if cells.inside(cell,l)]
            if len(ink)>1 or any(l.box.height+5>spare for l in ink):break
        else:
            at=min(i,k)
            pos=edge[at+1]+(extra if k>i else -extra)
            grid_edit.revise(doc,index,rects,rows[at][j],True,'resize',pos)
            detected=cells.locate(doc[index])
            target=next((a for a in detected if (b.cell.tl+b.cell.br)*.5 in a),None)
            if target is None or target.height<b.cell.height+extra-2:
                raise ValueError('调整后无法可靠定位原单元格。')
            items=native(doc[index])
            new=cells.block_at(target,items)
            if new.text.strip()!=b.text.strip():raise ValueError('单元格内容校验失败，已保留原表。')
            result=edit(doc,index,new,text,family,size,color,'固定字号',report=report,styles=styles,alignment=alignment)
            if report is not None:
                report.update(reason=f'从第 {k+1} 行借用 {extra} pt',cell=target)
            return result
    raise OverflowError('相邻行没有足够空白，建议改用格内缩放。')
