"""Append at the measured end of an existing PDF/scan row without reflowing it."""
from dataclasses import replace
import pymupdf as pdf
import numpy as np
import rich


def prefix(old,new):
    if not old or not old.strip() or '\n' in new:return None
    if new.startswith(old) and len(new)>len(old):return old
    # Recompute every preview from the immutable page. Removing a period
    # and then continuing to type is one combined edit against that page.
    if len(old)>1 and old.endswith('.') and new.startswith(old[:-1]) and len(new)>=len(old):
        return old[:-1]
    return None


def eligible(row,new,style,face,pt,ink,flow,blend):
    if (flow not in ('智能排版','固定字号') or blend or row.family!=face or row.size!=pt
            or row.color!=ink or abs(row.angle)>=1.8 or row.cell is not None):return None
    kept=prefix(row.text,new)
    if kept is None or new==row.text:return None
    if row.styles or style:
        old=rich.normalize(row.text,row.styles)[1] or [(0,None)]*len(row.text)
        actual=rich.normalize(new,style)[1] or [(0,None)]*len(new)
        if old[:len(kept)]!=actual[:len(kept)]:return None
    return kept


def _room(page,x,end,baseline,size,full=False):
    from engine import render
    if end>page.rect.x1-1:return False
    # Raster checks also cover a separator or a second column inside a scan.
    r=pdf.Rect(x+.06*size,baseline-.79*size,end+.04*size,baseline+.17*size)&page.rect
    if full:r=pdf.Rect(x+.06*size,baseline-.94*size,end+.08*size,baseline+.23*size)&page.rect
    if r.is_empty:return True
    if any(r.intersects(a['from']) for a in page.get_links()):return False
    if any(r.intersects(a.rect) for a in page.annots()):return False
    if any(r.intersects(a.rect) for a in page.widgets()):return False
    a,z,_,_=render(page,min(5.,1200/max(1,r.width)),r)
    if min(a.shape[:2])<2:return True
    paper=np.median(a.reshape(-1,3),axis=0)
    contrast=np.max(np.abs(a.astype(float)-paper),axis=2)
    return (contrast>36).sum()<max(3.,.003*(size*z)**2)


def _searchable_prefix(page,row,kept,mapped,x,y):
    """Give an image-only prefix a selectable layer at its original width."""
    from engine import font,fontpath,FONTS,local_alias,rgb
    from native_spans import _fragments
    if _fragments(page,row.box):return
    face=font(row.family)
    if not all(face.has_glyph(ord(c),fallback=0) for c in kept):return
    start=mapped.stops[0][1]
    width=face.text_length(kept,fontsize=row.size)
    if width<=0 or x<=start:return
    pt=pdf.Point(start,y)
    page.insert_text(pt,kept,fontsize=row.size,fontfile=fontpath(row.family),
                     fontname=local_alias(page,list(FONTS).index(row.family)),color=rgb(row.color),
                     morph=(pt,pdf.Matrix((x-start)/width,1)),render_mode=3)


def append(page,row,new,kept,style,background,scan_match=None,report=None,mapped=None):
    from engine import font,faces
    from region_edit import dot_box,erase_dot,_styles
    from native_spans import _remove_tail
    from paper_text import positions
    rect=pdf.Rect(row.box)
    if kept!=row.text:
        if row.kind=='ocr':
            dot=dot_box(page,row,kept)
            if dot is None:raise ValueError('无法单独定位句号，请缩小框选范围。')
            erase_dot(page,row,dot,background)
            rect.x1=dot.x0
        else:
            info={}
            if not _remove_tail(page,row,row.text,rect,0,len(kept),len(row.text),info):
                raise ValueError('无法单独移除句号，请缩小框选范围。')
            rect=pdf.Rect(info['preserved_members'][0][2])
    original=replace(row,text=kept,box=rect,members=(),region_lines=())
    # A restored prefix already has measured stops. Re-reading the newly
    # written search layer here would redistribute them across the line.
    if mapped is None and row.kind=='ocr' and kept==row.text:
        mapped=getattr(page.parent,'_scanStops',{}).get((tuple(rect),kept))
    if mapped is None:mapped=positions(page,original)[0]
    x=mapped.stops[-1][1]
    size=row.size
    y=rect.y0+row.baseline if row.baseline else mapped.bottom-.08*size
    suffix=new[len(kept):]
    src=None
    if row.kind=='text':
        try:src=faces.original_codes(page,original)
        except (ValueError,RuntimeError,ZeroDivisionError):pass
    tail,marks=rich.normalize(suffix,_styles(style,len(kept),len(new)))
    metrics=faces.measure_face(font(row.family),None if marks else src)
    advances=[metrics.text_length('    ' if c=='\t' else c,fontsize=size) for c in suffix]
    if row.kind=='ocr' and not row.scan_grid and not row.source.startswith('PaperScan:'):
        # OCR measures the edge of the last stroke, not its side bearing.
        x+=size*.045
    end=x+sum(advances)
    if not _room(page,x,end,y,size,full=row.kind=="ocr"):
        raise OverflowError('右侧空间不足，已保留原字号。请换行或使用「改文字」。')
    if tail.strip():
        if row.kind=='ocr':_searchable_prefix(page,row,kept,mapped,x,y)
        fitted=scan_match and not marks and scan_match.draw(page,row,tail,x,y,size,report)
        track=fitted and scan_match.captures is not None
        if track:before=set(page.get_contents())
        rich.Painter(tail,marks,row.family).draw(page,tail,x,y,size,row.color,src,invisible=bool(fitted))
        if fitted:
            # MuPDF can merge adjacent invisible runs when their sizes coincide.
            from scan_match import mark
            mark(page,mapped.stops[0][1],end,y)
        if track:
            import ink_session
            rec=scan_match.captures[-1]
            hidden=tuple((i,ink_session.signature(page.parent,i)) for i in page.get_contents() if i not in before)
            scan_match.captures[-1]=replace(rec,recipe=replace(rec.recipe,search=hidden))
    stops=list(mapped.stops)
    pos=stops[-1][0]
    for c,w in zip(suffix,advances):
        x+=w;pos+=1+(ord(c)>65535)
        stops.append((pos,x))
    rect.x1=end
    return rect,(mapped.top,mapped.bottom,stops)
