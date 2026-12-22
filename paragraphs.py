"""Conservative reading order and cursor mapping for horizontal text."""
from dataclasses import replace
import re
import pymupdf as pdf

LIST=re.compile(r'^\s*(?:[●•·○◆▪■\-–]\s*|[\d一二三四五六七八九十]{1,3}[、.)）]\s*|[（(]\d+[）)])')

def list_start(text):
    t=text.lstrip()
    if LIST.match(t):return True
    if not t:return False
    # A PDF with a broken ToUnicode map may expose its marker as a glyph stamp.
    import faces
    return t[0]=='\ufffd' or faces.glyph_image(t[0]) is not None

def separator(left,right):
    if left.endswith(('-', '‐')):return ''
    if left[-1:].isascii() and right[:1].isascii():return ' '
    return ''

def combine(lines,seps=None):
    first=lines[0]
    if len(lines)==1:return first
    union=pdf.Rect(first.box)
    text=''; members=[];styles=[]
    import rich
    for line in lines:
        t=line.text.strip()
        if text:text+=separator(text,t) if seps is None else seps[len(members)-1]
        trim=len(line.text)-len(line.text.lstrip())
        styles.extend(rich.shifted(line.styles,len(text)-trim))
        members.append((len(text),t,line.box))
        text+=t
        union|=line.box
    lead=(lines[-1].box.y0-first.box.y0)/max(1,first.size*(len(lines)-1))
    return replace(first,box=union,text=text,areas=tuple(l.box for l in lines),
                   leading=max(1.,lead),members=tuple(members),styles=tuple(styles))

def group(blocks,page=None):
    # Match the most recent line in the same column, even in interleaved PDFs.
    rules=[]
    if page is not None and len(blocks)>1:
        for kind,r in page.get_bboxlog():
            if kind not in ('stroke-path','fill-path'):continue
            x0,y0,x1,y1=r
            if x1-x0>22 and y1-y0<=12:rules.append((x0,(y0+y1)*.5,x1))
    saved=[]
    if page is not None and blocks and blocks[0].kind=='text':
        from flow_edit import recover
        saved,blocks=recover(page,blocks)
    tracks=[]
    for b in sorted(blocks,key=lambda t:(t.box.y0,t.box.x0)):
        match=None; best=1e9
        for track in reversed(tracks[-48:]):
            a=track[-1];size=a.size
            dy=b.box.y0-a.box.y0
            scan=a.kind=='ocr'
            if size<1 or not .94*size<dy<(2.17 if scan else 1.92)*size:continue
            color_error=max(abs(((a.color>>s)&255)-((b.color>>s)&255)) for s in (16,8,0))
            hanging=(len(track)==1 and list_start(a.text) and not scan and
                     -.2*size<=b.box.x0-a.box.x0<=2.8*size and dy<=1.65*size)
            if (a.kind!=b.kind or (a.family!=b.family and not hanging) or abs(size-b.size)>max(.35,(.09 if scan or hanging else .04)*size)
                    or abs(getattr(a,'angle',0.))>=1.8 or abs(getattr(b,'angle',0.))>=1.8
                    or color_error>(12 if scan or hanging else 0) or list_start(b.text)):continue
            dx=abs(a.box.x0-b.box.x0)
            if not hanging and (dx>size*.65 or min(a.box.width,b.box.width)<size*.92):continue
            if len(track)>1:
                last=a.box.y0-track[-2].box.y0
                if abs(dy-last)>.26*size:continue
            if a.box.width<size*4 and (a.box.width<b.box.width*.72 or dy>size*1.52):continue
            if a.text.rstrip().endswith(('。','？','！','：','.',':','!','?')) and (
                    a.box.width<b.box.width*.8 or dy>size*(2.12 if scan else 1.62) or a.box.width<6*size):continue
            if any(x0<min(a.box.x1,b.box.x1) and x1>max(a.box.x0,b.box.x0)
                   and a.box.y1-.5<=y<=b.box.y0+.5 for x0,y,x1 in rules):continue
            full=a.box|b.box
            if any(other is not track and other[-1].box.intersects(full)
                   for other in tracks[-48:]):continue
            if dy+dx<best:match=track;best=dy+dx
        if match is None:tracks.append([b])
        else:match.append(b)
    result=[]
    for t in tracks:
        candidate=combine(t)
        if len(t)>1 and any(b.box.intersects(candidate.box) and all(b is not item for item in t) for b in blocks):
            result.extend(t)
        else:result.append(candidate)
    return sorted(saved+result,key=lambda b:(b.box.y0,b.box.x0)) if saved else result

def offset(block,x,y):
    """Map to original row before live reflow. Qt measures cursor indices in UTF-16."""
    from engine import font
    rows=block.members or ((0,block.text,block.box),)
    start,text,r=min(rows,key=lambda v:abs((v[2].y0+v[2].y1)/2-y))
    face=font(block.family)
    widths=[face.text_length(ch,fontsize=1) for ch in text]
    target=(x-r.x0)/max(1,r.width)*sum(widths)
    pos=start
    for w in widths:
        if target<w*.5:break
        target-=w;pos+=1
    return len(block.text[:pos].encode('utf-16-le'))//2

def blank_box(page,x,y):
    """Use the free rectangle at the click, never cover nearby page objects."""
    size=14
    top=max(1,y-11)
    right=min(page.rect.width-4,x+385)
    lower=min(page.rect.height-3,top+116)
    obstacles=[pdf.Rect(r) for _,r in page.get_bboxlog()]
    obstacles.extend(a.rect for a in page.annots())
    obstacles.extend(a.rect for a in page.widgets())
    obstacles.extend(pdf.Rect(l['from']) for l in page.get_links() if l.get('from'))
    for r in obstacles:
        if r.y1<=top or r.x1<=x:continue
        if r.y0<top+size+1:right=min(right,r.x0-3)
    for r in obstacles:
        if r.x1>x and r.x0<right and r.y0>top:lower=min(lower,r.y0-2)
    if lower-top<16 or right-x<24:return None
    return pdf.Rect(x,top,right,lower)
