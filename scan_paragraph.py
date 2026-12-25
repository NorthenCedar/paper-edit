"""Scan paragraph layout shared by the input overlay, PDF preview and apply."""
from dataclasses import dataclass,field,replace
from difflib import SequenceMatcher
from io import BytesIO
import numpy as np
from PIL import Image
import pymupdf as pdf

import flow_edit,ink_session,scan_match,scan_slots
from engine import font,render,erase_text
from paper_text import Row,qtpos
from typeset import break_lines


@dataclass
class Plan:
    frame:pdf.Rect
    rows:list
    source:tuple
    # Original scan crops and freshly matched glyphs are kept separate so
    # tuning a new run never modifies the neighbouring scanned pixels.
    wipes:list=field(default_factory=list)
    images:list=field(default_factory=list)
    lines:list=field(default_factory=list)
    error:str=''
    soft:set=field(default_factory=set)

    def draft(self,h):
        from PySide6.QtGui import QColor,QImage
        h.liveFrame=pdf.Rect(self.frame)
        h.inline.setRows(self.rows)
        h.pic=h.base
        wipes=[(r,QColor(*color)) for r,color in self.wipes]
        images=[(QImage.fromData(png),r.x0,r.y0,r.width,r.height) for r,png,*_ in self.images]
        h.scanDraft=wipes,[],images

    def write(self,page,model,report):
        if self.error:raise OverflowError(self.error)
        if report is not None:
            report.update(box=self.frame,visual_rows=self.rows,rows=len(self.rows),
                          reason='保留原字迹 · 段内换行',align='left')
        if not self.wipes and not self.images:return
        hidden=[r.box for r in self.source if r.source.startswith('PaperScan:')]
        if hidden:erase_text(page,replace(self.source[0],areas=tuple(hidden)))
        for rect,color in self.wipes:
            page.draw_rect(rect,color=None,fill=tuple(c/255 for c in color))
        for rect,png,origin,part,used,made in self.images:
            if origin is None:ink_session.place_image(page,rect,png)
            else:ink_session.insert(page,rect,png,model,origin,part,origin.size)
            if report is not None:
                report['reused']=report.get('reused',0)+used
                report['synthesized']=report.get('synthesized',0)+made
        members=[];logical=''
        for row,text,mapped,hard in self.lines:
            if hard:logical+='\n'
            if text.strip():
                scan_slots._search(page,row,text,mapped)
                members.append((len(logical),text,row.box))
            logical+=text
        if self.lines:
            if self.source:
                src=pdf.Rect(self.source[0].box)
                for r in self.source[1:]:src|=r.box
            else:
                src=pdf.Rect(self.frame)
            flow_edit.remember(page,src,members,logical,self.lines[0][0].baseline)


def _center(row):
    return (row.top+row.bottom)*.5


def _step(lines,rows):
    steps=[]
    for a,b,u,v in zip(lines,lines[1:],rows,rows[1:]):
        dy=_center(v)-_center(u)
        if (abs(a.size-b.size)<.1*b.size and abs(a.box.x0-b.box.x0)<b.size
                and 1.05*b.size<=dy<=2.35*b.size):steps.append(dy)
    if steps:return float(np.median(steps))
    return lines[-1].size*max(1.2,min(2.3,lines[-1].leading))


def _empty_or_text(text,positions,width,metric,size):
    """Retain actual input offsets, even for blank lines and skipped wrap spaces."""
    cursor=0
    for i,para in enumerate(text.split('\n')):
        lines=break_lines(para,metric,size,width)
        for j,line in enumerate(lines):
            while text[cursor:cursor+1]==' ' and not text.startswith(line,cursor):cursor+=1
            if not text.startswith(line,cursor):raise ValueError('断行位置异常，请调整框宽。')
            yield line,positions[cursor:cursor+len(line)+1],bool(i and not j)
            cursor+=len(line)
        cursor+=1


def _protected(page,rect):
    if (any(a.rect.intersects(rect) for a in page.annots()) or any(a.rect.intersects(rect) for a in page.widgets())
            or any(a['from'].intersects(rect) for a in page.get_links())):
        raise OverflowError('新行遇到链接、批注或表单，请调整选框。')


