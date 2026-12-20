"""Geometry for search on rendered pages. All PDF access stays on the UI thread."""
from dataclasses import replace
import numpy as np
import pymupdf as pdf
from engine import font,render,ink_mask,native,paragraphs
import geometry_edit

def needs_scan(page):
    for kind,r in page.get_bboxlog():
        if kind in ('fill-image','fill-shade','fill-path','stroke-path','ignore-text'):
            if r[2]-r[0]>2 and r[3]-r[1]>2:return True
    return False

def outside_text(b,ordinary):
    """A previously corrected word is now PDF text inside a scanned row.
    Keep the flanking OCR runs searchable without matching that word twice.
    """
    covers=[]
    for t in ordinary:
        r=t.box&b.box
        if r.height<.42*min(t.box.height,b.box.height) or r.width<.1*b.size:continue
        covers.append(r)
    if not covers:
        yield b
        return
    face=font(b.family)
    advances=np.cumsum([0]+[face.text_length(c,fontsize=1) for c in b.text])
    if not advances[-1]:return
    edges=b.box.x0+advances*b.box.width/advances[-1]
    start=None
    for i in range(len(b.text)+1):
        if i<len(b.text) and not any(r.x0-.05*b.size<=(edges[i]+edges[i+1])/2<=r.x1+.05*b.size for r in covers):
            if start is None:start=i
            continue
        if start is None:continue
        rect=pdf.Rect(edges[start],b.box.y0,edges[i],b.box.y1)
        for r in covers:
            if r.x1<=(rect.x0+rect.x1)/2:rect.x0=max(rect.x0,r.x1+.1)
            else:rect.x1=min(rect.x1,r.x0-.1)
        if rect.width>1 and b.text[start:i].strip():
            yield replace(b,text=b.text[start:i],box=rect,ink_offset=b.ink_offset if start==0 else 0)
        start=None

def filter_lines(page,blocks):
    """Suppress ordinary text and duplicate detections, not whole mixed pages."""
    ordinary=native(page)
    images=[pdf.Rect(r) for kind,r in page.get_bboxlog() if kind=='fill-image']
    lines=[]
    for b in (part for row in sorted(blocks,key=lambda b:-b.score) for part in outside_text(row,ordinary)):
        if not b.text.strip():continue
        if any((b.box&n.box).get_area()>.42*min(b.box.get_area(),n.box.get_area())
               for n in ordinary+lines):continue
        kind='转曲 / 图形'
        for im in images:
            if (im&b.box).get_area()>.5*b.box.get_area():
                kind='扫描 / 照片' if im.get_area()>.78*page.rect.get_area() else '图片'
                break
        lines.append(replace(b,source=kind,areas=(b.box,)))
    return sorted(lines,key=lambda b:(b.box.y0,b.box.x0))

def groups(page,lines):
    # A cross-line query must never bridge a native paragraph or another column.
    ordinary=native(page)
    by_box={tuple(b.box):b for b in lines}
    for b in paragraphs(lines,page):
        if not b.members:
            yield b
            continue
        members=[by_box[tuple(r)] for r in b.areas]
        if any(t.box.intersects(b.box) for t in ordinary) or len({m.source for m in members})!=1:
            yield from members
        else:yield replace(b,score=min(t.score for t in members))

def boundary(mask,predicted,radius):
    """Find whitespace close to a predicted character edge, never split a stroke."""
    cols=np.count_nonzero(mask,axis=0)
    left=max(1,int(predicted-radius))
    right=min(len(cols)-1,int(predicted+radius)+1)
    if right<=left:return None
    pos=np.arange(left,right)
    ok=pos[(cols[pos]==0)&(cols[pos-1]==0)]
    if not len(ok):return None
    return int(ok[np.argmin(abs(ok-predicted))])

def narrow(page,b,start,end):
    if not start and end==len(b.text):return b
    face=font(b.family)
    widths=np.cumsum([0]+[face.text_length(c,fontsize=1) for c in b.text])
    if widths[-1]<=0:return None
    arr,z,ox,oy=render(page,5,b.box)
    tilted=abs(getattr(b,'angle',0.))>=1.8 and len(getattr(b,'quad',()))==4
    if tilted:
        import math
        from engine import deskew_crop
        qpx=np.array([(px*z-ox,py*z-oy) for px,py in b.quad],dtype=np.float32)
        rot_w=max(8.,(math.hypot(*(qpx[1]-qpx[0]))+math.hypot(*(qpx[2]-qpx[3])))*.5)
        rot_h=max(8.,(math.hypot(*(qpx[3]-qpx[0]))+math.hypot(*(qpx[2]-qpx[1])))*.5)
        arr=deskew_crop(arr,qpx,rot_w,rot_h)
    mask,_=ink_mask(arr)
    w=arr.shape[1]
    if min(mask.shape)<8:return None
    def cut(i):
        if not i:return 0
        if i==len(b.text):return w
        target=b.ink_offset*z+(w-b.ink_offset*z)*widths[i]/widths[-1]
        return boundary(mask,target,.24*b.size*z)
    left,right=cut(start),cut(end)
    if left is None or right is None or left>=right:return None
    if tilted:
        t0,t1=left/max(1.,w),right/max(1.,w)
        tl,tr,br,bl=b.quad
        lerp=lambda p,q,t:(float(p[0]+(q[0]-p[0])*t),float(p[1]+(q[1]-p[1])*t))
        sub_q=(lerp(tl,tr,t0),lerp(tl,tr,t1),lerp(bl,br,t1),lerp(bl,br,t0))
        xs=[p[0] for p in sub_q]; ys=[p[1] for p in sub_q]
        r=pdf.Rect(min(xs),min(ys),max(xs),max(ys))&page.rect
        if r.width<2 or r.height<2:return None
        return replace(b,box=r,areas=(r,),text=b.text[start:end],members=(),quad=sub_q,ink_offset=0.)
    r=pdf.Rect(b.box)
    if start:r.x0=(ox+left)/z
    if end<len(b.text):r.x1=(ox+right)/z
    if r.width<2:return None
    return replace(b,box=r,areas=(r,),text=b.text[start:end],members=(),
                   ink_offset=max(0,b.box.x0+b.ink_offset+widths[start]*b.size-r.x0))

