"""Page-local paragraph layout and soft wrap boundaries. No document text in metadata."""
import json
import math
import pymupdf as pdf
from paragraphs import combine, list_start
from typeset import break_lines

KEY='PaperEditFlows'

def records(page):
    kind,data=page.parent.xref_get_key(page.xref,KEY)
    if kind!='string' or len(data)>500000:return []
    try:
        groups=json.loads(data)
        if not isinstance(groups,list):return []
        return [g for g in groups if isinstance(g,list) and 2<=len(g)<=500 and
                all(isinstance(r,list) and len(r)==4 and
                    all(type(v) in (int,float) and math.isfinite(v) for v in r[:3])
                    and isinstance(r[3],str) and len(r[3])<=128 and not r[3].strip() for r in g)]
    except (ValueError,RecursionError,OverflowError):
        return []

def recover(page,blocks):
    groups=records(page)
    if not groups:return [],blocks
    remaining=list(blocks)
    saved=[]
    for g in groups:
        lines=[]
        for x,base,end,_ in g:
            hits=[b for b in remaining if abs(b.box.x0-x)<1.5 and
                  abs(b.box.y0+b.baseline-base)<1.5 and abs(b.box.x1-end)<max(3,b.size*.85)]
            if len(hits)!=1 or any(hits[0] is b for b in lines):break
            if lines and base-lines[-1].box.y0-lines[-1].baseline>4*max(hits[0].size,lines[-1].size):break
            if lines and base<=lines[-1].box.y0+lines[-1].baseline:break
            lines.append(hits[0])
        else:
            saved.append(combine(lines,[r[3] for r in g[1:]]))
            used={id(b) for b in lines}
            remaining=[b for b in remaining if id(b) not in used]
    return saved,remaining

def remember(page,src,members,text,top):
    old=records(page)
    groups=[g for g in old if not any((src+(-1,-1,1,1)).contains(pdf.Point(x,y)) for x,y,_,_ in g)]
    rows=[]
    last=0
    for start,line,box in members:
        if not line.strip():continue
        lead=len(line)-len(line.lstrip())
        gap=text[last:start+lead] if rows else ''
        if gap.strip() or len(gap)>128:return
        rows.append([round(box.x0,3),round(box.y0+top,3),round(box.x1,3),gap])
        last=start+len(line.rstrip())
    if 2<=len(rows)<=500:groups.append(rows)
    if groups!=old:
        data=json.dumps(groups,separators=(',',':'))
        if len(data)<500000:
            page.parent.xref_set_key(page.xref,KEY,pdf.get_pdf_str(data) if groups else 'null')

def validate(page,origin,members,top,size):
    if not members:return
    bounds=[]
    for _,line,r in members:
        if not line.strip():continue
        ink=pdf.Rect(r.x0,r.y0+top-.8*size,r.x1,r.y0+top+.15*size)
        if not (page.rect+(-.3,-.3,.3,.3)).contains(ink):
            raise OverflowError('文字超出页面，请移动文本框或调整宽度。')
        bounds.append(ink)
    own=origin.areas or (origin.box,)
    for group in page.get_text('dict',flags=0)['blocks']:
        for row in group.get('lines',()):
            for s in row['spans']:
                if not s['text'].strip():continue
                r=pdf.Rect(s['bbox'])
                if origin.kind!='add' and any((r&a).get_area()>.55*r.get_area() for a in own):continue
                base=s['origin'][1]
                ink=pdf.Rect(r.x0,base-.77*s['size'],r.x1,base+.12*s['size'])
                if any((ink&a).get_area()>.5 for a in bounds):
                    raise OverflowError('会盖住其他文字，请拖动绿色手柄移到留白处，或拉宽文本框。')