def _check_blank(page,rect):
    if rect.is_empty:return
    if not page.rect.contains(rect):raise OverflowError('已到页边，请拉宽选框或选择「自动续页」。')
    _protected(page,rect)
    a,z,_,_=render(page,min(4.,1500/max(1.,rect.width)),rect)
    if min(a.shape[:2])<2:return
    delta=abs(a.astype(float)-np.median(a.reshape(-1,3),axis=0))
    if (delta.max(axis=2)>36).sum()>max(3,z*z*.4):
        raise OverflowError('下一行已有内容，请拉宽选框或选择「适应原框」。')


def _layout(page,block,rows,model,text,start,extend):
    lines=block.region_lines
    append_only=start>=len(lines)
    ref_idx=len(lines)-1 if append_only else start
    first=lines[ref_idx]
    size=first.size
    step=_step(lines,rows)
    metric=font(first.family)
    offset=sum(len(r.text)+1 for r in lines[:start])
    old='' if append_only else block.text[offset:]
    new=text[offset:]
    x=rows[ref_idx].stops[0][1]
    base=first.box.y0+first.baseline
    top=base-rows[ref_idx].top
    height=rows[ref_idx].bottom-rows[ref_idx].top
    width=max(r.stops[-1][1]-x for r in rows[ref_idx:])
    width=max(width,block.box.x1-x,*(metric.text_length(l.text,fontsize=size)+.5 for l in lines[ref_idx:]),2*size)
    if append_only:
        limit=page.rect.x1-x-max(5,min(22,x*.4))
        width=max(width,min(limit,max(r.stops[-1][1]-x for r in rows)))
    elif extend:
        # Shift+Enter after typing beyond the old right edge must not push
        # that already visible suffix down a second time.
        limit=page.rect.x1-x-max(5,min(22,x*.4))
        width=max(width,min(limit,metric.text_length(new.split('\n',1)[0],fontsize=size)))
    result=Plan(pdf.Rect(block.box),list(rows) if append_only else rows[:start],() if append_only else lines[start:])
    # Physical scan lines may flow together. A newline typed by the user
    # always starts a fresh line, including at the very end of the document.
    if len(text)>60000:raise OverflowError('单次修改请控制在 6 万字以内。')
    if append_only:
        compact=new
        positions=[offset+i for i in range(len(new))]+[offset+len(new)]
        origins={}
        soft=set()
    else:
        compact,positions,origins,soft=_match(page,lines[start:],old,new,offset,rows[start:])
    result.soft={qtpos(text,i) for i in soft}
    for k,(line,ids,hard) in enumerate(_empty_or_text(compact,positions,width,metric,size)):
        if append_only:
            dy=step*(k+1)
            hard=True if k==0 else hard
        else:
            dy=(_center(rows[start+k])-_center(rows[start]) if start+k<len(rows)
                else _center(rows[-1])-_center(rows[start])+step*(start+k-len(rows)+1))
        y=base+dy
        if y-top+height>page.rect.y1:raise OverflowError('下方已到页边，请选择「自动续页」。')
        pen=x
        stops=[(qtpos(text,ids[0]),pen)]
        for j,c in enumerate(line):
            advance=metric.text_length(c,fontsize=size)
            if advance<=0 or not metric.has_glyph(ord(c),fallback=0):return
            pen+=advance
            stops.append((qtpos(text,ids[j+1]),pen))
        mapped=Row(y-top,y-top+height,stops)
        rect=pdf.Rect(x,mapped.top,max(x+1,pen),mapped.bottom)
        result.frame|=rect+(-.3,-.5,2.5,1.)
        result.rows.append(mapped)
        result.lines.append((replace(first,box=rect,baseline=top,text=line),line,mapped,hard))
    result.frame&=page.rect
    _compose(page,result,model,() if append_only else rows[start:],origins,text,all_lines=lines)
    return result


def _match(page,lines,old,new,offset,rows):
    # A hard return survives saving and reopening a searchable scan.
    hard=[(x,y) for group in flow_edit.records(page) for x,y,_,gap in group if '\n' in gap]
    origins={}
    breaks=set()
    pos=0
    for i,r in enumerate(lines):
        for j in range(len(r.text)):origins[pos+j]=(i,j)
        pos+=len(r.text)
        if i+1<len(lines) and _joinable(r,lines[i+1],rows[i],rows[i+1]):
            nxt=lines[i+1]
            if not any(abs(nxt.box.x0-x)<1 and abs(nxt.box.y0+nxt.baseline-y)<1 for x,y in hard):
                breaks.add(pos)
        pos+=1
    inherited=set();links={}
    for a,b,n in SequenceMatcher(None,old,new,autojunk=False).get_matching_blocks():
        for j in range(n):
            if a+j in breaks and n>1:inherited.add(b+j)
            elif a+j in origins:links[offset+b+j]=origins[a+j]
    ids=[i for i in range(len(new)) if i not in inherited]
    return (''.join(new[i] for i in ids),[offset+i for i in ids]+[offset+len(new)],
            links,{offset+i for i in inherited})


