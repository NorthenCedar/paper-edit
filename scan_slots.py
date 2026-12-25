"""Measure CJK advances independently of punctuation's visible ink."""
from io import BytesIO
import numpy as np
import pymupdf as pdf
from PIL import Image
from dataclasses import replace

MARKS='，。！？、：；（）《》“”‘’「」『』【】〔〕…—～·'


def measure(page,row,glyphs,x,z):
    from scan_match import han
    if (row.cell is not None or len(glyphs)!=len(row.text)
            or any(not han(c) and c not in MARKS for c in row.text)):return (),0.
    centers=[(i+.5,(g['x0']+g['x1']+2*x)/(2*z)) for i,g in enumerate(glyphs) if han(g['char'])]
    if len(centers)<4:return (),0.
    pitch,left=map(float,np.polyfit(*zip(*centers),1))
    if not .86*row.size<pitch<1.16*row.size:return (),0.
    resolution=0.
    for im in page.get_image_info():
        box=pdf.Rect(im['bbox'])
        if not box.contains(row.box) or box.width<=0 or box.height<=0:continue
        a,b,c,d,_,_=im['transform']
        if a<=0 or d<=0 or abs(b)+abs(c)>.01:continue
        r=im['width']/box.width
        if abs(im['height']/box.height-r)>.01*r or not 14<=r*pitch<=128:continue
        snapped=round(r*pitch)/r
        if abs(snapped-pitch)*len(glyphs)<.06*pitch:
            pitch=snapped
            left=box.x0+round(np.median([u-i*pitch-box.x0 for i,u in centers])*r)/r
            resolution=r
        break
    if any(abs(u-left-i*pitch)>.14*pitch for i,u in centers):return (),0.
    for i,g in enumerate(glyphs):
        start=left+i*pitch
        if (g['x0']+x)/z<start-.02*pitch or (g['x1']+x)/z>start+1.02*pitch:return (),0.
    if left<page.rect.x0 or left+pitch*len(glyphs)>page.rect.x1:return (),0.
    return (left,pitch),resolution


def indices(row,new):
    from scan_match import han
    from scan_suffix import terminal_mark
    if (row.kind!='ocr' or not row.baseline or row.score<.9 or len(row.text)!=len(new)
            or row.cell is not None or row.styles or row.text==new or terminal_mark(row.text,new)):return ()
    ids=[i for i,(a,b) in enumerate(zip(row.text,new)) if a!=b]
    if len(ids)>24 or any(ord(c)>65535 for c in new):return ()
    if not all(han(c) or c in MARKS or (c.isascii() and c.isprintable())
               for i in ids for c in (new[i],row.text[i])):return ()
    return ids


def middle(row,new):
    old=row.text
    return (row.kind=='ocr' and row.scan_grid and row.score>=.9 and row.baseline
            and not row.styles and row.cell is None and new and len(new)!=len(old)
            and old[-1]==new[-1] and not old.startswith(new) and not new.startswith(old)
            and '\n' not in new)