def layout(page,origin,text,metric,size,target=None,alignment=None,report=None):
    if len(text)>60000:raise ValueError('单次修改请控制在 6 万字以内。')
    r=pdf.Rect(target if target is not None else origin.box)
    from paragraph_flow import right_edge,push
    indent=0.
    if len(origin.members)>1 and list_start(text) and not alignment:
        indent=max(0.,min(origin.members[1][2].x0-origin.members[0][2].x0,2.8*size))
    top=(origin.baseline/origin.size if origin.baseline and origin.size else .84)*size
    step=size*origin.leading
    if not text.strip():return r,[],top,()
    for ch in set(text)-{' ','\n'}:
        if not metric.has_glyph(ord(ch)):
            raise ValueError('当前字体缺少字符「'+ch+'」，请改用其他字体。')
    if target is not None:
        from geometry_edit import protected
        if protected(page,(origin.box,r)):
            raise ValueError('原位置或目标位置有链接、批注或表单，请避开这些区域。')
    def wrap(width):
        if width-indent<size*.5:raise OverflowError('文本框太窄，请向右拖动白色方块。')
        return break_lines(text,metric,size,width,indent)
    if target is None and not origin.members:
        rows=wrap(right_edge(page,origin)-r.x0)
    else:rows=wrap(r.width)
    # If just one row was edited and its new text fits, keep every original
    # soft break. Deleting a letter must not pull up the next line's first word.
    if (target is None and origin.members and '\n' not in text and '\n' not in origin.text
            and abs(size-origin.size)<.051 and abs(len(text)-len(origin.text))<40):
        delta=len(text)-len(origin.text)
        old=origin.text
        for idx,(pos,line,box) in enumerate(origin.members):
            end=pos+len(line)
            if text[:pos]!=old[:pos] or text[end+delta:]!=old[end:]:continue
            changed=text[pos:end+delta]
            if (changed.strip() and metric.text_length(changed,fontsize=size)<=r.x1-box.x0+.2
                    and all(metric.text_length(t,fontsize=size)<=r.x1-b.x0+.4
                            for j,(_,t,b) in enumerate(origin.members) if j!=idx)):
                rows=[changed if j==idx else t for j,(_,t,_) in enumerate(origin.members)]
                break
    # Appending at the end must never pull a word from a previous line.
    if (target is None and origin.members and len(origin.members)>1 and text.startswith(origin.text)
            and not alignment and abs(size-origin.size)<.051):
        start,_,last=origin.members[-1]
        indent=max(0,last.x0-r.x0)
        rows=[t for _,t,_ in origin.members[:-1]]+break_lines(text[start:],metric,size,r.x1-last.x0)
    # A move must not turn into a re-wrap because of a rounding difference in font metrics.
    retain=(target is not None and abs(r.width-origin.box.width)<.25 and
            text==origin.text and abs(size-origin.size)<.051 and origin.members and not alignment)
    if retain:rows=[t for _,t,_ in origin.members]
    if (target is not None and not origin.members and text==origin.text and '\n' not in text
            and abs(r.width-origin.box.width)<.25 and abs(size-origin.size)<.051):
        rows=[text]
    needed=top+(.20 if rows and not rows[-1] else .16)*size+(len(rows)-1)*step
    r.y1=max(r.y1,r.y0+needed)
    if r.y1>page.rect.y1+.5:raise OverflowError('下方已到页边，请向上移动、拉宽文本框或选择「自动续页」。')
    members=map_rows(text,rows,r,top,size,origin.leading,alignment,metric,indent,
                     origin if retain else None,target is not None)
    if target is None and (len(rows)>max(1,len(origin.members)) or
                           (size>origin.size+.1 and r.y1>origin.box.y1+1)):
        push(page,origin,members,size,top,report)
    validate(page,origin,members,top,size)
    return r,rows,top,members

def map_rows(text,rows,r,top,size,leading,alignment,metric,indent=0.,retain=None,fixed=False):
    step=leading*size
    members=[];pos=0
    for i,line in enumerate(rows):
        if retain:pos=retain.members[i][0]
        else:
            while pos<len(text) and text[pos]==' ' and not text.startswith(line,pos):pos+=1
        if not text.startswith(line,pos):raise ValueError('断行位置异常，请调整框宽。')
        x=r.x0+(indent if i else 0.)
        if retain:x=r.x0+retain.members[i][2].x0-retain.box.x0
        y=r.y0+i*step
        w=metric.text_length(line,fontsize=size)
        if fixed and w>r.x1-x+.6 and not retain and len(rows)>1:
            raise OverflowError('文本框太窄，请拖动左右白色方块加宽。')
        if alignment in ('center','right'):x+=max(0,r.x1-x-w)*(.5 if alignment=='center' else 1.)
        members.append((pos,line,pdf.Rect(x,y,x+w,y+top+.2*size)))
        pos+=len(line)
        if text[pos:pos+1]=='\n':pos+=1
        r.x1=max(r.x1,x+w)
    return tuple(members)