def _joinable(a,b,u,v):
    return (a.family==b.family and abs(a.size-b.size)<b.size*.08 and
            abs(u.stops[0][1]-v.stops[0][1])<.55*b.size and
            1.05*b.size<_center(v)-_center(u)<2.35*b.size and
            not a.text.rstrip().endswith(('：',':')) and len(a.text)>=4)


def prepare(h):
    b=h.active
    if (b.kind!='ocr' or b.cell is not None or not b.region_lines or len(h.originalRows)!=len(b.region_lines)
            or h.flow.currentText()!='智能排版' or h.alignment.currentIndex() or h.blendCheck.isChecked()
            or h.family.currentText()!=b.family or abs(h.fontSize.value()-b.size)>.051 or h.color!=b.color
            or h.inkPreview is not None or abs(h.angleSpin.value())>=1.8
            or (h._boxResized and not h.expandedScan())):return
    lines=b.region_lines
    import region_edit
    if region_edit._same_row_region(b):return
    text=h.box.toPlainText()
    if not text or text==b.text:return
    if text.startswith(b.text) and not text[len(b.text):].strip('\n'):
        # Even on a scan without usable font samples, pressing Enter doesn't
        # require touching the image or inferring a glyph from an empty row.
        rows=list(h.originalRows)
        step=_step(lines,rows)
        frame=pdf.Rect(b.box)
        for i in range(len(text)-len(b.text)):
            last=rows[-1]
            if last.bottom+step>h.page.rect.y1:
                return Plan(frame,rows,(),error='下方已到页边，请选择「自动续页」。')
            rows.append(Row(last.top+step,last.bottom+step,[(last.stops[-1][0]+1,rows[-1].stops[0][1])]))
            frame.y1=min(h.page.rect.y1,max(frame.y1,rows[-1].bottom+1))
        return Plan(frame,rows,())
    if not h.scanMatch.samples:return
    parts=text.split('\n')
    start=0
    while start<min(len(lines),len(parts)) and lines[start].text==parts[start]:start+=1
    append_only=start==len(lines) and len(parts)>len(lines)
    if not append_only:
        start=min(start,len(lines)-1,len(parts)-1)
    extend=(not append_only) and start==len(lines)-1 and len(parts[start])>len(lines[start].text)
    if len(parts)==len(lines):
        if len(lines[start].text)==len(parts[start]):return
        if start+1==len(lines):
            # Retain the familiar horizontal extension within clear margins.
            # Once it wraps, copy any displaced original glyphs to the new row.
            x=h.originalRows[start].stops[0][1]
            if len(lines)<2 or font(b.family).text_length(parts[start],fontsize=b.size)<=h.page.rect.x1-x-max(5,min(22,x*.4)):return
        elif not _joinable(lines[start],lines[start+1],h.originalRows[start],h.originalRows[start+1]):return
    import text_format
    if text_format.styles(h.box) or b.styles:return
    check_lines=lines if append_only else lines[start:]
    if any(r.kind!='ocr' or r.cell is not None or abs(r.angle)>=1.8 for r in check_lines):return
    if any(len(r.stops)!=len(l.text)+1 for l,r in zip(lines,h.originalRows)):return
    if not any(l.scan_grid or l.source.startswith('PaperScan:') for l in lines):return
    try:return _layout(h.page,b,h.originalRows,h.scanMatch,text,start,extend)
    except OverflowError as e:
        return Plan(pdf.Rect(b.box),h.originalRows,(),error=str(e))


def _band(row):
    # Hidden PDF font bounds can end above the bottom of the visible raster.
    base=row.box.y0+row.baseline
    return min(row.box.y0,base-.82*row.size),max(row.box.y1,base+.29*row.size)