def shift(page,model,row,new,mapped):
    """On plain paper, move the unchanged suffix at source resolution."""
    from engine import render,font
    from scan_match import key
    from line_tail import _room
    if not middle(row,new):return
    s=model.samples.get(key(row))
    if not s or not s.native:return
    old=row.text
    i=0
    while old[i]==new[i]:i+=1
    n=0
    while n<min(len(old),len(new))-i and old[-1-n]==new[-1-n]:n+=1
    if not n or max(len(new),len(old))-i-n>24:return
    part=new[i:len(new)-n]
    left,pitch=row.scan_grid
    if len(mapped.stops)!=len(old)+1 or any(abs(x-left-j*pitch)>.04 for j,(_,x) in enumerate(mapped.stops)):return
    face=font(row.family)
    if any(not face.has_glyph(ord(c),fallback=0) or not c.isprintable() for c in new):return
    widths=[face.text_length(c,fontsize=row.size) for c in part]
    start=left+i*pitch
    source=left+(len(old)-n)*pitch
    dx=start+sum(widths)-source
    z=s.resolution
    if abs(dx*z-round(dx*z))>.01 or abs(source*z-round(source*z))>.01:return
    end=left+len(old)*pitch
    if dx>0 and not _room(page,row.box.x1,end+dx,row.box.y0+row.baseline,row.size,full=True):return
    # Only move ink from an isolated, uniform row. Never carry a nearby
    # border, annotation or a second column along with the copied pixels.
    box=pdf.Rect(start,row.box.y0,min(row.box.x1,end),row.box.y1)
    if box.is_empty or any(a.rect.intersects(box) for a in page.annots()):return
    if any(a.rect.intersects(box) for a in page.widgets()) or any(a['from'].intersects(box) for a in page.get_links()):return
    a,actual,x,y=render(page,z,box)
    if abs(actual-z)>.001 or abs(start*z-x)>.01:return
    border=a[[0,-1]].reshape(-1,3)
    paper=np.median(border,axis=0)
    if np.percentile(abs(border-paper),95)>21 or np.percentile(abs(a-paper),55)>23:return
    begin=round(source*z)-x
    if not 0<=begin<a.shape[1]:return
    offset=round(sum(widths)*z)
    moved=np.empty((len(a),a.shape[1]+max(0,round(dx*z)),3),np.uint8)
    moved[:]=paper
    moved[:,offset:offset+a.shape[1]-begin]=a[:,begin:]
    buf=BytesIO()
    Image.fromarray(moved).save(buf,format='PNG',compress_level=1)
    rect=pdf.Rect(x/z,y/z,(x+moved.shape[1])/z,(y+len(a))/z)
    edits=[(None,rect,buf.getvalue(),0,0,None)]
    if part.strip():
        data=model.raster(row,part,row.size)
        if not data:return
        png,w,h,dy,used,made=data
        cy=row.box.y0+row.baseline+dy
        glyph=model.placed(row,pdf.Rect(start,cy-h/2,start+w,cy+h/2))
        edits.append((None,glyph,png,used,made,part))
    edges=[left+j*pitch for j in range(i+1)]
    for width in widths:edges.append(edges[-1]+width)
    edges.extend([end+dx-j*pitch for j in reversed(range(n))])
    first=mapped.stops[0][0]
    return edits,replace(mapped,stops=[(first+j,u) for j,u in enumerate(edges)])


def tiles(model,row,new,mapped):
    """Preflight every replacement before touching the page."""
    from engine import font
    ids=indices(row,new)
    if not ids or len(mapped.stops)!=len(new)+1:return
    face=font(row.family)
    if not all(face.has_glyph(ord(c),fallback=0) and face.text_length(c,fontsize=1)>0 for c in new):return
    if any(a[1]>=b[1] for a,b in zip(mapped.stops,mapped.stops[1:])):return
    edits=[]
    for i in ids:
        x,right=mapped.stops[i][1],mapped.stops[i+1][1]
        old_width=face.text_length(row.text[i],fontsize=row.size)
        width=right-x
        if not (.8*old_width<=width<=1.24*old_width or
                (row.source.startswith('PaperScan:') and abs(width-row.size)<.1*row.size)):return
        data=model.raster(row,new[i],row.size)
        if not data:return
        png,w,h,dy,used,made=data
        if w>width*1.24:return
        y=row.box.y0+row.baseline+dy
        wipe=pdf.Rect(x,row.box.y0,right,row.box.y1)&row.box
        glyph=model.placed(row,pdf.Rect(x,y-h/2,min(x+w,right),y+h/2))
        if wipe.is_empty or glyph.y0<row.box.y0-.55 or glyph.y1>row.box.y1+.55:return
        edits.append((wipe,glyph,png,used,made,new[i]))
    return edits


