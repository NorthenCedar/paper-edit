"""Conservative local reflow. Unselected page objects are never translated."""
import re
from dataclasses import replace
import pymupdf as pdf

OPEN=set('（【《「『〈〔［“‘([{')
CLOSE=set('，。、；：！？）》】」』〉〕］…％”’.,;:!?%)]}')
def break_lines(text,face,size,width,indent=0.):
    """Keep ASCII words together and avoid orphaned Chinese punctuation."""
    out=[]; body_width=width-indent
    for para in text.split('\n'):
        units=re.findall(r"[a-zA-Z0-9_]+(?:[-’'./][a-zA-Z0-9_]+)*|.",para)
        row=[];total=0
        for word in units:
            parts=[word] if face.text_length(word,fontsize=size)<=body_width+.12 else list(word)
            for token in parts:
                advance=face.text_length(token,fontsize=size)
                cross=getattr(face,'kern',{}).get((row[-1][0][-1],token[0]),0)*size if row else 0
                advance+=cross
                if total+advance>width+.12 and row:
                    tail=[]
                    if token in CLOSE and len(row)>1:
                        tail.insert(0,row.pop())
                    while len(row)>1 and row[-1][0] in OPEN:tail.insert(0,row.pop())
                    if sum(v for _,v in tail)+advance>width+.12:row+=tail;tail=[]
                    out.append(''.join(s for s,_ in row).rstrip())
                    width=body_width
                    advance-=cross
                    row=tail;total=sum(v for _,v in tail)
                row.append((token,advance));total+=advance
        out.append(''.join(s for s,_ in row))
        width=body_width
    return out

def space(page,b):
    """Read visible obstacles and the closest matching margins without editing them."""
    r=b.box
    if b.kind=='ocr' and b.cell is None and abs(getattr(b,'angle',0.))<1.8:
        # Allow scanned paragraphs on clean plain paper to grow downward into empty blank space below.
        from engine import render
        import numpy as np
        pagebox=page.rect
        unit=max(6.,b.size)
        pad=max(4.,unit*.45)
        max_below=min(pagebox.height-12.,r.y1+unit*max(1.25,b.leading)*4.)
        for a in page.annots():
            if a.rect.x0<r.x1 and a.rect.x1>r.x0 and a.rect.y0>=r.y1-.1:max_below=min(max_below,a.rect.y0-pad)
        for w in page.widgets():
            if w.rect.x0<r.x1 and w.rect.x1>r.x0 and w.rect.y0>=r.y1-.1:max_below=min(max_below,w.rect.y0-pad)
        for x in page.get_links():
            fr=x.get('from')
            if fr and fr.x0<r.x1 and fr.x1>r.x0 and fr.y0>=r.y1-.1:max_below=min(max_below,fr.y0-pad)
        strip=pdf.Rect(r.x0,r.y1+2.,r.x1,max_below)&pagebox
        if strip.width>=12 and strip.height>=unit*.9:
            try:
                arr,z,_,_=render(page,min(2.5,900./max(1.,strip.width)),strip)
                if min(arr.shape[:2])>=6:
                    top_band=arr[:min(6,arr.shape[0])].reshape(-1,3).astype(float)
                    paper=np.median(top_band,axis=0)
                    if np.percentile(np.max(np.abs(top_band-paper),axis=1),90)<18:
                        diff=np.max(np.abs(arr.astype(float)-paper),axis=2)
                        ink_rows=np.where((diff>36).sum(axis=1)>=max(3,int(arr.shape[1]*.005)))[0]
                        if len(ink_rows):
                            clear_y=strip.y0+float(ink_rows[0])/z-pad
                        else:
                            clear_y=strip.y1
                        if clear_y>r.y1+2.:
                            return pdf.Rect(r.x0,r.y0,r.x1,clear_y),'left'
            except Exception:
                pass
        return pdf.Rect(r),'left'
    if b.kind!='text' or not b.areas:return pdf.Rect(r),'left'
    pagebox=page.rect
    unit=b.size
    pad=max(2,unit*.30)
    alignment='left'
    if abs(r.x0+r.x1-pagebox.width)<max(3,unit*.6) and r.width<pagebox.width*.88:alignment='center'
    # Grow no further than a page margin or the next object in this row.
    margin=max(8,min(pagebox.width*.075,r.x0))
    right=max(r.x1,pagebox.x1-margin)
    left=min(r.x0,margin)
    below=min(pagebox.height-12,r.y1+unit*b.leading*5)
    shapes=[]
    ink=list(page.get_bboxlog())
    ink.extend(('annotation',a.rect) for a in page.annots())
    ink.extend(('widget',w.rect) for w in page.widgets())
    ink.extend(('link',x['from']) for x in page.get_links() if x.get('from'))
    for kind,raw in ink:
        a=pdf.Rect(raw)
        if a.is_empty:continue
        # CharProcs paint small paths and images within the text box itself.
        if b.kind=='text' and kind in ('fill-image','fill-path','stroke-path') and (
                a.width<=1.5*unit and a.height<=1.5*unit and (r+(-.5,-1,.5,1)).contains(a)):
            import faces
            if any(faces.glyph_image(c) for c in b.text):continue
        if kind.endswith('text') and any((area&a).get_area()>.40*min(area.get_area(),a.get_area()) for area in b.areas):
            continue
        if a.contains(r):
            # A coloured label or box constrains the text; a photo affords no safe expansion.
            if kind in ('fill-image','annotation','widget','link'):return pdf.Rect(r),alignment
            right=min(right,a.x1-pad);left=max(left,a.x0+pad);below=min(below,a.y1-pad)
            continue
        shapes.append(a)
        if a.y1>r.y0 and a.y0<r.y1:
            if a.x0>=r.x1-1:right=min(right,a.x0-pad)
            elif a.x1<=r.x0+1:left=max(left,a.x1+pad)
            elif a.intersects(r):return pdf.Rect(r),alignment
    right=max(r.x1,right);left=min(r.x0,left)
    if alignment=='center':
        extra=min(right-r.x1,r.x0-left)
        left=r.x0-extra;right=r.x1+extra
    elif r.x1>=pagebox.width-margin-2 and r.x0>pagebox.width*.55:
        alignment='right';right=r.x1;left=max(left,r.x0-unit*3)
    else:left=r.x0
    # Do not use space belonging to another paragraph, diagram, rule or table.
    for a in shapes:
        if a.x0<right and a.x1>left and a.y0>=r.y1-.1:below=min(below,a.y0-pad)
    if len(b.areas)==1 and r.height>unit*1.6:below=r.y1
    return pdf.Rect(left,r.y0,right,max(r.y1,below)),alignment

