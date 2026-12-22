"""Change the structure of one ruled table without changing its outer footprint."""
import numpy as np
import cv2
import pymupdf as pdf
from dataclasses import replace
from statistics import median
import cells

def matrix(rects,selected):
    if not rects:raise ValueError('请先选择有清晰框线的单元格。')
    group=[min(rects,key=lambda a:abs(a.x0-selected.x0)+abs(a.y0-selected.y0))]
    if abs(group[0].x0-selected.x0)+abs(group[0].y0-selected.y0)>4:
        raise ValueError('修改后表格定位已变化，请重新选择单元格。')
    todo=[a for a in rects if a!=group[0]]
    for a in group:
        for b in todo[:]:
            side=min(abs(a.x0-b.x1),abs(b.x0-a.x1))<3.6 and min(a.y1,b.y1)-max(a.y0,b.y0)>4
            end=min(abs(a.y0-b.y1),abs(b.y0-a.y1))<3.6 and min(a.x1,b.x1)-max(a.x0,b.x0)>4
            if side or end:group.append(b);todo.remove(b)
        if len(group)>500:raise ValueError('单表超过 500 格，请分表后再调整行列。')
    rows=[]
    for a in sorted(group,key=lambda r:r.y0):
        if not rows or abs(rows[-1][0].y0-a.y0)>2:rows.append([])
        rows[-1].append(a)
    for row in rows:row.sort(key=lambda r:r.x0)
    for i,row in enumerate(rows):
        if len(row)!=len(rows[0]) or any(abs(a.y1-row[0].y1)>2 or abs(a.x0-b.x0)>2 or abs(a.x1-b.x1)>2 or
            (j and abs(a.x0-row[j-1].x1)>3.6) or (i and abs(a.y0-rows[i-1][j].y1)>3.6)
            for j,(a,b) in enumerate(zip(row,rows[0]))):
            raise ValueError('检测到合并单元格或不完整框线。为保留版式，请只编辑格内文字。')
    ri,ci=next((i,j) for i,row in enumerate(rows) for j,a in enumerate(row) if a==group[0])
    return rows,ri,ci

def boundaries(lines):
    pad=median([b.x0-a.x1 for a,b in zip(lines,lines[1:])])*.5 if len(lines)>1 else .75
    return [lines[0].x0-pad]+[(a.x1+b.x0)*.5 for a,b in zip(lines,lines[1:])]+[lines[-1].x1+pad]

def axis(edges,at,change):
    ids=list(range(len(edges)-1))
    size=np.diff(edges).tolist()
    if change=='delete':
        if len(ids)<=1:raise ValueError('至少要保留一行一列。')
        ids.pop(at);size.pop(at)
    if change in ('before','after'):
        k=at+int(change=='after')
        ids.insert(k,None);size.insert(k,size[at])
    pos=np.array([0.]+list(np.cumsum(size)))
    return ids,edges[0]+pos*(edges[-1]-edges[0])/pos[-1]

