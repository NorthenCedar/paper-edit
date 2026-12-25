"""Match small full-width scan text before upsampling destroys stroke detail."""
from functools import lru_cache
import cv2 as cv
import numpy as np
from engine import FONTS,pdf,render
from scan_match import Sample,han,_face,_weighted_mask
from scan_slots import MARKS
import local_fonts


@lru_cache(1600)
def _glyph(face,px,c,factor):
    f=_face(face,px*factor)
    m=f.getmask(c,mode='L')
    a=np.asarray(m,np.uint8).reshape(m.size[::-1])
    l,t,*_=f.getbbox(c,anchor='ls')
    if factor>1 and a.size:
        # Keep the baseline phase when downsampling an outline. Embedded
        # bitmap strikes in small fonts can look unrelated to their outlines.
        a=np.pad(a,((t%2,(t+len(a))%2),(l%2,(l+a.shape[1])%2)))
        a=cv.resize(a,None,fx=.5,fy=.5,interpolation=cv.INTER_AREA)
        l//=2;t//=2
    return a,l,t


def cell(face,px,c,top,factor):
    a,l,t=_glyph(face,px,c,factor)
    out=np.zeros((px,px),np.uint8)
    y=t-top
    u,v=max(0,l),max(0,y)
    r,b=min(px,l+a.shape[1]),min(px,y+len(a))
    if r>u and b>v:out[v:b,u:r]=a[v-y:b-y,u-l:r-l]
    return out


def printed(mask,weight,sigma):
    mask=_weighted_mask(mask,weight)
    if sigma:mask=cv.GaussianBlur(mask,(0,0),sigma,borderType=cv.BORDER_CONSTANT)
    return mask