def choose(page,b,text,face,size,resource=None,custom_box=False):
    from engine import layout, font
    import faces
    safe,alignment=space(page,b)
    if custom_box:
        alignment='left'
        safe=safe|b.box
    r=b.box
    # Preflight very long input. Avoid 24 redundant wrap passes for obvious overflow.
    mface=faces.measure_face(font(face),resource)
    if len(text)>60000:raise ValueError('单次修改请控制在 6 万字以内。')
    capacity=max(1,int(safe.height/(size*.9*max(1,b.leading*.91)))+1)
    excessive=len(text)>1200 and mface.text_length(text,fontsize=.9*size)>safe.width*capacity*1.15
    # Keep original line count for local edits whenever the occupied area fits.
    candidates=[(r,b.leading,'自定义框' if custom_box else '原框')]
    horizontal=pdf.Rect(safe.x0,r.y0,safe.x1,r.y1)
    if horizontal.width>r.width+.5:candidates.append((horizontal,b.leading,'横向留白'))
    if safe.height>r.height+.5:
        candidates.append((safe,b.leading,'下方留白'))
        candidates.append((safe,max(1.12,b.leading*.91),'微调行距'))
    fractions=(1,.98,.96,.94,.92,.90)
    if b.kind=='ocr' and '\n' not in text:fractions+=(.87,.84,.81,.78,.75)
    for frac in (() if excessive else fractions):
        for frame,leading,why in candidates:
            test=replace(b,box=frame,leading=leading)
            try:rows,extra,sz,top=layout(test,text,face,size*frac,'固定字号',resource=resource)
            except OverflowError:continue
            return test,rows,extra,sz,top,alignment,why
    # Hard floor: keep dense text legible, continue on a separate page.
    test=replace(b,box=safe)
    rows,extra,sz,top=layout(test,text,face,size,'自动续页',resource=resource)
    if sz<.89*size:raise OverflowError('当前字号与原框差异过大，请调小字号或选择「适应原框」。')
    return test,rows,extra,sz,top,alignment,'续页' if extra else '原框'

def localized(page,b,text,family,size,color):
    """Only replace changed glyphs when the advances match, preserving surrounding spans."""
    from engine import font
    if (b.kind!='text' or not text or '\n' in text or len(b.areas)!=1 or b.family!=family or
        color!=b.color or abs(b.size-size)>.051 or len(text)!=len(b.text)):return None
    first=next((i for i,(x,y) in enumerate(zip(b.text,text)) if x!=y),None)
    if first is None:return None
    last=len(text)
    while last>first and text[last-1]==b.text[last-1]:last-=1
    # Inserting a new PDF command in the middle of a line can make copying
    # return glyphs out of order. Keep the fast path only for suffix changes.
    if first==0 or last!=len(text):return None
    for data in page.get_text('rawdict',flags=0,clip=b.box+(-2,-2,2,2))['blocks']:
        for line in data.get('lines',[]):
            if len(line['spans'])!=1 or line['dir'][0]<.999:continue
            span=line['spans'][0];chars=span['chars']
            if ''.join(c['c'] for c in chars)!=b.text:continue
            if any(c.get('synthetic') for c in chars):continue
            a=pdf.Rect(chars[first]['bbox']);end=pdf.Rect(chars[last-1]['bbox'])
            a.x1=end.x1
            partial=text[first:last]
            if abs(font(family).text_length(partial,fontsize=b.size)-a.width)>.16:return None
            if first and chars[first-1]['bbox'][2]>a.x0+.1:return None
            if last<len(chars) and chars[last]['bbox'][0]<a.x1-.1:return None
            return replace(b,box=a,areas=(a,),baseline=chars[first]['origin'][1]-a.y0),partial
    return None

