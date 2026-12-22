"""Preserve untouched PDF runs (including links and other lines) on a local edit."""
from dataclasses import replace
import pymupdf as pdf
import faces
import rich


def _fragments(page, rect):
    entries=[]
    for group in page.get_text('rawdict',flags=0,clip=rect+(-2,-2,2,2))['blocks']:
        for row in group.get('lines',()):
            if row['dir'][0]<.9999:continue
            for span in row['spans']:
                for glyph in span['chars']:
                    box=pdf.Rect(glyph['bbox'])
                    if (box.tl+box.br)*.5 in rect:
                        entries.append((box,glyph,span))
    return sorted(entries,key=lambda item:item[0].x0)


def _matches(line, entries):
    # Displayed characters can differ from the PDF code after ToUnicode repair.
    return len(entries)==len(line) and all(
        c==g['c'] or g['c']=='\ufffd' or (g['c'] in '·•' and c=='.')
        for c,(_,g,_) in zip(line,entries))


def _clear_tail(page, block, cut, zones, kept):
    """Check the rendered ink too. A PDF text layer may cover a scan or a second outline."""
    from engine import render,erase_text
    import numpy as np
    import cv2
    import io
    from PIL import Image
    rect=pdf.Rect(cut[0][0])
    for r,_,_ in cut[1:]:rect|=r
    if kept:rect.x0=max(rect.x0,kept[-1][0].x1)
    rect &= page.rect
    if rect.is_empty:return False
    z=min(8.,max(2.,96/max(1,rect.height)),2200/max(1,rect.width))
    pad=min(2.,.12*rect.height)
    clip=(rect+(-pad,-pad,pad,pad))&page.rect
    before,scale,x,y=render(page,z,clip)
    erase_text(page,replace(block,areas=tuple(zones)))
    after=render(page,z,clip)[0]
    if any(not g.get('synthetic') and not g['c'].isspace() and
           any(zone.intersects(r) for zone in zones) for r,g,_ in _fragments(page,rect)):
        raise ValueError('原文字层没有删除，请用「框选改字」重新选择。')
    if not any(not glyph['c'].isspace() for _,glyph,_ in cut):return True
    # Estimate local paper from the horizontal margins. Only remove ink that was
    # already present, has text-like contrast, and survived the PDF redaction.
    h,w=after.shape[:2]
    top=max(0,round(rect.y0*scale-y));bottom=min(h,round(rect.y1*scale-y))
    left=max(0,round(rect.x0*scale-x));right=min(w,round(rect.x1*scale-x))
    if bottom<=top or right<=left:return True
    border=np.vstack([after[:max(1,top)].reshape(-1,3),after[min(h-1,bottom):].reshape(-1,3)])
    bg=np.median(border,axis=0)
    difference=np.abs(before.astype(float)-after).max(axis=2)
    contrast=np.abs(after.astype(float)-bg).max(axis=2)
    region=np.zeros((h,w),bool);region[top:bottom,left:right]=True
    stable=(difference<10)&region
    smooth=np.percentile(np.abs(border-bg),80)<9 and np.mean(contrast[region]<10)>.34
    if smooth:
        mask=stable & (contrast>15)
    else:
        ink=np.array([(block.color>>k)&255 for k in (16,8,0)])
        mask=stable & (contrast>25) & (np.max(abs(after.astype(float)-ink),axis=2)<30)
    if mask.sum()<max(3,.001*region.sum()):
        if difference[region].max()<8 and contrast[region].max()>30:
            raise ValueError('无法确认字迹已删除，请用「框选改字」重新选择。')
        return True
    if difference[region].max()>30 and (difference[region]>24).sum()>mask.sum()*3:
        return True
    if not smooth and mask.sum()>.4*region.sum():
        raise ValueError('背景与字迹难以分离，请用「框选改字」缩小范围。')
    mask=cv2.dilate(mask.astype('uint8'),np.ones((3,3),'uint8'))*255
    mask[~region]=0
    if smooth and np.percentile(np.abs(border-bg),95)<5:
        # A fractional alpha boundary on every glyph leaves thin halos at
        # other zoom levels. For uniform paper cover the residual ink once.
        yy,xx=np.where(mask)
        area=pdf.Rect((x+xx.min()-1)/scale,(y+yy.min()-1)/scale,
                      (x+xx.max()+2)/scale,(y+yy.max()+2)/scale)&rect
        # Include a small antialiasing margin above and below the advance box
        # only where the sampled border has the same uniform background.
        area=(area+(0,-.95,.65,.95))&clip
        page.draw_rect(area,color=None,fill=tuple((bg/255.).tolist()))
    else:
        mask=cv2.dilate(mask,np.ones((5,5),'uint8'))
        mask[~region]=0
        clean=cv2.inpaint(after,mask,4,cv2.INPAINT_TELEA)
        buf=io.BytesIO()
        Image.fromarray(np.dstack((clean,mask))).save(buf,format='PNG')
        page.insert_image(pdf.Rect(x/scale,y/scale,(x+w)/scale,(y+h)/scale),
                          stream=buf.getvalue(),keep_proportion=False)
    final=render(page,z,clip)[0]
    if np.max(np.abs(final.astype(float)-before)[region])<8:
        raise ValueError('删除后仍有字迹，请使用「框选改字」重新选择这段文字。')
    return True