def _compose(page,plan,model,original,origins,text,all_lines=()):
    """Keep stationary characters in the source image. Copy moving runs
    before any wipe, so even overlapping line moves preserve their ink."""
    from native_spans import _fragments
    source=plan.source
    resolution=next((s.resolution for s in model.samples.values() if s.resolution),0)
    # Match Python character indices with Qt cursor positions once.
    links={qtpos(text,i):pair for i,pair in origins.items()}
    stationary=set()
    for k,(row,line,mapped,_) in enumerate(plan.lines):
        if k<len(source):
            prev=source[k]
            if abs(row.box.x0-original[k].stops[0][1])>row.size*.25:
                raise OverflowError('这些文字分属不同栏，请分栏编辑。')
            edge=max(prev.box.x1,original[k].stops[-1][1])
        else:edge=row.box.x0
        if line.strip() and row.box.x1>edge+.01:
            y0,y1=_band(row)
            _check_blank(page,pdf.Rect(edge,y0,row.box.x1,y1))
        for j,c in enumerate(line):
            if k>=len(source) or j>=len(source[k].text):continue
            if (source[k].text[j]==c and
                    all(abs(original[k].stops[n][1]-mapped.stops[n][1])<.1 for n in (j,j+1))):
                stationary.add((k,j))
    for i,r in enumerate(source):
        entries=_fragments(page,r.box)
        if entries and (not r.source.startswith('PaperScan:') or any(s.get('alpha',255) for _,_,s in entries)):
            raise OverflowError('扫描区域内还有其他文字层，请缩小选区。')
        j=0
        while j<len(r.text):
            if (i,j) in stationary:
                j+=1;continue
            first=j
            while j<len(r.text) and (i,j) not in stationary:j+=1
            xs=original[i].stops
            y0,y1=_band(r)
            x0=min(xs[first][1],r.box.x0) if first==0 else xs[first][1]
            x1=max(xs[j][1],r.box.x1) if j==len(r.text) else min(xs[j][1],r.box.x1)
            rect=pdf.Rect(x0,y0,x1,y1)&page.rect
            if rect.is_empty:continue
            _protected(page,rect)
            a=render(page,3,rect)[0]
            border=a[[0,-1]].reshape(-1,3)
            color=np.median(border,axis=0)
            if np.percentile(abs(border-color),82)>28 or np.percentile(abs(a-color),50)>26:
                raise OverflowError('这行的底图较复杂，无法安全移动原字。请缩小选区或使用「适应原框」。')
            plan.wipes.append((rect,tuple(map(int,color))))
    for k,(row,line,mapped,_) in enumerate(plan.lines):
        xs=mapped.stops
        j=0
        while j<len(line):
            if (k,j) in stationary:
                j+=1;continue
            start=j
            pair=links.get(xs[j][0])
            j+=1
            while j<len(line) and (k,j) not in stationary:
                other=links.get(xs[j][0])
                if other!=((pair[0],pair[1]+j-start) if pair else None):break
                j+=1
            part=line[start:j]
            if not part.strip():continue
            x=xs[start][1]
            if pair:
                i,col=pair
                src=source[i]
                sample=model.samples.get(scan_match.key(src))
                a=original[i].stops[col][1]
                b=original[i].stops[col+len(part)][1]
                z=sample.resolution if sample and sample.resolution else resolution
                if z and abs(b-a-xs[j][1]+x)<.1:
                    y0,y1=_band(src)
                    clip=pdf.Rect(a,y0,min(b,src.box.x1),y1)&page.rect
                    if not clip.is_empty:
                        pixels,z,ox,oy=render(page,z,clip)
                        dy=mapped.top-original[i].top
                        left=(ox+round((x-a)*z))/z
                        top=(oy+round(dy*z))/z
                        box=pdf.Rect(left,top,left+pixels.shape[1]/z,top+pixels.shape[0]/z)
                        buf=BytesIO()
                        Image.fromarray(pixels).save(buf,format='PNG',compress_level=1)
                        plan.images.append((box,buf.getvalue(),None,part,len(part),0))
                        continue
            origin=source[min(k,len(source)-1)] if source else all_lines[-1]
            data=model.raster(origin,part,origin.size)
            if not data:
                cands=(source[0],*all_lines) if source else all_lines
                for cand in cands:
                    data=model.raster(cand,part,origin.size)
                    if data:
                        origin=cand;break
            if not data:raise OverflowError('无法匹配这行的原字迹，请调整选区或选择「适应原框」。')
            png,w,h,dy,used,made=data
            cy=mapped.top+row.baseline+dy
            box=model.placed(origin,pdf.Rect(x,cy-h/2,xs[j][1],cy+h/2))
            plan.images.append((box,png,origin,part,used,made))