def _position(ink,text,indices,face,px,start,factor):
    hits=[]
    for i in indices:
        m,l,t=_glyph(face,px,text[i],factor)
        if min(m.shape)<.45*px:continue
        x=max(0,start+i*px-px//3)
        part=ink[:,x:start+(i+1)*px+px//3]
        if len(m)>len(part) or m.shape[1]>part.shape[1]:continue
        target=cv.GaussianBlur(m,(3,3),.55,borderType=cv.BORDER_CONSTANT)
        _,score,_,(u,v)=cv.minMaxLoc(cv.matchTemplate(part,target,cv.TM_CCOEFF_NORMED))
        if score>.69:hits.append((i,x+u-l-i*px,v-t,score))
    needed=min(3,len(indices))
    if len(hits)<needed:return
    left,base=np.median([h[1:3] for h in hits],axis=0)
    valid=[h for h in hits if abs(h[1]-left)<=1 and abs(h[2]-base)<=1]
    if len(valid)<max(needed,.65*len(indices)) or valid[-1][0]-valid[0][0]<.57*(indices[-1]-indices[0]):return
    return sum(h[3] for h in valid)/len(indices),round(left),round(base),valid


def _style(pairs,paper):
    # Estimate ink colour jointly with blur. The darkest pixel in a blurred
    # thin stroke is often much lighter than the actual ink.
    target=np.stack([a for _,a in pairs]).astype(np.float32)-paper
    def fit(weight,sigma):
        m=np.stack([printed(g,weight,sigma) for g,_ in pairs]).astype(np.float32)/255
        colour=np.clip(paper+np.einsum('ijk,ijkl->l',m,target)/max(1.,(m*m).sum()),0,255)
        loss=np.sqrt(np.mean(np.square(target-m[:,:,:,None]*(colour-paper)),axis=(1,2,3)))
        return float(np.median(loss)+.2*loss.mean()+3*abs(weight-1)),colour
    best=(float('inf'),)
    for weight in (1.,.85,1.15):
        for sigma in (0.,.4,.55,.7,.85,1.,1.2):
            loss,colour=fit(weight,sigma)
            if loss<best[0]:best=loss,weight,sigma,colour
    _,weight,sigma,_=best
    if sigma:
        def edge(a):
            m=a.astype(np.float32)
            return np.sqrt((np.square(np.diff(m,axis=1)).sum()+np.square(np.diff(m,axis=2)).sum())
                           /max(1.,np.square(m).sum()))
        target_edge=edge(target.mean(axis=3))
        def gap(g):
            model=np.stack([printed(mask,weight,g) for mask,_ in pairs])
            return abs(edge(model)/max(.01,target_edge)-1)
        sigma=min((sigma+.025*j for j in range(-5,6)),key=gap)
        loss,colour=fit(weight,sigma)
        return loss,weight,sigma,colour
    return best


def match(page,row):
    text=row.text
    if (row.cell is not None or row.source.startswith('PaperScan:') or not 2<=len(text)<=60
            or not row.baseline or any(not han(c) and c not in MARKS for c in text)):return
    ids=[i for i,c in enumerate(text) if han(c)]
    short=len(ids)<6
    if len({text[i] for i in ids})<min(5,len(ids)) or len(ids)<2:return
    if short and (row.score<.92 or len(text)-len(ids)>1):return
    for im in page.get_image_info():
        box=pdf.Rect(im['bbox'])
        if box.is_empty or not box.contains(row.box):continue
        a,b,c,d,_,_=im['transform']
        if a<=0 or d<=0 or abs(b)+abs(c)>.01:continue
        z=im['width']/box.width
        if abs(im['height']/box.height-z)<.01*z:break
    else:return
    limit=54 if short else 32
    if not 10<=row.size*z<=limit or row.box.height*z>limit*1.75:return
    width=row.box.width*z
    n=len(text)
    estimate=round(width/(n-(.5 if text[-1] in '，。、！？；：' else 0)))
    if not 12<=estimate<=limit+2:return
    pad=.4*row.size
    clip=(row.box+(-pad,-pad,pad,pad))&page.rect
    a,scale,x,y=render(page,z,clip)
    if abs(scale-z)>.001 or min(a.shape[:2])<12:return
    border=a[[0,-1]].reshape(-1,3)
    paper=np.median(border,axis=0).astype(np.float32)
    if np.percentile(np.abs(border-paper),80)>28:return
    contrast=np.linalg.norm(a.astype(np.float32)-paper,axis=2)
    peak=np.percentile(contrast,99.7)
    if peak<48:return
    ink=np.uint8(np.clip(contrast*255/peak,0,255))
    start=round(row.box.x0*z)-x
    picked=[ids[i] for i in np.linspace(0,len(ids)-1,min(5,len(ids)),dtype=int)]
    candidates=[]
    # A two-character OCR box can be several pixels narrower than its cells.
    # Require consistent bearings across every letter before trusting a short run.
    radius=max(2,round(estimate*.24/n)) if short else 1
    for px in range(estimate-radius,estimate+radius+1):
        if not .81*row.size*z<px<1.38*row.size*z:continue
        for face in tuple(FONTS):
            if not local_fonts.is_cjk(face) or not local_fonts.supports(face,(text[i] for i in ids)):continue
            for factor in ((1,2) if px<=21 and face in ('宋体','黑体','微软雅黑','微软雅黑 粗体','楷体','仿宋') else (1,)):
                result=_position(ink,text,picked,face,px,start,factor)
                if result:candidates.append((result[0],face,px,factor))
    if not candidates:return
    indices=[ids[i] for i in np.linspace(0,len(ids)-1,min(10,len(ids)),dtype=int)]
    best=None
    for _,face,px,factor in sorted(candidates,reverse=True)[:4]:
        position=_position(ink,text,indices,face,px,start,factor)
        if not position:continue
        score,left,base,hits=position
        if short and (len(hits)!=len(ids) or min(h[3] for h in hits)<.83
                      or score<(.935 if len(ids)<4 else .88)
                      or any(u!=left or v!=base for _,u,v,_ in hits)):continue
        if score<.66 or left<0 or left+px*n>a.shape[1]+px:continue
        if left+x<0 or (left+x+n*px)/z>page.rect.x1:continue
        if best is None or score>best[0]:best=score,face,px,left,base,hits,factor
    if not best:return
    _,face,px,left,base,hits,factor=best
    # A common square around the baseline leaves room for faint edges.
    bounds=[]
    for i,_,_,_ in hits:
        m,_,t=_glyph(face,px,text[i],factor)
        _,v,_,h=cv.boundingRect(m)
        bounds.extend((t+v,t+v+h))
    top=(min(bounds)+max(bounds)-px)//2
    y0=base+top
    if y0<0 or y0+px>len(a):return
    pairs=[]
    for i,u,v,score in hits:
        k=left+i*px
        if u==left and v==base and score>.78 and k+px<=a.shape[1]:
            pairs.append((cell(face,px,text[i],top,factor),a[y0:y0+px,k:k+px]))
    if len(pairs)<max(min(4,len(indices)),.55*len(indices)):return
    loss,weight,sigma,colour=_style(pairs,paper)
    if loss>(13 if short else 26) or np.linalg.norm(colour-paper)<48:return
    alpha=np.uint8(np.clip(((a.astype(np.float32)-paper)@(colour-paper))
                          /np.sum((colour-paper)**2),0,1)*255)
    glyphs={};bearings={}
    for i in ids:
        c=text[i];k=left+i*px
        if c in glyphs or k+px>a.shape[1]:continue
        target=alpha[y0:y0+px,k:k+px].copy()
        expected=printed(cell(face,px,c,top,factor),weight,sigma)
        if cv.matchTemplate(target,expected,cv.TM_CCOEFF_NORMED)[0,0]<.84:continue
        target[target<12]=0
        glyphs[c]=target;bearings[c]=(0,top)
    if len(glyphs)<min(4,len(ids)):return
    offset=(base+y)/z-row.box.y0-row.baseline
    choices=list(dict.fromkeys(f for _,f,_,_ in sorted(candidates,reverse=True)))
    return Sample(face,glyphs,px/z,offset+(top+px/2)/z,tuple(map(int,np.rint(colour))),
                  sigma,0.,z,[face]+[f for f in choices if f!=face],weight,
                  grid=((left+x)/z,px/z),resolution=z,native=(px,offset),bearings=bearings,
                  cell_top=top,sampling=factor)