def segments(page,b,changes,repl,lines):
    """Edit only matched glyphs when they fit. Reflow at most one source row otherwise."""
    if b.members:
        by_box={tuple(line.box):line for line in lines}
        for ix,(offset,txt,box) in enumerate(b.members):
            row=by_box[tuple(box)]
            trim=len(row.text)-len(row.text.lstrip())
            edits=[]
            for h in changes:
                l=max(0,h.start-offset);r=min(len(txt),h.end-offset)
                if l>=r:continue
                # Distribute a match crossing a line break over its original lines.
                before=sum(max(0,min(a+len(t),h.end)-max(a,h.start)) for a,t,_ in b.members[:ix])
                total=sum(max(0,min(a+len(t),h.end)-max(a,h.start)) for a,t,_ in b.members)
                part=repl[round(len(repl)*before/total):round(len(repl)*(before+r-l)/total)]
                edits.append((l+trim,r+trim,part))
            if edits:yield from row_segments(page,row,edits)
    else:
        yield from row_segments(page,b,[(h.start,h.end,repl) for h in changes])

def row_segments(page,b,edits):
    import math
    changed=b.text
    for l,r,part in reversed(edits):changed=changed[:l]+part+changed[r:]
    if changed==b.text:return
    regions=[]
    for l,r,part in edits:
        piece=narrow(page,b,l,r)
        if piece is None:
            yield b,changed
            return
        if abs(getattr(piece,'angle',0.))>=1.8 and len(getattr(piece,'quad',()))==4:
            tl,tr,br,bl=piece.quad
            span_w=(math.hypot(tr[0]-tl[0],tr[1]-tl[1])+math.hypot(br[0]-bl[0],br[1]-bl[1]))*.5
        else:
            span_w=piece.box.width
        if font(b.family).text_length(part,fontsize=b.size)>span_w*1.10:
            yield b,changed
            return
        regions.append((piece,part))
    yield from regions

def check_region(page,b,lines):
    if geometry_edit.protected(page,[b.box]):
        raise ValueError('所选区域包含链接、批注或表单。')
    for row in native(page):
        if (row.box&b.box).get_area()>.01:
            raise ValueError('图中文字与普通文字重叠，请框选改字。')
    for row in lines:
        if (row.box&b.box).get_area()>.12*min(row.box.get_area(),b.box.get_area()) and not (
                abs(row.box.y0-b.box.y0)<.05 and abs(row.box.y1-b.box.y1)<.05
                and row.box.x0<=b.box.x0+.05 and row.box.x1>=b.box.x1-.05):
            raise ValueError('识别区域互相重叠，请框选改字。')

def latin_style(page,b,part):
    """Estimate the em from actual Latin cap height, independent of OCR padding."""
    if not (part and part.isascii() and b.text.isascii() and b.family.isascii() and
            any(c.isalpha() for c in b.text) and any(c.isalpha() for c in part)):return None
    from engine import specimen_font,deskew_crop
    import math
    arr,z,ox,oy=render(page,4,b.box)
    tilted=abs(getattr(b,'angle',0.))>=1.8 and len(getattr(b,'quad',()))==4
    if tilted:
        qpx=np.array([(px*z-ox,py*z-oy) for px,py in b.quad],dtype=np.float32)
        rot_w=max(8.,(math.hypot(*(qpx[1]-qpx[0]))+math.hypot(*(qpx[2]-qpx[3])))*.5)
        rot_h=max(8.,(math.hypot(*(qpx[3]-qpx[0]))+math.hypot(*(qpx[2]-qpx[1])))*.5)
        arr=deskew_crop(arr,qpx,rot_w,rot_h)
        span_w,span_h=rot_w/z,rot_h/z
        origin_y=0.
    else:
        span_w,span_h=b.box.width,b.box.height
        origin_y=oy/z-b.box.y0
    mask,_=ink_mask(arr)
    ys=np.where(mask>0)[0]
    if len(ys)<40 or len(ys)>.47*mask.size:return None
    top,bot=np.percentile(ys,[.3,99.7])
    face=specimen_font(b.family)
    _,a,_,d=face.getbbox(b.text,anchor='ls')
    em=(bot+1-top)*48/(z*max(1,d-a))
    if not .9*b.size<=em<=1.34*b.size:return None
    base=origin_y+top/z-em*a/48
    _,up,_,down=face.getbbox(part,anchor='ls')
    if base+up*em/48<-.35 or base+down*em/48>span_h+.35:return None
    width=font(b.family).text_length(part,fontsize=em)
    if width>span_w*1.21 or width<=0:return None
    return float(em),float(base),min(1.,float(span_w/width))
