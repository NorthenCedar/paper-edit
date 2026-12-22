"""Keep independent paragraphs independent, including during rectangular edits."""
from dataclasses import replace
import pymupdf as pdf
import rich


def selection(lines,groups):
    selected={tuple(b.box):b for b in lines}
    parts=[]
    for b in groups:
        boxes=[tuple(a) for a in b.areas or (b.box,)]
        if all(a in selected for a in boxes):
            parts.append(b)
            for a in boxes:selected.pop(a,None)
    parts.extend(selected.values())
    parts.sort(key=lambda b:(round(b.box.y0,1),b.box.x0))
    if len(parts)==1:return parts[0]
    main=max(parts,key=lambda b:len(b.text))
    box=pdf.Rect(main.box)
    rows=[];styles=[];offset=0
    for b in parts:
        box|=b.box
        rows.extend((offset+p,t,a) for p,t,a in members(b))
        styles.extend(rich.shifted(b.styles,offset))
        offset+=len(b.text)+1
    return replace(main,box=box,areas=tuple(a for _,_,a in rows),members=tuple(rows),
                   text='\n'.join(b.text for b in parts),styles=tuple(styles),sections=tuple(parts))


def members(b):
    return b.members or ((0,b.text,b.box),)


def split(block,text):
    # Keep hard breaks typed inside a paragraph, without reinterpreting every
    # original soft line ending as a new paragraph.
    parts=block.sections
    offsets=[];at=0
    for b in parts[:-1]:
        at+=len(b.text)
        offsets.append(at);at+=1
    old=block.text
    a=0
    while a<min(len(old),len(text)) and old[a]==text[a]:a+=1
    i,j=len(old),len(text)
    while i>a and j>a and old[i-1]==text[j-1]:i-=1;j-=1
    if any(a<=off<i for off in offsets):
        if text.count('\n')==len(parts)-1:return text.split('\n')
        return None
    bounds=[off if off<a else off+j-i for off in offsets]
    return [text[start+1:end] for start,end in zip([-1]+bounds,bounds+[len(text)])]


def edit_sections(doc,index,block,text,family,size,color,styles,report,flow='智能排版'):
    from engine import edit
    from region_edit import _styles,_marks
    parts=split(block,text)
    if parts is None:return None
    count=0;smallest=size
    rows=[];shifted=[];offset=0
    changed=[]
    for b,t in zip(block.sections,parts):
        for src,dy in shifted:
            if abs(src.y0-b.box.y0)<.7 and abs(src.x0-b.box.x0)<1:
                b=translated(b,dy)
        fmt=_styles(styles,offset,offset+len(t))
        face=b.family if family==block.family else family
        pt=b.size if abs(size-block.size)<.051 else size
        ink=b.color if block.color==color else color
        planned=members(b)
        if (t!=b.text or face!=b.family or pt!=b.size or ink!=b.color
                or _marks(t,fmt)!=_marks(b.text,b.styles)):
            rep={}
            if count:raise OverflowError('请逐段选择自动续页，以保留原有的阅读顺序。')
            actual,n=edit(doc,index,b,t,face,pt,ink,flow,report=rep,styles=fmt,allow_continuation=flow=='自动续页')
            count+=n
            smallest=min(smallest,actual)
            changed.append(rep)
            shifted.extend(rep.get('shifted',()))
            planned=rep.get('preserved_members')
            if planned is None:
                planned=[(0,t,rep.get('box',b.box))] if t else []
        rows.extend((offset+p,line,r) for p,line,r in planned)
        offset+=len(t)+1
    if report is not None:
        rect=pdf.Rect(block.box)
        for _,_,r in rows:rect|=r
        if len(changed)==1:report.update(changed[0])
        report.update(box=rect,rows=len(rows),preserved_members=tuple(rows),shifted=shifted,
                      reason=report.get('reason','分段原位编辑'))
    return smallest,count


def translated(b,dy):
    delta=(0,dy,0,dy)
    return replace(b,box=b.box+delta,areas=tuple(r+delta for r in b.areas),
                   members=tuple((p,t,r+delta) for p,t,r in b.members))


def barriers(page):
    # Ignore Type 3 companion paths. They often span several paragraphs.
    traces=page.get_texttrace()
    vector={s['seqno']-1:pdf.Rect(s['bbox']) for s in traces if s['font'].startswith('Type3 (')}
    for i,(kind,a) in enumerate(page.get_bboxlog()):
        if kind.endswith('text') or kind=='fill-shade':continue
        r=pdf.Rect(a)
        if i in vector and kind=='fill-path' and (r&vector[i]).get_area()>.34*r.get_area():continue
        if kind=='stroke-path' and r.width>8 and r.height<.25:r+=(-.1,-.3,.1,.3)
        if not r.is_empty:yield r,kind
    for item in list(page.annots())+list(page.widgets()):yield item.rect,'protected'
    for link in page.get_links():yield link['from'],'protected'
    for s in traces:
        if s.get('type')==3 or abs(s['dir'][0]-1)>.001:yield pdf.Rect(s['bbox']),'protected'