def _remove_tail(page, block, line, rect, offset, i, j, report):
    """Remove only the requested end glyphs, regardless of font, encoding or heading styles."""
    entries=_fragments(page,rect)
    if not _matches(line,entries):return False
    cut=entries[i-offset:j-offset]
    if not cut or any(g.get('synthetic') or r.width<.05 for r,g,_ in cut):return False
    # Narrow the hit area so touching boxes on neighboring rows cannot be redacted.
    zones=[]
    for r,g,s in cut:
        zone=pdf.Rect(r.x0+r.width*.35,r.y0+r.height*.28,r.x1-r.width*.35,r.y1-r.height*.28)
        if any(a.intersects(zone) for a,_,_ in entries[:i-offset]):return False
        if any(zone.intersects(link['from']) for link in page.get_links()):return False
        zones.append(zone)
    if not _clear_tail(page,block,cut,zones,entries[:i-offset]):return False
    if report is not None:
        rows=[]
        for off,t,box in block.members or ((0,block.text,block.box),):
            if off==offset:
                if i>off:
                    clipped=pdf.Rect(box);clipped.x1=entries[i-offset-1][0].x1
                    rows.append((off,t[:i-off],clipped))
            else:
                rows.append((off if off<i else off-(j-i),t,box))
        report.update(reason='仅删除所选字符',align='left',box=block.box,size=block.size,
                      rows=len(rows),font='PDF 原字形',preserved_members=tuple(rows))
    return True


def _append_symbols(page,block,added,report):
    """Duplicate a symbol at its original baseline and preserve the rest of the line."""
    import re
    if block.members or not added or not all(faces.glyph_image(c) for c in added):return False
    entries=_fragments(page,block.box)
    if not _matches(block.text,entries):return False
    size=block.size
    x=entries[-1][0].x1
    y=entries[-1][1]['origin'][1]
    def origin(c):
        pos=block.text.rfind(c)
        if pos<0:return None
        return entries[pos]
    width=sum(origin(c)[0].width if origin(c) else faces.glyph_image(c)[1]*size for c in added)
    if x+width>page.rect.x1-1:return False
    # Type3 glyph drawings inside the original line are not obstacles to its right.
    extra=pdf.Rect(x+.1,block.box.y0,x+width,block.box.y1)
    for kind,raw in page.get_bboxlog():
        box=pdf.Rect(raw)
        if not box.intersects(extra):continue
        if kind.endswith('text') and box.x0<x and box.x1<=x+1.5:continue
        if kind.endswith('path') and box.contains(block.box) and box.contains(extra):continue
        return False
    if any(extra.intersects(link['from']) for link in page.get_links()):return False
    if any(extra.intersects(a.rect) for a in page.annots()):return False
    if any(extra.intersects(w.rect) for w in page.widgets()):return False
    fonts=page.get_fonts(full=True)
    trace=[(pdf.Rect(box),gid) for s in page.get_texttrace() for uni,gid,_,box in s['chars']
           if uni==0xfffd and 0<=gid<=65535]
    for c in added:
        original=None
        glyph_size=size
        baseline=y
        if origin(c):
            box,g,span=origin(c)
            glyph_size=span['size']
            baseline=g['origin'][1]
            matches=[f for f in fonts if f[2]=='Type3' and not f[6] and
                     span['font'] in (f[3],f'Type3 ({f[0]} 0 R)') and re.fullmatch(r'[A-Za-z0-9_.-]+',f[4])]
            codes=[gid for r,gid in trace if (r.tl+r.br)*.5 in box]
            if len(matches)==len(codes)==1 and codes[0]<=255:
                original=(matches[0][4],{c:(f'{codes[0]:02x}',box.width/glyph_size)})
            elif not matches and len(codes)==1:
                # A missing-Unicode glyph often comes from a CID font, not Type3.
                entry=faces._find_font_entry(page,replace(block,source=span['font'],box=box))
                if entry and entry[2]=='Type0' and entry[5]=='Identity-H':
                    desc=page.parent.xref_get_key(entry[0],'DescendantFonts')[1]
                    match=re.search(r'(\d+)\s+\d+\s+R',desc)
                    if match and re.fullmatch(r'[A-Za-z0-9_.-]+',entry[4]):
                        mode,aux=faces._parse_cid_to_gid_map(page.parent,int(match[1]))
                        cid=codes[0] if mode=='identity' else (aux or {}).get(codes[0])
                        if cid is not None:
                            original=(entry[4],{c:(f'{cid:04x}',box.width/glyph_size)})
        if original and faces.draw_exact(page,original,c,x,baseline,glyph_size,block.color):
            x+=box.width
        else:
            x+=faces.draw_glyph_image(page,c,x,baseline,glyph_size)
    if report is not None:
        frame=pdf.Rect(block.box);frame.x1=x
        report.update(reason='原位追加符号',align='left',box=frame,size=size,rows=1,font='行内字形',
                      preserved_members=((0,block.text+added,frame),))
    return True