def revise(doc,index,rects,selected,vertical,change,position=None):
    from engine import native,render,layout,fontpath,FONTS,local_alias,rgb,faces,font
    page=doc[index]
    rows,ri,ci=matrix(rects,selected)
    oldx=boundaries(rows[0])
    oldy=boundaries([pdf.Rect(r[0].y0,0,r[0].y1,1) for r in rows])
    xs,X=axis(oldx,ci,None if vertical else change)
    ys,Y=axis(oldy,ri,change if vertical else None)
    if change=='resize':
        axis_pos=Y if vertical else X
        edge=ri+1 if vertical else ci+1
        if edge>=len(axis_pos)-1 or position is None:raise ValueError('请拖动表格内部的分隔线。')
        axis_pos[edge]=position
    if len(xs)*len(ys)<2:raise ValueError('为保留表格识别，请至少保留两个单元格。')
    if min(np.diff(X))<20 or min(np.diff(Y))<13:raise ValueError('原表空间不足，请减少行列或先扩展原表。')
    frame=pdf.Rect(X[0],Y[0],X[-1],Y[-1])&page.rect
    targets=[a.rect for a in page.annots()]+[a.rect for a in page.widgets()]+[pdf.Rect(a['from']) for a in page.get_links() if a.get('from')]
    if any(a.intersects(frame) for a in targets) or any(a.type[0]==pdf.PDF_ANNOT_REDACT for a in page.annots()):
        raise ValueError('表格涉及批注、链接、表单或待处理的涂黑标记，无法安全移动。')
    lines=[b for b in native(page) if b.box.intersects(frame)]
    if any(s.get('type')==3 and pdf.Rect(s['bbox']).intersects(frame) for s in page.get_texttrace()):
        raise ValueError('检测到隐藏文字层。为避免扫描文字重复，请只编辑单元格。')
    owners={}
    for b in lines:
        hit=[(i,j) for i,row in enumerate(rows) for j,cell in enumerate(row) if cells.inside(cell,b)]
        if len(hit)!=1 or (b.box & rows[hit[0][0]][hit[0][1]]).get_area()<.90*b.box.get_area():
            raise ValueError('有文字跨越单元格边界，已保留原表。')
        owners.setdefault(hit[0],[]).append(b)
    for span in page.get_text('dict',flags=0)['blocks']:
        for line in span.get('lines',[]):
            if line['dir'][0]<.999 and pdf.Rect(line['bbox']).intersects(frame):
                raise ValueError('表格含有旋转文字，暂不支持调整行列。')
    # Read stroke appearance before removing native text. Later the original
    # table remains clipped under the replacement for images and vector art.
    z=min(4,3200/max(frame.width,frame.height))
    before,z,ox,oy=render(page,z,frame)
    def cut(arr,r):
        return arr[max(0,round(r.y0*z-oy)):round(r.y1*z-oy),max(0,round(r.x0*z-ox)):round(r.x1*z-ox)]
    strokes=[p for p in page.get_drawings() if p.get('color') and
        (abs(p['rect'].width-frame.width)<3 or abs(p['rect'].height-frame.height)<3)
        and (frame+(-2,-2,2,2)).contains(p['rect'])]
    if strokes:
        stroke=strokes[0]['color'];thick=max(.35,min(2,strokes[0]['width'] or .7))
    else:
        samples=np.concatenate([before[0],before[-1],before[:,0],before[:,-1]])
        stroke=tuple(np.percentile(samples,20,axis=0)/255);thick=.85
        if min(stroke)>.79:stroke=(.46,.52,.5)
    # Erase only PDF text, retain original backgrounds for sampling.
    resources={}
    for b in lines:
        if b.source not in resources:
            try:resources[b.source]=faces.original_codes(page,b)
            except (ValueError,RuntimeError,ZeroDivisionError):resources[b.source]=None
        rr=pdf.Rect(b.box);rr.y0+=rr.height*.32;rr.y1-=b.box.height*.32
        page.add_redact_annot(rr,fill=False,cross_out=False)
    if lines:page.apply_redactions(images=0,graphics=0,text=0)
    base=render(page,z,frame)[0] if lines else before
    page.draw_rect(frame,color=None,fill=(1,1,1))
    for i,u in enumerate(ys):
        for j,v in enumerate(xs):
            dest=pdf.Rect(X[j],Y[i],X[j+1],Y[i+1])
            new=u is None or v is None
            src=rows[u if u is not None else ri][v if v is not None else ci]
            tile=cut(base,src)
            if min(tile.shape[:2])<3:raise ValueError('单元格太小，无法保留内容。')
            pixels=tile.reshape(-1,3)[::max(1,tile.size//9000)]
            background=np.median(pixels,axis=0)
            page.draw_rect(dest,color=None,fill=tuple(background/255))
            if new:continue
            # Preserve scanned ink, illustrations and other non-text details.
            if np.max(np.abs(tile.astype('int16')-background))>8:
                # Keep scan glyphs at their native scale when the ink, with
                # its own padding, fits the new cell without moving the grid.
                margin=dest+(.72,.72,-.72,-.72)
                area=src
                ink=np.max(np.abs(tile.astype('int16')-background),axis=2)>16
                yy,xx=np.where(ink)
                if len(xx)>0:
                    l=max(0,xx.min()-2);r=min(tile.shape[1],xx.max()+3)
                    t=max(0,yy.min()-2);b=min(tile.shape[0],yy.max()+3)
                    if (r-l)*(b-t)<.8*tile.shape[0]*tile.shape[1]:
                        tile=tile[t:b,l:r]
                        area=pdf.Rect(src.x0+l/z,src.y0+t/z,src.x0+r/z,src.y0+b/z)
                ok,buf=cv2.imencode('.png',tile[:,:,::-1])
                if not ok:raise ValueError('无法保留表格背景。')
                scale=min(1,margin.width/area.width,margin.height/area.height)
                width=area.width*scale;height=area.height*scale
                dx=margin.width*((area.x0+area.x1)*.5-src.x0)/src.width-width*.5
                dy=margin.height*((area.y0+area.y1)*.5-src.y0)/src.height-height*.5
                l=margin.x0+max(0,min(dx,margin.width-width))
                t=margin.y0+max(0,min(dy,margin.height-height))
                page.insert_image((float(l),float(t),float(l+width),float(t+height)),stream=buf.tobytes(),keep_proportion=False)
            content=owners.get((u,v),[])
            if not content:continue
            sx=dest.width/src.width;sy=dest.height/src.height
            for b in content:
                face=font(b.family)
                length=face.text_length(b.text,fontsize=b.size)
                if not length:continue
                ratio=min(1,(dest.width-4)/length,(dest.height-3)/b.box.height)
                if len(content)>1:ratio=min(ratio,sy)
                if any(a is not b and abs(a.box.y0-b.box.y0)<b.size*.6 for a in content):ratio=min(ratio,sx)
                size=b.size*ratio
                if size<min(5.5,b.size):raise ValueError('格内文字将过小，请精简内容后再试。')
                align=cells.align(src,b.box)
                x=dest.x0+(b.box.x0-src.x0)*sx
                if align=='center':x=dest.x0+(dest.width-length*ratio)/2
                elif align=='right':x=dest.x1-(src.x1-b.box.x1)*sx-length*ratio
                x=max(dest.x0+1.5,min(x,dest.x1-1.5-length*ratio))
                cy=dest.y0+((b.box.y0+b.box.y1)*.5-src.y0)*sy
                cy=max(dest.y0+size*.5+1,min(cy,dest.y1-size*.5-1))
                y=cy+(b.baseline-b.box.height*.5)*ratio
                if b.styles:
                    import rich
                    rich.Painter(*rich.normalize(b.text,b.styles),b.family).draw(page,b.text,x,y,size,b.color,resources[b.source])
                elif not faces.draw_exact(page,resources[b.source],b.text,x,y,size,b.color,length*ratio):
                    layout(replace(b,box=dest,baseline=0),b.text,b.family,size,'固定字号')
                    page.insert_text((x,y),b.text,fontname=local_alias(page,list(FONTS).index(b.family)),
                                     fontfile=fontpath(b.family),fontsize=size,color=rgb(b.color))
    grid=page.new_shape()
    for x in X:grid.draw_line((x,Y[0]),(x,Y[-1]))
    for y in Y:grid.draw_line((X[0],y),(X[-1],y))
    grid.finish(color=stroke,width=thick,closePath=False)
    grid.commit()
    detected=cells.locate(page)
    expected=len(xs)*len(ys)
    if sum((a.tl+a.br)*.5 in frame for a in detected)!=expected:
        raise ValueError('新表格边框无法可靠识别，已保留原表。')
    focus=None
    if change in ('before','after'):
        a=ys.index(None) if vertical else ri
        b=ci if vertical else xs.index(None)
        focus=((X[b]+X[b+1])/2,(Y[a]+Y[a+1])/2)
    return len(ys),len(xs),focus