def right_edge(page,b):
    r=b.box
    limit=page.rect.x1-max(8,min(page.rect.width*.065,r.x0))
    obstacles=list(barriers(page))
    for group in page.get_text('dict',flags=0)['blocks']:
        for row in group.get('lines',()):
            obstacles.append((pdf.Rect(row['bbox']),'text'))
    for a,kind in obstacles:
        if a.y1<=r.y0 or a.y0>=r.y1:continue
        if a.x0>=r.x1-.12:limit=min(limit,a.x0-2)
        elif a.x1>r.x1+.5 and a.x0>r.x0 and kind in ('protected','fill-image'):
            limit=min(limit,r.x1)
        elif a.contains(r) and kind in ('fill-path','stroke-path') and a.x1>r.x1+1:
            limit=min(limit,a.x1-max(3,b.size*.5))
    return max(r.x1,limit)


def push(page,origin,planned,size,top,report):
    """Build a same-column collision chain. Validate every destination before moving anything."""
    from engine import native,paragraphs,edit
    from decorations import links
    own_links=links(page,origin)
    walls=list(barriers(page))
    if any(flags&rich.UNDERLINE for _,_,flags,_ in origin.styles):
        from decorations import rules,underlines
        owned=underlines(origin,rules(page))
        walls=[(r,k) for r,k in walls if k not in ('stroke-path','fill-path')
               or not any((a+(-1,-1,1,1)).contains(r) for a in owned)]
    start=origin.box
    bottom=max(r.y0+top+.19*size for _,_,r in planned)
    if bottom<start.y1+.5:return
    end=pdf.Rect(start.x0,start.y0,max(start.x1,max(r.x1 for _,_,r in planned)),bottom)
    error='下方已到边界或有固定内容。请拉宽文本框，或选择「适应原框」「自动续页」。'
    def check(old,new):
        if new.y1>page.rect.y1-5:raise OverflowError(error)
        for a,kind in walls:
            if not new.intersects(a):continue
            if kind in ('protected','fill-image'):
                if kind=='protected' and old==start and any(a==link['from'] for link in own_links):continue
                raise OverflowError(error)
            if a.contains(old):
                if new.y1>a.y1-2 or new.x1>a.x1:raise OverflowError(error)
            elif a.y1>old.y1+.3 and a.y0>=old.y1-1:
                raise OverflowError(error)
    check(start,end)
    chain=[(end,size)]
    moves=[]
    areas=origin.areas or (start,)
    below=[b for b in native(page) if b.box.y0>=start.y1-1 and
           not any((b.box&a).get_area()>.6*b.box.get_area() for a in areas)]
    for b in paragraphs(below,page):
        dy=0.
        for dest,pt in chain:
            overlap=min(b.box.x1,dest.x1)-max(b.box.x0,dest.x0)
            if overlap<=0 or dest.y1<=b.box.y0+.15:continue
            if overlap<.28*min(b.box.width,dest.width):raise OverflowError(error)
            dy=max(dy,dest.y1-b.box.y0+.42*max(b.size,pt))
        if dy<=0:continue
        if len(moves)>=64 or b.box.y0>=page.rect.y1-max(20,1.6*b.size):raise OverflowError(error)
        dest=b.box+(0,dy,0,dy)
        check(b.box,b.box|dest)
        chain.append((dest,b.size));moves.append((b,dest,dy))
    for b,dest,dy in reversed(moves):
        edit(page.parent,page.number,b,b.text,b.family,b.size,b.color,'智能排版',
             styles=b.styles,custom_box=True,target_box=dest,allow_continuation=False)
    if report is not None and moves:report['shifted']=[(b.box,dy) for b,_,dy in moves]


def keep_rows(b,planned,marks,top):
    before=rich.normalize(b.text,b.styles)[1]
    # Only retain a prefix: PDF extraction follows content stream order.
    keep=set()
    rows=list(planned)
    for i,((p,t,r),(q,u,a)) in enumerate(zip(b.members,planned)):
        if t!=u or abs(r.x0-a.x0)>.15 or abs(r.y0+b.baseline-a.y0-top)>.25:break
        if (before[p:p+len(t)] or [(0,None)]*len(t))!=(marks[q:q+len(t)] or [(0,None)]*len(t)):break
        rows[i]=(q,t,r)
        keep.add(i)
    erase=tuple(r for i,(_,_,r) in enumerate(b.members) if i not in keep)
    return keep,tuple(rows),replace(b,areas=erase) if erase else None