def local_edit(page, block, text, marks, report):
    from engine import erase_text, font, guess_font
    old = block.text
    if not old or text == old:
        return False
    i = 0
    while i < min(len(old), len(text)) and old[i] == text[i]:
        i += 1
    j, k = len(old), len(text)
    while min(j, k) > i and old[j-1] == text[k-1]:
        j -= 1
        k -= 1
    if '\n' in old[i:j] + text[i:k]:
        return False
    # Leave any explicit formatting changes to the full rich text renderer.
    plain = (0, None)
    original = rich.normalize(old, block.styles)[1] or [plain] * len(old)
    actual = marks or [plain] * len(text)
    if original[:i] != actual[:i] or original[j:] != actual[k:]:
        return False
    if i==len(old) and _append_symbols(page,block,text[i:],report):
        return True
    for offset, line, rect in block.members or ((0, old, block.box),):
        if not (offset <= i <= j <= offset + len(line)):
            continue
        if (i==k and j==offset+len(line) and i<j and
                _remove_tail(page,block,line,rect,offset,i,j,report)):
            return True
        if not (block.styles or block.members):return False
        spans = []
        for group in page.get_text('dict', flags=0, clip=rect+(-1,-1,1,1))['blocks']:
            for row in group.get('lines', ()):
                if row['dir'][0] < .9999:
                    continue
                for s in row['spans']:
                    r = pdf.Rect(s['bbox'])
                    if s.get('alpha',255) and (r & rect).get_area() > .8*r.get_area():
                        spans.append(s)
        spans.sort(key=lambda s:s['origin'][0])
        if ''.join(s['text'] for s in spans) != line:
            continue
        start = offset
        for span in spans:
            end = start + len(span['text'])
            if start <= i <= j <= end and end > start:
                target = text[start:end+k-j]
                if (not target.strip() or '\ufffd' in target or span['font'].startswith('Type3')
                        or any(mark != original[start] for mark in actual[start:end+k-j])):
                    return False
                r = pdf.Rect(span['bbox'])
                if any((r & link['from']).get_area() > 1 for link in page.get_links()):
                    return False
                face = guess_font(span)
                size = span['size']
                part = replace(block, box=r, areas=(r,), members=(), styles=(), text=span['text'],
                               family=face, source=span['font'], size=size, color=span['color'],
                               baseline=span['origin'][1]-r.y0)
                try:
                    source = faces.original_codes(page, part)
                except (ValueError, RuntimeError, ZeroDivisionError):
                    return False
                metric = faces.measure_face(font(face), source)
                if (any(not metric.has_glyph(ord(c)) for c in target)
                        or metric.text_length(target, fontsize=size) > r.width + .15):
                    return False
                if original[start][0] & ~3 or (original[start][0] & 1 and not rich.weight(span)):
                    return False
                erase_text(page, part)
                painter = rich.Painter(target, (), face)
                painter.draw(page, target, *span['origin'], size, span['color'], source)
                if report is not None:
                    report.update(reason='保留相邻原文', align='left', box=block.box, size=block.size,
                                  rows=len(block.members) or 1, font=' + '.join(sorted(painter.fonts)))
                return True
            start = end
    return False
