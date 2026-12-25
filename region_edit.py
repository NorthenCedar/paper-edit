"""Fixed visual lines for a rectangular selection. A box is not a paragraph."""
from dataclasses import replace
import pymupdf as pdf
import rich
import line_tail,scan_suffix,scan_slots


def native_region(lines, frame, images):
    chosen=[]
    for l in lines:
        coverage=(l.box & frame).get_area()/max(.001,l.box.get_area())
        if coverage<.1:continue
        if coverage<.86 or '\n' in l.text:return None
        chosen.append(l)
    if sum(len(l.text.strip())>1 for l in chosen)<2:return None
    # Mixed image/text selections still need recognition.
    if any((a.box&frame).get_area()>.3*frame.get_area() for a in images):return None
    return group(chosen)


def group(lines):
    lines=sorted(lines,key=lambda l:(l.box.y0+l.box.height*.5,l.box.x0))
    # Same-baseline markers may be independent PDF drawing operations.
    ordered=[]
    for l in lines:
        if ordered:
            prev=ordered[-1]
            if abs((prev.box.y0+prev.box.y1-l.box.y0-l.box.y1)/2)<.35*min(prev.size,l.size) and l.box.x1<=prev.box.x0:
                ordered.insert(-1,l)
                continue
        ordered.append(l)
    base=max(ordered,key=lambda l:len(l.text.strip()))
    members=[];styles=[];offset=0
    frame=pdf.Rect(base.box)
    for line in ordered:
        frame|=line.box
        members.append((offset,line.text,line.box))
        styles.extend(rich.shifted(line.styles,offset))
        offset+=len(line.text)+1
    return replace(base,box=frame,text='\n'.join(l.text for l in ordered),
                   areas=tuple(l.box for l in ordered),members=tuple(members),
                   styles=tuple(styles),region_lines=tuple(ordered),angle=0.,quad=())