def _search(page,row,new,mapped):
    """Preserve exact advances, including a narrow mark in a full-width slot."""
    from engine import font,fontpath,FONTS,local_alias,rgb
    from scan_match import mark
    face=font(row.family)
    base=row.box.y0+row.baseline
    xs=[x for _,x in mapped.stops]
    alias=local_alias(page,list(FONTS).index(row.family))
    start=0
    for i,ch in enumerate(new):
        if i==start:scale=(xs[i+1]-xs[i])/face.text_length(ch,fontsize=row.size)
        if i+1<len(new) and abs((xs[i+2]-xs[i+1])-scale*face.text_length(new[i+1],fontsize=row.size))<.002:continue
        pt=pdf.Point(xs[start],base)
        page.insert_text(pt,new[start:i+1],fontname=alias,fontfile=fontpath(row.family),
                         fontsize=row.size,color=rgb(row.color),render_mode=3,morph=(pt,pdf.Matrix(scale,1)))
        mark(page,xs[start],xs[i+1],base)
        start=i+1
    mark(page,xs[0],xs[-1],base)


def apply(page,model,row,new,patch,background,report):
    from engine import erase_text,repair
    from ink_session import insert
    from native_spans import _fragments
    from paper_text import positions
    if not indices(row,new) and not middle(row,new):return
    mapped=positions(page,row)[0]
    shifted=shift(page,model,row,new,mapped)
    if shifted:edits,mapped=shifted
    else:edits=tiles(model,row,new,mapped)
    if not edits:return
    entries=_fragments(page,row.box)
    if entries:
        if (not row.source.startswith('PaperScan:') or any(s.get('alpha',255) for _,_,s in entries)
                or ''.join(c['c'] for _,c,_ in entries)!=row.text):return
        # Only our invisible layer is replaced. The original scan stays untouched.
        erase_text(page,row)
    clean=Image.open(BytesIO(patch[0])).convert('RGB') if patch and not shifted else None
    for rect,glyph,png,used,made,char in edits:
        if char is None:
            page.insert_image(glyph,stream=png,keep_proportion=False)
            continue
        if clean:
            scale=clean.width/row.box.width
            a,b=[round((u-row.box.x0)*scale) for u in (rect.x0,rect.x1)]
            buf=BytesIO()
            clean.crop((a,0,max(a+1,b),clean.height)).save(buf,format='PNG')
            page.insert_image(rect,stream=buf.getvalue(),keep_proportion=False)
        elif rect is not None:repair(page,rect,background)
        insert(page,glyph,png,model,row,char,row.size)
        if report is not None:
            report['reused']=report.get('reused',0)+used
            report['synthesized']=report.get('synthesized',0)+made
    _search(page,row,new,mapped)
    return mapped.top,mapped.bottom,mapped.stops


