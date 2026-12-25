"""Per-selection scan samples. No source bitmaps are written to the history or disk."""
from dataclasses import dataclass,replace,field
from functools import lru_cache
from io import BytesIO
import json,math
import cv2 as cv
import numpy as np
from PIL import Image,ImageFont
import glyph_cutout
import local_fonts
from engine import FONTS,pdf,fontpath,font,render


def layers(page):
    kind,data=page.parent.xref_get_key(page.xref,'PaperEditScanInk')
    if kind!='string' or len(data)>150000:return []
    try:
        rows=json.loads(data)
        if not isinstance(rows,list):return []
        return [r for r in rows[-1500:] if isinstance(r,list) and len(r)==3 and
                all(type(n) in (int,float) and math.isfinite(n) for n in r)]
    except (ValueError,OverflowError,RecursionError):return []


def mark(page,left,right,base):
    rows=layers(page)
    item=[round(float(n),3) for n in (left,right,base)]
    if item in rows:rows.remove(item)
    rows.append(item)
    page.parent.xref_set_key(page.xref,'PaperEditScanInk',pdf.get_pdf_str(json.dumps(rows[-1500:])))


def stamped(spans,rows):
    # Only the editor's own image runs have a matching baseline and both edges.
    return any(abs(s['origin'][1]-base)<.3 and abs(s['bbox'][0]-left)<.6 and
               abs(s['bbox'][2]-right)<1.1 for s in spans for left,right,base in rows)


def han(c):
    return '\u3400'<=c<='\u9fff'


def key(b):
    return tuple(b.box),b.text


@lru_cache(36)
def _face(name,px=64):
    return ImageFont.truetype(fontpath(name),px)


@lru_cache(1000)
def _mask(name,c):
    mask=_face(name).getmask(c,mode='L')
    a=np.asarray(mask,dtype=np.uint8).reshape(mask.size[::-1])
    r=cv.boundingRect(a)
    x,y,w,h=r
    if not w or not h:return None
    return a[y:y+h,x:x+w].copy()


def normalized(a):
    img=cv.resize(a,(36,36),interpolation=cv.INTER_AREA)
    return cv.GaussianBlur(img,(5,5),.95).astype(np.float32)/255.


def rank(samples,prior):
    """Compare like characters, robust to one misread symbol or a bad split."""
    chars=list(samples)[:6]
    cjk=han(chars[0])
    target=np.stack([normalized(samples[ch]) for ch in chars])
    scores=[]
    for name in tuple(FONTS):
        if name in local_fonts.entries:
            if not local_fonts.supports(name,chars):continue
        elif local_fonts.is_cjk(name)!=cjk:continue
        try:
            masks=[_mask(name,ch) for ch in chars]
            if any(m is None for m in masks):continue
            rendered=np.stack([normalized(m) for m in masks])
            error=np.abs(target-rendered).mean((1,2))
            score=float(np.median(error)*.6+error.mean()*.4)
            if not cjk:
                # A square silhouette alone confuses narrow and regular faces.
                ratios=[abs(math.log(a.shape[1]*m.shape[0]/(a.shape[0]*m.shape[1])))
                        for a,m in zip((samples[ch] for ch in chars),masks)]
                score+=.18*min(.4,float(np.median(ratios)))
            scores.append((score,name))
        except (OSError,ValueError):continue
    scores.sort()
    if not scores:return [prior]
    # Do not automatically change a face on a weak match.
    names=[name for _,name in scores]
    if len(chars)<3 or scores[0][0]>.23:
        names=[prior]+[f for f in names if f!=prior]
    return names


@dataclass
class Sample:
    family:str
    glyphs:dict
    height:float
    center:float
    color:tuple
    sigma:float
    grain:float
    z:float
    choices:list
    weight:float
    scale:float=0.
    grid:tuple=()
    resolution:float=0.
    native:tuple=()
    bearings:dict=field(default_factory=dict)
    cell_top:int|None=None
    sampling:int=1