def dot_box(page,row,text):
    """Locate only the terminal dot, regardless of OCR margin or hidden text."""
    import cv2
    from engine import render,ink_mask
    if not text or row.text!=text+'.' or abs(row.angle)>=1.8:return None
    r=row.box
    if r.is_empty or row.size<1:return None
    # Some OCR boxes overlap the preceding line. Discard its disconnected ink.
    clip=pdf.Rect(max(r.x0,r.x1-5*row.size),r.y0,r.x1,r.y1)
    arr,z,x,y=render(page,min(8.,180/max(1,r.height)),clip)
    if min(arr.shape[:2])<6:return None
    mask,contrast=ink_mask(arr)
    em=z*row.size
    baseline=(r.y0+row.baseline)*z-y if row.baseline else mask.shape[0]*.77
    # A stronger threshold separates antialiased punctuation from the last letter.
    for m in (mask,(contrast>max(12.,contrast.max()*.42)).astype('uint8')):
        stats=cv2.connectedComponentsWithStats(m)[2][1:]
        parts=[tuple(map(int,s)) for s in stats if s[4]>=max(3,.001*em*em)
               and s[1]+s[3]>baseline-.52*em and s[1]<baseline+.18*em]
        if len(parts)<2:continue
        parts.sort(key=lambda s:s[0]+s[2])
        a,b,w,h,area=parts[-1]
        gap=a-parts[-2][0]-parts[-2][2]
        if not (.035*em<=min(w,h) and max(w,h)<.31*em and .44<w/h<2
                and area>.33*w*h and abs(b+h-baseline)<.27*em
                and a+w>mask.shape[1]-2*em and 1<=gap<.52*em):continue
        if any(i<a+w and i+k>a for i,j,k,m,n in parts[:-1]):continue
        pad=min(max(1,round(.05*em)),gap//2)
        edge=max(2,round(.065*em))
        return pdf.Rect((a+x-pad)/z,(b+y-edge)/z,(a+w+x+edge)/z,(b+h+y+edge)/z)&r
    return None


def erase_dot(page,row,dot,background):
    """Remove a matching PDF glyph as well as any underlying raster ink."""
    from engine import repair
    from native_spans import _fragments,_remove_tail
    entries=_fragments(page,row.box)
    nearby=[(r,g) for r,g,_ in entries if r.intersects(dot) and not g['c'].isspace()]
    if nearby:
        raw=''.join(g['c'] for _,g,_ in entries)
        if (len(nearby)==1 and raw.endswith(('.','·','•','\ufffd'))
                and entries[-1][0]==nearby[0][0]
                and _remove_tail(page,row,raw,row.box,0,len(raw)-1,len(raw),None)):
            return
        raise ValueError('句号与其他文字重叠，请缩小框选范围后再试。')
    # Sample above the stop: on a small antialiased dot the patch border
    # itself can be mostly ink and lead to grey smears on uniform paper.
    from engine import render
    import numpy as np
    band=pdf.Rect(dot.x0,max(row.box.y0,dot.y0-row.size*.38),dot.x1,dot.y0)
    if band.height>1:
        paper=render(page,6,band)[0].reshape(-1,3)
        color=np.median(paper,axis=0)
        if np.percentile(abs(paper-color),90)<8:
            page.draw_rect(dot,color=None,fill=tuple((color/255).tolist()))
            return
    repair(page,dot,background)


def _styles(styles,start,end):
    return tuple((max(a,start)-start,min(b,end)-start,f,c)
                 for a,b,f,c in styles if max(a,start)<min(b,end))


def _marks(text,styles):
    return rich.normalize(text,styles)[1] or [(0,None)]*len(text)


def _same_row_region(block):
    lines=block.region_lines
    if len(lines)<2:return False
    ref=lines[0]
    cy0=(ref.box.y0+ref.box.y1)*.5
    return all(abs((l.box.y0+l.box.y1)*.5-cy0)<.65*max(l.size,ref.size) for l in lines[1:])


def keeps_lines(block,text,flow,custom_box=False,alignment=None,angle=None):
    if block.kind=='ocr' and flow=='适应原框':return False
    slot_edit=scan_slots.indices(block,text) or (len(block.region_lines)==1 and scan_slots.middle(block.region_lines[0],text))
    if (len(block.region_lines)==1 and not block.source.startswith("PaperScan:") and not scan_suffix.original_cut(block,text) and not slot_edit and block.text!=text+'.' and not (
            block.kind=='ocr' and flow=='智能排版' and len(text)>len(block.text))
            and line_tail.prefix(block.text,text) is None):return False
    n_new=text.count('\n')+1
    n_old=len(block.region_lines)
    short_same_row=n_new<n_old and _same_row_region(block)
    return (bool(block.region_lines) and not custom_box and not alignment
            and abs(angle or 0)<1.8 and flow!='自动续页'
            and (n_new==n_old or short_same_row))


def changes(block,text,family,size,color,styles,blend):
    parts=text.split('\n')
    n_old=len(block.region_lines)
    if len(parts)<n_old and _same_row_region(block):
        parts=parts+['']*(n_old-len(parts))
    offset=0
    for i,(old,new) in enumerate(zip(block.region_lines,parts,strict=True)):
        style=_styles(styles,offset,offset+len(new))
        face=old.family if family==block.family else family
        pt=old.size if abs(size-block.size)<.051 else size
        ink=old.color if color==block.color else color
        original=(face==old.family and ink==old.color and pt==old.size and not blend)
        original_style=original and _marks(new,style)==_marks(old.text,old.styles)[:len(new)]
        if not (original_style and old.text==new):
            yield i,old,new,style,face,pt,ink,original_style
        offset+=len(new)+1


def fixed_lines(doc,index,block,text,family,size,color,flow,background,report,styles,blend,patches,scan_match=None):
    from engine import edit
    bounds=[pdf.Rect(l.box) for l in block.region_lines]
    touched=0;tails={};wrapped={}
    for i,old,new,style,face,pt,ink,original in changes(block,text,family,size,color,styles,blend):
        touched+=1
        mapped=None
        patch=patches.get(i) if isinstance(patches,dict) else None
        if (scan_match and not style and not old.styles and not blend and flow in ('智能排版','固定字号')
                and face==old.family and pt==old.size and ink==old.color):
            slots=scan_slots.apply(doc[index],scan_match,old,new,patch,background,report)
            if slots:
                tails[i]=slots
                bounds[i].x1=slots[2][-1][1]
                continue
        if scan_suffix.eligible(old,new,style,face,pt,ink,flow,blend):
            restored=scan_suffix.restore(doc[index],old,new,scan_match,background,patches.get(i) if isinstance(patches,dict) else None)
            if restored:
                old,mapped=restored
                pt=old.size
                if new==old.text:
                    bounds[i],tails[i]=old.box,(mapped.top,mapped.bottom,mapped.stops)
                    continue
        kept=line_tail.eligible(old,new,style,face,pt,ink,flow,blend)
        if kept is not None:
            try:
                bounds[i],tails[i]=line_tail.append(doc[index],old,new,kept,style,background,scan_match,report,mapped)
            except OverflowError:
                if old.kind!='ocr' or kept!=old.text or flow!='智能排版':raise
                from scan_flow import extend
                wrapped[i]=extend(doc[index],old,new,kept,style,background,scan_match,report)
            continue
        dot=None
        if old.kind=='ocr' and original and background in ('智能修复','快速修补','纯色'):
            dot=dot_box(doc[index],old,new)
            if dot is None and old.text==new+'.' and len(new)>3 and any(c.isascii() and c.isalpha() for c in new):
                raise ValueError('无法单独定位句号，已保留原排版。请用「擦除区域」只框住句号。')
        if dot is not None:
            erase_dot(doc[index],old,dot,background)
            bounds[i].x1=dot.x0
            continue
        info={}
        _,extra=edit(doc,index,old,new,face,pt,ink,flow,background,patch,
                     report=info,styles=style,blend=blend,scan_match=scan_match,
                     scan_line=old.kind=='ocr' and len(new)>len(old.text) and not blend)
        if report is not None:
            for field in ('reused','synthesized'):
                if field in info:report[field]=report.get(field,0)+info[field]
        if info.get('scan_wrap'):
            from paper_text import preview_rows
            rows=preview_rows(doc[index],info['box'],new,info['rows'])
            wrapped[i]=[]
            for k,(start,line,rect) in enumerate(info['preserved_members']):
                stops=None
                if rows:
                    from text_format import qtpos
                    visual=rows[k]
                    stops=(visual.top,visual.bottom,[(n-qtpos(new,start),x) for n,x in visual.stops])
                wrapped[i].append((start,line,rect,stops))
            continue
        if extra or info.get('rows',0)>1:
            raise OverflowError('这行文字超出原位，请缩短内容，或使用「改文字」重新排版。')
        bounds[i]=info.get('box',old.box)
        if info.get('preserved_members'):bounds[i]=info['preserved_members'][0][2]
    if report is not None:
        fixed=tails;tails={}
        frame=pdf.Rect(block.box)
        members=[];offset=0
        visible_parts=text.split('\n')
        for i,(new,r) in enumerate(zip(visible_parts,bounds[:len(visible_parts)],strict=True)):
            if i in wrapped:
                for start,line,rect,stops in wrapped[i]:
                    frame|=rect
                    if stops:tails[len(members)]=stops
                    members.append((offset+start,line,rect))
            else:
                if i in fixed:tails[len(members)]=fixed[i]
                frame|=r
                members.append((offset,new,r))
            offset+=len(new)+1
        if tails:
            frame.x1=max(frame.x1,min(doc[index].rect.x1,max(row[2][-1][1] for row in tails.values())+2.5))
            report['tail_rows']=tails
        report.update(reason='原字号自动换行' if wrapped else f'保留原排版 · 修改 {touched} 行',align='left',box=frame,
                      size=size,rows=len(members),preserved_members=tuple(members))
    return size,0
