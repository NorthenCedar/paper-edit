"""Extend a scanned line over verified blank paper and retain its original ink."""
import pymupdf as pdf
import line_tail
import rich
from typeset import break_lines


def blank_width(page,x,limit,y,size):
    """Largest clear horizontal run, stopping at ink, links and the page edge."""
    if y-size<0 or y+.27*size>page.rect.y1 or limit<=x:return 0.
    if line_tail._room(page,x,limit,y,size,full=True):return limit-x
    lo,hi=x,limit
    while hi-lo>.35:
        mid=(hi+lo)*.5
        if line_tail._room(page,x,mid,y,size,full=True):lo=mid
        else:hi=mid
    return max(0.,lo-x-.15*size)


def plan(page,row,suffix,x,y,metric,size,initial=0.):
    """First visual line has less space than the remaining soft wraps."""
    if len(suffix)>60000:raise ValueError('单次修改请控制在 6 万字以内。')
    margin=max(5,min(22,row.box.x0*.4))
    right=page.rect.x1-margin
    start=row.box.x0+row.ink_offset
    step=max(1.23,min(row.leading,1.55))*size
    parts=[];pos=0
    while pos<len(suffix):
        room=initial+blank_width(page,x+initial,right,y,size)
        initial=0.
        # Use the same word and punctuation boundaries as PDF text editing.
        # Bound the lookahead even when a very long paragraph is pasted.
        sample=suffix[pos:pos+max(128,int(room/size*10)+32)]
        line=break_lines(sample,metric,size,room)[0] if room>.2*size else ''
        if metric.text_length(line,fontsize=size)>room+.12:line=''
        if not line and parts:raise OverflowError('下方有原文或已到页边。可选「适应原框」缩字，或拉宽选框。')
        if line and line!=sample and sample[len(line)]==' ':
            while len(line)<len(sample) and sample[len(line)]==' ' and metric.text_length(sample[:len(line)+1],fontsize=size)<=room:
                line+=' '
        parts.append((pos,line,x,y))
        pos+=len(line)
        x=start;y+=step
    return parts


def redraw(page,row,text,metric,size):
    """Reflow one changed OCR line. Only its original rectangle may contain ink."""
    from flow_edit import validate
    if any(not metric.has_glyph(ord(c)) for c in set(text)-{' '}):
        raise ValueError('当前字体缺字，请切换字体。')
    top=row.baseline or size*.84
    x=row.box.x0+row.ink_offset
    y=row.box.y0+top
    parts=plan(page,row,text,x,y,metric,size,max(0,row.box.x1-x))
    members=[]
    frame=pdf.Rect(row.box)
    for offset,line,left,base in parts:
        right=left+metric.text_length(line,fontsize=size)
        rect=pdf.Rect(left,base-top,right,base+size*.22)
        members.append((offset,line,rect))
        frame|=rect
    validate(page,row,members,top,size)
    return frame,[line for _,line,_,_ in parts],top,tuple(members)


def extend(page,row,new,kept,style,background,scan_match=None,report=None):
    from engine import font
    from paper_text import positions
    from region_edit import _styles
    size=row.size
    mapped=positions(page,row)[0]
    y=row.box.y0+row.baseline if row.baseline else mapped.bottom-.08*size
    x=mapped.stops[-1][1]+(0 if row.scan_grid or row.source.startswith('PaperScan:') else size*.045)
    metric=font(row.family)
    suffix=new[len(kept):]
    parts=plan(page,row,suffix,x,y,metric,size)
    _,first,_,_=parts[0]
    if first:
        end=len(kept)+len(first)
        rect,stops=line_tail.append(page,row,new[:end],kept,_styles(style,0,end),background,scan_match,report)
    else:
        rect=pdf.Rect(row.box)
        stops=mapped.top,mapped.bottom,mapped.stops
        line_tail._searchable_prefix(page,row,kept,mapped,x,y)
    result=[(0,kept+first,rect,stops)]
    for pos,line,left,base in parts[1:]:
        offset=len(kept)+pos
        content,marks=rich.normalize(line,_styles(style,offset,offset+len(line)))
        fitted=scan_match and not marks and scan_match.draw(page,row,content,left,base,size,report)
        rich.Painter(content,marks,row.family).draw(page,content,left,base,size,row.color,invisible=bool(fitted))
        pen=left;edges=[(0,pen)];n=0
        for c in line:
            pen+=metric.text_length(c,fontsize=size)
            n+=1+(ord(c)>65535)
            edges.append((n,pen))
        rect=pdf.Rect(left,base-size*.86,pen,base+size*.20)
        result.append((offset,line,rect,(rect.y0,rect.y1,edges)))
    # Keep only geometry and soft boundaries in the PDF, never the OCR text.
    import flow_edit
    members=[]
    for offset,line,r,(t,b,edges) in result:
        box=pdf.Rect(r)
        box.x0=edges[0][1]
        if offset==0:box.y0=y-size*.86
        members.append((offset,line,box))
    flow_edit.remember(page,row.box,members,new,size*.86)
    return result