def _residual_blur(coverage):
    """Estimate only the *extra* softening needed after resizing and PDF filtering."""
    dx=np.abs(np.diff(coverage,axis=1))[:-1,:]
    dy=np.abs(np.diff(coverage,axis=0))[:,:-1]
    edge=np.maximum(dx,dy)
    values=edge[edge>.05]
    if len(values)<24:return 0.
    # A unit step convolved with a Gaussian has peak slope 1/(sqrt(2*pi)*sigma).
    # Remove variance already contributed by scan sampling, the glyph mask and
    # downsampling for display. Crisp originals should not receive a second blur.
    slope=max(.1,float(np.percentile(values,95)))
    return min(1.35,math.sqrt(max(0.,(.399/slope)**2-1.02**2)))


def _calibrate(samples,face,height):
    """Measure like-for-like ink, excluding the faint JPEG fringe on either side."""
    scales=[];pairs=[]
    for ch,source in list(samples.items())[:12]:
        mask=_mask(face,ch)
        if mask is None:continue
        if han(ch):
            _,_,w,h=cv.boundingRect((source>=72).astype('uint8'))
            _,_,mw,mh=cv.boundingRect((mask>=72).astype('uint8'))
            if min(mw,mh,w,h)<3:continue
            scales.extend((w/mw,h/mh))
        pairs.append((source,mask))
    if len(scales)<6:
        ratios=[a.mean()/max(1.,m.mean()) for a,m in pairs]
        return 0.,float(np.clip(np.median(ratios) if ratios else 1.,.8,1.22))
    factor=float(np.clip(np.median(scales),.88*height/58.24,1.08*height/58.24))
    # Use actual coverage, not the density of a box including background.
    ratios=[a.sum()/max(1.,m.sum()*factor**2) for a,m in pairs]
    return factor,float(np.clip(np.median(ratios),.8,1.22))



def _stats(a):
    # The same characters are measured on both sides. Normalizing the area
    # alone would mistake blur for heavy strokes.
    a=np.pad(a.astype(np.float32)/255.,3)
    area=max(1.,float(a.sum()))
    dx=np.diff(a,axis=1);dy=np.diff(a,axis=0)
    perimeter=max(1.,float(np.abs(dx).sum()+np.abs(dy).sum()))
    edge=float((dx*dx).sum()+(dy*dy).sum())/perimeter
    _,_,w,h=cv.boundingRect((a>.30).astype('uint8'))
    return np.array([w,h,area,area/perimeter,edge],float)


def _optical_fit(samples,face,scale,weight,sigma):
    """Fit local size, pen width and edge softness against observed glyphs.

    Simulate the image sampler before comparing. Small coordinate searches
    avoid penalizing one damaged/misrecognized glyph too heavily.
    """
    pairs=[]
    for c,target in samples.items():
        if len(pairs)>=5:break
        raw=_mask(face,c)
        if raw is not None and min(target.shape)>=12 and min(raw.shape)>6:
            pairs.append((raw,_stats(target)))
    if len(pairs)<3:return scale,weight,sigma
    base=scale or float(np.median([m[1]/r.shape[0] for r,m in pairs]))
    if not .12<base<4:return scale,weight,sigma
    def cost(s,w,g):
        losses=[]
        for raw,target in pairs:
            h,l=raw.shape
            a=cv.resize(raw,(max(2,round(l*s)),max(2,round(h*s))),interpolation=cv.INTER_AREA)
            a=_weighted_mask(a,w)
            # Filtering from subpixel sampling is already present in the PDF.
            a=cv.GaussianBlur(np.pad(a,3),(0,0),math.hypot(.72,g))
            diff=np.abs(np.log((_stats(a)+.001)/(target+.001)))
            losses.append(float(diff@[1.,1.,.45,.42,.68]))
        return float(np.median(losses))+.20*float(np.mean(losses))+.32*abs(s/base-1)+.09*abs(w-weight)+.06*abs(g-sigma)
    best=[base,weight,sigma]
    initial=best_loss=cost(*best)
    for i,options in ((0,[base*.97,base*1.03]),(1,[max(.74,weight-.07),min(1.28,weight+.07),1.]),
                      (2,[0.,.48,.88,1.32,1.85,2.35]),(1,[max(.74,best[1]-.035),min(1.28,best[1]+.035)])):
        for value in options:
            trial=best.copy();trial[i]=value
            loss=cost(*trial)
            if loss+.002<best_loss:best,best_loss=trial,loss
    if initial-best_loss<.008:return scale,weight,sigma
    return tuple(best)