def _recover_grid(page,row,s):
    """Verify a regular grid from several distant glyphs when two strokes
    were merged or one glyph was split during segmentation."""
    from engine import render
    from scan_match import han,_face
    import cv2 as cv
    n=len(row.text)
    if (row.cell is not None or row.source.startswith('PaperScan:') or n<7
            or any(not han(c) and c not in MARKS for c in row.text)):return
    indices=[i for i,c in enumerate(row.text) if han(c)]
    if len(indices)<6:return
    for im in page.get_image_info():
        box=pdf.Rect(im['bbox'])
        if not box.contains(row.box) or box.is_empty:continue
        a,b,c,d,_,_=im['transform']
        if a<=0 or d<=0 or abs(b)+abs(c)>.01:continue
        z=im['width']/box.width
        if abs(im['height']/box.height-z)<.01*z:break
    else:return
    if not 16<=row.size*z<=100 or row.box.width*z>3300:return
    a,actual,x,_=render(page,z,row.box)
    if abs(actual-z)>.001 or min(a.shape[:2])<12:return
    paper=np.median(a[[0,-1]].reshape(-1,3),axis=0)
    ink=np.linalg.norm(a.astype(np.float32)-paper,axis=2).astype(np.float32)
    # The OCR rectangle ends at visible ink, including narrow final marks.
    estimate=round(row.box.width*z/(n-(.58 if row.text[-1] in '。！？、，：；' else 0)))
    picked=[indices[i] for i in np.linspace(0,len(indices)-1,min(9,len(indices)),dtype=int)]
    best=None
    for px in range(estimate-2,estimate+3):
        if not .86*row.size*z<px<1.16*row.size*z:continue
        f=_face(s.family,px)
        hits=[]
        for i in picked:
            mask=f.getmask(row.text[i],mode='L')
            w,h=mask.size
            if min(w,h)<.52*px or h>len(ink):continue
            left=max(0,round((i-.38)*px))
            cell=ink[:,left:round((i+1.38)*px)]
            if cell.shape[1]<w:continue
            m=np.asarray(mask,dtype=np.float32).reshape(h,w)
            _,score,_,(dx,dy)=cv.minMaxLoc(cv.matchTemplate(cell,m,cv.TM_CCORR_NORMED))
            if score<.88:continue
            l,t,*_=f.getbbox(row.text[i],anchor='ls')
            hits.append((i,x+left+dx-l-i*px,dy-t,score))
        if len(hits)<5:continue
        origin,base=np.median([h[1:3] for h in hits],axis=0)
        consistent=[h for h in hits if abs(h[1]-origin)<=1 and abs(h[2]-base)<=1]
        if len(consistent)<5 or consistent[-1][0]-consistent[0][0]<.6*(n-1):continue
        origin=round(float(origin))
        if origin/z<page.rect.x0 or (origin+n*px)/z>page.rect.x1:continue
        score=sum(h[3] for h in consistent)
        if best is None or score>best[0]:best=score,(origin/z,px/z)
    if best:return replace(s,grid=best[1],resolution=z)