def _weighted_mask(m,weight):
    if abs(weight-1)<.01:return m
    op=cv.dilate if weight>1 else cv.erode
    alt=op(m,np.ones((3,3),np.uint8))
    diff=abs(float(alt.sum())-float(m.sum()))
    return _stroke(m,float(np.clip((weight-1)*m.sum()/max(1.,diff),-.38,.38)))

def _stroke(alpha,amount):
    if not amount:return alpha
    op=cv.dilate if amount>0 else cv.erode
    other=op(alpha,np.ones((3,3),np.uint8),borderType=cv.BORDER_CONSTANT,borderValue=0)
    t=min(1.,abs(amount))
    return cv.addWeighted(alpha,1-t,other,t,0)


def _finish(alpha,blur,weight,z):
    # Only alter glyph coverage. Paper, ink colour and text advances stay fixed.
    if weight:
        # Strong settings remain progressive, without eroding fine strokes to zero.
        if weight<0:
            t=-weight/180
            alpha=_stroke(alpha,-.94*t**.8)
            alpha=cv.convertScaleAbs(alpha,alpha=1-.16*t)
        else:
            amount=weight*.0075
            alpha=_stroke(alpha,amount)
            if amount>1:alpha=_stroke(alpha,amount-1)
    if blur<0:
        low=cv.GaussianBlur(alpha,(0,0),max(.8,z*.36),borderType=cv.BORDER_CONSTANT)
        gain=-blur*.019
        alpha=cv.addWeighted(alpha,1+gain,low,-gain,0)
    elif blur>0:
        sigma=max(.45,z*.65*blur/100)
        low=cv.GaussianBlur(alpha,(0,0),sigma,borderType=cv.BORDER_CONSTANT)
        mix=min(1.,z*.65*blur/45)
        alpha=cv.addWeighted(alpha,1-mix,low,mix,0)
    return alpha


def _sample(page,row):
    result=_segmented(page,row)
    if result and result.native and result.sigma<=.3:return result
    if (row.kind=='ocr' and row.score>=.82 and abs(row.angle)<1.8
            and row.box.height>=6 and not row.box.is_empty):
        import scan_small
        return scan_small.match(page,row) or result
    return result


def _segmented(page,row):
    if (row.kind!='ocr' or abs(row.angle)>=1.8 or row.score<.82 or
            not 2<=len(row.text)<=80 or '\n' in row.text or row.box.height<6):return
    if row.box.is_empty or row.box.width<4:return
    z=min(4.,2000/row.box.width,180/row.box.height)
    if z<1.5:return
    a,z,x,y=render(page,z,row.box)
    seg=glyph_cutout.segment_glyphs(a,row.text,limit=80)
    if not seg:return
    border=np.vstack((a[0],a[-1]))
    bg=np.median(border,axis=0)
    if np.percentile(np.abs(border-bg),80)>34:return
    contrast=np.linalg.norm(a.astype('float32')-bg,axis=2)
    peak=np.percentile(contrast,99.5)
    if peak<42:return
    core=a[contrast>=np.percentile(contrast,99.8)]
    ink=tuple(int(x) for x in np.median(core,axis=0))
    coverage=np.clip(contrast/peak,0,1)
    sigma=_residual_blur(coverage)
    coverage[coverage<.075]=0
    cjk=any(han(c) for c in row.text)
    samples={};heights=[];centers=[]
    for g in seg[0]:
        ch=g['char']
        if not (han(ch) if cjk else ch.isascii() and ch.isalnum()):continue
        if not .49*row.size*z<g['h']<1.2*row.size*z:continue
        if cjk and not .46*row.size*z<g['w']<1.15*row.size*z:continue
        cut=coverage[g['y0']:g['y1'],g['x0']:g['x1']]
        if cut.mean()>.62:continue
        samples[ch]=np.uint8(cut*255)
        heights.append(g['h']/z)
        centers.append((g['y0']+g['y1']+2*y)/2/z-row.box.y0-row.baseline)
    if len(samples)<2:return
    choices=rank(samples,row.family)
    face=choices[0]
    # Calibrate apparent stroke weight against the same glyphs in the chosen font.
    scale,weight=_calibrate(samples,face,float(np.median(heights))*z)
    scale,weight,sigma=_optical_fit(samples,face,scale,weight,sigma)
    # The display filters cutouts a second time. Compensate only on crisp ink,
    # after measuring the original masks for identification and stroke weight.
    if sigma<.55:
        gain=.93*(1-sigma/.55)
        for ch,mask in samples.items():
            low=cv.GaussianBlur(mask,(0,0),1.15)
            samples[ch]=cv.addWeighted(mask,1+gain,low,-gain,0)
    grain=min(5.,float(np.median(np.abs(border-bg)))*1.48)
    import scan_slots
    grid,resolution=scan_slots.measure(page,row,seg[0],x,z)
    result=Sample(face,samples,float(np.median(heights)),float(np.median(centers)),ink,
                  sigma,grain,z,choices,weight,scale,grid,resolution)
    return scan_slots.calibrate(page,row,result)


class Collection:
    """Captured at edit start, scoped to this selection, shared by preview and apply."""
    def __init__(self):
        self.samples={}
        self.borrowed={}
        self.records=()
        self.choice=None
        self.captures=None
        self.selection=None
        self._source=None
        self.primary=None
        self.tuning=(0,0,0)  # relative softness, stroke weight, glyph scale (%)


    def prior_range(self,page,block,rows):
        """On a second click, default to the last image run we actually added."""
        if not block.source.startswith('PaperScan:') or len(rows)!=1:return
        stops=rows[0].stops
        for left,right,base in reversed(layers(page)):
            if abs(left-stops[0][1])<.5:continue
            if abs(block.box.y0+block.baseline-base)>.5:continue
            a,x=min(stops,key=lambda p:abs(p[1]-left))
            b,y=min(stops,key=lambda p:abs(p[1]-right))
            if a<b and max(abs(x-left),abs(y-right))<.4*block.size:return a,b

    def retouch(self,page,rows):
        """Filter selected source pixels, retaining the original invisible text and advances."""
        start,end=self.selection
        if self._source is None or self._source[0]!=self.selection:
            parts=[]
            for row in rows:
                stops=[x for n,x in row.stops if start<=n<=end]
                if len(stops)<2:continue
                rect=pdf.Rect(stops[0],row.top,stops[-1],row.bottom)&page.rect
                if rect.is_empty:continue
                if len(stops)>501 or len(parts)>=32:raise ValueError('请每次选择较短的一段文字微调。')
                scale=min(5.,3500/rect.width,300/rect.height)
                if scale<1:raise ValueError('请缩小选区后再微调。')
                a,z,x,y=render(page,scale,rect)
                # Snap each cell edge to the nearest blank gap, especially at
                # Latin/CJK boundaries where the OCR advances may be approximate.
                if min(a.shape[:2])<4:continue
                paper=np.median(np.concatenate([a[:2],a[-2:]],axis=0).reshape(-1,3),axis=0)
                delta=a.astype(np.float32)-paper.astype(np.float32)
                levels=np.max(np.abs(delta),axis=2)
                peak=float(np.percentile(levels,99.7))
                if peak<22:continue
                if np.percentile(levels,40)>peak*.24:raise ValueError('背景较复杂，无法单独微调。请缩小选区。')
                ink=np.median(delta[levels>=peak*.94],axis=0)
                if np.linalg.norm(ink)<20:continue
                alpha=np.clip((delta@ink)/float(ink@ink),0,1)
                alpha[alpha<.045]=0
                projection=alpha.sum(0)
                edges=[0]
                for i,v in enumerate(stops[1:-1],1):
                    pos=round(v*z)-x
                    radius=round(min(v-stops[i-1],stops[i+1]-v)*z*.22)
                    lo=max(edges[-1]+1,pos-radius);hi=min(len(projection)-1,pos+radius)
                    if hi<lo:continue
                    j=np.arange(lo,hi+1)
                    scores=projection[j]+projection[j-1]+.15*np.abs(j-pos)
                    edges.append(int(j[np.argmin(scores)]))
                edges.append(a.shape[1])
                area=pdf.Rect(x/z,y/z,(x+a.shape[1])/z,(y+a.shape[0])/z)
                parts.append((area,a,z,ink,np.uint8(alpha*255),edges))
            if not parts:raise ValueError('选区内没有可微调的笔画。请重新选字。')
            self._source=(self.selection,parts)
        blur,stroke,percent=self.tuning
        for rect,a,z,ink,alpha,edges in self._source[1]:
            mask=alpha
            if percent:
                mask=np.zeros_like(alpha)
                for left,right in zip(edges,edges[1:]):
                    cell=alpha[:,left:right]
                    x,y,w,h=cv.boundingRect(cell)
                    if not w or not h:continue
                    # Enlarge only within the original cell; clipping here would
                    # lose outer strokes and make adjacent characters touch.
                    zoom=1+percent/100
                    dst_w=max(1,min(cell.shape[1],round(w*zoom)))
                    dst_h=max(1,min(cell.shape[0],round(h*zoom)))
                    l=max(0,min(cell.shape[1]-dst_w,round(x+(w-dst_w)/2)))
                    t=max(0,min(cell.shape[0]-dst_h,round(y+(h-dst_h)/2)))
                    mask[t:t+dst_h,left+l:left+l+dst_w]=cv.resize(
                        cell[y:y+h,x:x+w],(dst_w,dst_h),
                        interpolation=cv.INTER_CUBIC if percent>0 else cv.INTER_AREA)
            adjusted=_finish(mask,blur,stroke,z)
            change=(adjusted.astype('float32')-alpha)/255.
            rgb=np.clip(a+change[:,:,None]*ink,0,255).round().astype('uint8')
            buf=BytesIO()
            Image.fromarray(rgb).save(buf,format='PNG',compress_level=1)
            page.insert_image(rect,stream=buf.getvalue(),keep_proportion=False)

    def fit(self,page,block):
        if block.kind!='ocr' or abs(block.angle)>=1.8:return block
        lines=block.region_lines or (block,)
        main=max(lines,key=lambda b:len(b.text.strip()))
        for row in sorted(lines,key=lambda l:-len(l.text))[:8]:
            s=None
            if row.source.startswith('PaperScan:'):
                # Prefer the original, unmodified sample over a mix of scan and new glyphs.
                for rec in reversed(self.records):
                    g=rec.recipe
                    if (g and row.text.startswith(g.line.text) and abs(row.box.x0-g.line.box.x0)<row.size*.3
                            and abs(row.box.y0+row.baseline-g.line.box.y0-g.line.baseline)<1):
                        s=g.source.samples.get(key(g.line))
                        if s:break
                if not s:
                    for left,right,y in reversed(layers(page)[-64:]):
                        if abs(y-row.box.y0-row.baseline)>.4 or not row.box.x0+row.size<left<row.box.x1:continue
                        from paper_text import positions
                        edges=positions(page,row)[0].stops
                        i=min(range(len(edges)),key=lambda i:abs(edges[i][1]-left))
                        if i>=len(row.text):continue
                        rect=pdf.Rect(row.box);rect.x1=left
                        try:s=_sample(page,replace(row,box=rect,text=row.text[:i]))
                        except (ValueError,OSError,RuntimeError,cv.error,OverflowError):break
                        if s:break
            try:s=s or _sample(page,row)
            except (ValueError,OSError,RuntimeError,cv.error,OverflowError):continue
            if s:self.samples[key(row)]=s
        self.primary=self.samples.get(key(main))
        def matched(b):
            s=self.samples.get(key(b))
            if not s:return b
            return replace(b,family=s.family,scan_grid=s.grid,size=s.grid[1] if s.grid else b.size)
        base=matched(main)
        return replace(block,family=base.family,size=base.size,region_lines=tuple(map(matched,block.region_lines)))

    def glyph(self,s,ch):
        if self.choice is not None and self.choice!=s.family:return None
        if ch in s.glyphs:return s.glyphs[ch]
        for other in self.samples.values():
            if (other.family==s.family and abs(other.height/s.height-1)<.14 and abs(other.z/s.z-1)<.05
                    and max(abs(x-y) for x,y in zip(other.color,s.color))<32 and ch in other.glyphs):
                return other.glyphs[ch]
        entry=self.borrowed.get((id(s),ch))
        if entry:return entry[1]

    def origins(self):
        return {ch:item[0] for (_,ch),item in self.borrowed.items()}

    def borrow(self,donor,needed,number,confidence=0.):
        """Keep only verified ink masks. No page, paper or surrounding cells."""
        changed=False
        for s in self.samples.values():
            if (not local_fonts.is_cjk(s.family) or not local_fonts.is_cjk(donor.family)
                    or max(abs(int(x)-int(y)) for x,y in zip(s.color,donor.color))>32
                    or abs(donor.weight-s.weight)>.16
                    or abs(donor.sigma/donor.z-s.sigma/s.z)>.36):continue
            # When neither line matches an installed font, the nearest local
            # face can vary between lines. Require independent agreement on
            # the physical grid and the shortlist before accepting a cutout.
            related=bool(not s.native and not donor.native and confidence>=.97
                         and s.grid and donor.grid and s.resolution and donor.resolution
                         and abs(s.grid[1]/donor.grid[1]-1)<.025
                         and abs(s.center-donor.center)<.08*s.grid[1]
                         and len(set(s.choices[:3]).intersection(donor.choices[:3]))>=2
                         and s.family in donor.choices[:3] and donor.family in s.choices[:3])
            if s.family!=donor.family and not related:continue
            if s.native and donor.native:
                if s.native[0]!=donor.native[0] or abs(donor.z/s.z-1)>.07:continue
            elif (s.native or donor.native or abs(donor.height/s.height-1)>.09
                  or abs(donor.z/s.z-1)>.05):continue
            for c in needed.intersection(donor.glyphs):
                if not han(c) or self.glyph(s,c) is not None:continue
                mask=donor.glyphs[c]
                if not donor.native:
                    # Without a verified grid, also check the isolated shape
                    # against the OCR label before trusting the cutout.
                    ref=_mask(s.family,c)
                    if ref is None or min(mask.shape)<10:continue
                    score=cv.matchTemplate(normalized(mask),normalized(ref),cv.TM_CCOEFF_NORMED)
                    if score[0,0]<(.63 if related else .72):continue
                if len(self.borrowed)>=256:return changed
                self.borrowed[id(s),c]=(number,mask.copy(),donor.bearings.get(c))
                changed=True
        return changed

    def placed(self,b,box):
        """Place scanner-resolution rows on physical pixel boundaries."""
        s=self.samples.get(key(b))
        if not s or not s.native:return box
        z=s.z
        h=round(box.height*z)
        top=round((box.y0+box.y1)*.5*z-h*.5)
        def edge(x):
            u=x*z
            return round(u)/z if abs(u-round(u))<.01 else x
        return pdf.Rect(edge(box.x0),top/z,edge(box.x1),(top+h)/z)

    def raster(self,b,text,size):
        s=self.samples.get(key(b))
        if not s or not text.strip() or len(text)>140 or abs(size-b.size)>.051 or size<4:return
        if not all(han(c) or c in ' ，。！？、：；（）《》“”‘’…—' or (c.isascii() and c.isprintable()) for c in text):return
        face=self.choice or s.family
        if not all(font(face).has_glyph(ord(c),fallback=0) for c in text):return
        z=s.z
        width=font(b.family).text_length(text,fontsize=size)
        if width*z<2 or any(font(b.family).text_length(c,fontsize=size)*z<1.1 for c in set(text)):return
        if width*z>4800:return
        height=min(size,s.height)
        latin=not local_fonts.is_cjk(face) or (face in local_fonts.entries and b.text.isascii())
        if latin:height=1.22*size
        blur,stroke,percent=self.tuning
        zoom=1+percent/100
        # Keep each advance and line centre. Only spend vertical space inside the line.
        natural=height
        if percent>0:
            height=max(height,min(height*zoom,b.box.height,1.09*size))
        alpha=np.zeros((max(1,round(height*z)),max(1,round(width*z))),np.uint8)
        x=0.;used=made=0
        for c in text:
            step=font(b.family).text_length(c,fontsize=size)
            left,right=round(x*z),round((x+step)*z);x+=step
            if c==' ':continue
            raw=self.glyph(s,c)
            native=s.native if face==s.family else ()
            if (native and s.cell_top is not None and raw is None and zoom==1
                    and right-left==len(alpha)==native[0]):
                from scan_small import cell,printed
                alpha[:,left:right]=printed(cell(face,native[0],c,s.cell_top,s.sampling),s.weight,s.sigma)
                made+=1
                continue
            if native and raw is not None and zoom==1:
                loan=self.borrowed.get((id(s),c))
                bearing=loan[2] if loan and loan[1] is raw else next((
                    o.bearings[c] for o in self.samples.values() if o.glyphs.get(c) is raw
                    and c in o.bearings and o.native[0]==native[0]),None)
                if bearing:
                    dx,dy=bearing
                    dy+=round((height*.5-s.center+native[1])*z)
                    h,w=raw.shape
                    if 0<=dy<=len(alpha)-h and dx+w<=right-left:
                        alpha[dy:dy+h,left+dx:left+dx+w]=raw
                        used+=1
                        continue
            if not han(c) or (native and raw is None):
                # Retain the punctuation bearing and Latin baseline, including descenders.
                f=_face(face,native[0] if native else 64)
                l,t,r,bottom=f.getbbox(c,anchor='ls')
                mask=f.getmask(c,mode='L')
                if not min(mask.size):return
                a=np.asarray(mask,dtype=np.uint8).reshape(mask.size[::-1])
                if not a.any():return
                u,v,w0,h0=cv.boundingRect(a)
                scale=(1. if native else s.scale if latin and s.scale and face==s.family else size*z/64)*zoom
                width_px=max(1,right-left)
                w=max(1,min(width_px,round(w0*scale)))
                hh=max(1,min(alpha.shape[0],round(h0*scale)))
                dx=max(0,min(width_px-w,round((u+l)*scale+(1-zoom)*width_px/2)))
                baseline=height*.5+size*.34 if latin else height*.5-s.center
                if native:baseline+=native[1]
                dy=max(0,min(alpha.shape[0]-hh,round(baseline*z+(t+v)*scale)))
                if raw is None:
                    made+=1
                    m=cv.resize(a[v:v+h0,u:u+w0],(w,hh),interpolation=cv.INTER_AREA)
                    if (latin or native) and face==s.family:m=_weighted_mask(m,s.weight)
                    if s.sigma>.3:m=cv.GaussianBlur(m,(0,0),s.sigma,borderType=cv.BORDER_CONSTANT)
                else:
                    used+=1
                    m=cv.resize(raw,(w,hh),interpolation=cv.INTER_AREA)
                alpha[dy:dy+hh,left+dx:left+dx+w]=m
                continue
            if raw is None:
                raw=_mask(face,c)
                if raw is None:return
                made+=1
                factor=(s.scale if face==s.family and s.scale else natural*z/58.24)*zoom
                w=max(1,min(right-left-2,round(raw.shape[1]*factor)))
                h=max(1,min(alpha.shape[0],round(raw.shape[0]*factor)))
                m=cv.resize(raw,(w,h),interpolation=cv.INTER_AREA)
                weight=s.weight if face==s.family else 1.
                m=_weighted_mask(m,weight)
                if s.sigma>.3:m=cv.GaussianBlur(m,(0,0),s.sigma,borderType=cv.BORDER_CONSTANT)
            else:
                used+=1
                w=min(right-left-1,round(raw.shape[1]*natural*zoom/s.height))
                h=min(alpha.shape[0],max(1,round(raw.shape[0]*zoom)))
                m=cv.resize(raw,(max(1,w),h),interpolation=cv.INTER_AREA)
            l=(left+right-m.shape[1])//2;t=(alpha.shape[0]-m.shape[0])//2
            alpha[t:t+m.shape[0],l:l+m.shape[1]]=m
        alpha=_finish(alpha,blur,stroke,z)
        rgb=np.empty((*alpha.shape,3),np.uint8)
        rgb[:]=s.color
        if s.grain>.3:
            noise=np.random.default_rng(24).normal(0,s.grain,alpha.shape)
            rgb=np.clip(rgb+noise[:,:,None],0,255).astype('uint8')
        buf=BytesIO()
        Image.fromarray(np.dstack((rgb,alpha))).save(buf,format='PNG',compress_level=1)
        return buf.getvalue(),width,height,(-.34*size if latin else s.center),used,made

    def draw(self,page,b,text,x,y,size,report):
        data=self.raster(b,text,size)
        if not data:return False
        png,width,height,dy,used,made=data
        box=self.placed(b,pdf.Rect(x,y+dy-height/2,x+width,y+dy+height/2))
        if not page.rect.contains(box) or (b.cell is not None and not b.cell.contains(box)):return False
        from ink_session import insert
        insert(page,box,png,self,b,text,size)
        mark(page,x,x+width,y)
        if report is not None:
            report['reused']=report.get('reused',0)+used
            report['synthesized']=report.get('synthesized',0)+made
        return True