def calibrate(page,row,s):
    """Check how well the matched font reproduces actual scanner pixels.

    A font rasterized at scanner resolution already includes its hinting and
    antialiasing. Use it only when several measured glyphs agree on placement.
    """
    import cv2 as cv
    from engine import render
    from scan_match import han,_face,_weighted_mask
    if not s.grid:
        candidate=_recover_grid(page,row,s)
        if candidate:
            result=calibrate(page,row,candidate)
            if result.native:return result
        return s
    z=s.resolution
    if not z or row.box.width*z>3600:return s
    left,pitch=s.grid
    px=round(pitch*z)
    f=_face(s.family,px)
    a,actual,x,y=render(page,z,row.box)
    if abs(actual-z)>.001:return s
    paper=np.median(a[[0,-1]].reshape(-1,3),axis=0)
    delta=a.astype(np.float32)-paper
    levels=np.linalg.norm(delta,axis=2)
    core=np.median(a[levels>=np.percentile(levels,99.2)],axis=0)
    vector=core-paper
    if np.linalg.norm(vector)<50:return s
    alpha=np.uint8(np.clip(delta@vector/(vector@vector),0,1)*255)
    alpha[alpha<16]=0
    # The median ink centre can be one or two pixels off the actual origin,
    # especially in brush lettering. Measure a shared shift, never move
    # individual characters independently.
    radius=min(2,px//24+1)
    offsets={}
    for i,ch in enumerate(row.text):
        if not han(ch):continue
        mask=f.getmask(ch,mode='L')
        if min(mask.size)<px*.52:continue
        glyph=np.array(mask,dtype=np.uint8).reshape(mask.size[::-1])
        l,t,_,_=f.getbbox(ch,anchor='ls')
        start=round((left+i*pitch)*z)-x+l
        h,w=glyph.shape
        lo=max(0,start-radius)
        hi=min(alpha.shape[1],start+w+radius)
        if hi-lo<w or h>len(alpha):continue
        cell=alpha[:,lo:hi]
        scores=cv.matchTemplate(cell,glyph,cv.TM_CCORR_NORMED)
        for u in range(scores.shape[1]):
            j=int(scores[:,u].argmax())
            score=scores[j,u]
            if score<.87:continue
            offsets.setdefault(lo+u-start,[]).append((float(score),(i,j-t,glyph,cell[j:j+h,u:u+w])))
    shift=0
    if offsets:
        def confidence(k):
            return sum(v-.87 for v,_ in offsets.get(k,()))
        best=max(offsets,key=confidence)
        hits=offsets[best]
        if (best and len(hits)>=max(3,.65*sum(han(c) for c in row.text))
                and np.median([v for v,_ in hits])>.94
                and confidence(best)>confidence(0)+.07
                and left+best/z>=page.rect.x0 and left+best/z+pitch*len(row.text)<=page.rect.x1):
            shift=best
            left+=shift/z
    pairs=[p for _,p in offsets.get(shift,())]
    if len(pairs)<max(3,.55*len(s.glyphs)):return s
    base=round(float(np.median([j for _,j,_,_ in pairs])))
    pairs=[p for p in pairs if abs(p[1]-base)<=1]
    if len({row.text[i] for i,_,_,_ in pairs})<3:return s
    # Match stroke coverage and softness together, rejecting isolated OCR errors.
    def loss(weight,sigma):
        errors=[]
        for _,_,glyph,target in pairs[:6]:
            m=_weighted_mask(glyph,weight)
            if sigma:m=cv.GaussianBlur(m,(0,0),sigma,borderType=cv.BORDER_CONSTANT)
            errors.append(np.mean(np.abs(m.astype(float)-target)))
        return float(np.median(errors))
    weight,sigma=min(((v,g) for v in (1.,.94,1.06,.86,1.14) for g in (0.,.45,.75,1.1)),
                     key=lambda p:loss(*p))
    # At small sizes a one-pixel hinting difference covers more of the cell.
    # Require agreement across most of the line before relaxing the cutoff.
    small=px<=32 and len(pairs)>=max(8,.75*sum(han(c) for c in row.text))
    if loss(weight,sigma)>(22 if small else 20):return s
    # Refine small blur values using measured edge energy. The pixel error
    # alone can favor sharper strokes when a hinted glyph shifts by one pixel.
    if sigma<=.45:
        def edge(a):
            a=np.pad(a.astype(np.float32),1)
            return np.sqrt(sum(np.square(np.diff(a,axis=i)).sum() for i in (0,1))
                           /max(1.,np.square(a).sum()))
        probe=[(_weighted_mask(g,weight),edge(t)) for _,_,g,t in pairs[:8]]
        def mismatch(blur):
            ratios=[edge(cv.GaussianBlur(m,(0,0),blur,borderType=cv.BORDER_CONSTANT)
                         if blur else m)/max(.01,target) for m,target in probe]
            return abs(float(np.median(ratios))-1)
        sigma=min((0.,.34,.37,.4,.43,.45),key=mismatch)
    # Keep each verified glyph's bearing in its physical cell. Centering a
    # cropped bounding box shifts asymmetric characters by one or more pixels.
    glyphs={};bearings={}
    verified={p[0] for p in pairs}
    for i,c in enumerate(row.text):
        if c in glyphs or i not in verified:continue
        start=round((left+i*pitch)*z)-x
        if start<0 or start+px>alpha.shape[1]:continue
        target=alpha[:,start:start+px]
        u,v,w,h=cv.boundingRect(target)
        if w and h:
            glyphs[c]=target[v:v+h,u:u+w].copy()
            bearings[c]=(u,v-base)
    if len(glyphs)<3:return s
    top=min(v for _,v in bearings.values())
    bottom=max(v+glyphs[c].shape[0] for c,(_,v) in bearings.items())
    if bottom-top>px:return s
    # Identify the physical baseline instead of using the OCR box bottom.
    baseline=(base+y)/z-row.box.y0-row.baseline
    return replace(s,z=z,grid=(left,pitch),weight=weight,sigma=sigma,glyphs=glyphs,native=(px,baseline),
                   bearings=bearings,height=(bottom-top)/z,center=baseline+(top+bottom)/(2*z),
                   color=tuple(map(int,core)))
