"""Local background recovery. Only array data crosses the worker boundary."""
import functools, io, os
from pathlib import Path
import numpy as np
import cv2

WEIGHTS=Path(__file__).resolve().parent/'models'/'lama_fp32.onnx'
@functools.lru_cache(1)
def session():
    import onnxruntime as ort
    if not WEIGHTS.is_file():raise RuntimeError('找不到本地修复模型，请切换「快速修补」。')
    options=ort.SessionOptions()
    options.intra_op_num_threads=min(6,max(2,(os.cpu_count() or 6)//2))
    options.inter_op_num_threads=1
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    avail=set(ort.get_available_providers())
    providers=[p for p in ('DmlExecutionProvider','CPUExecutionProvider') if p in avail] or ['CPUExecutionProvider']
    try:
        return ort.InferenceSession(str(WEIGHTS),options,providers=providers)
    except Exception:
        return ort.InferenceSession(str(WEIGHTS),options,providers=['CPUExecutionProvider'])

def prepare(page,block,mode=None):
    from engine import render
    box=block.box
    z=min(6.,448/max(1,box.width,box.height))
    if mode=='AI 精细':
        # Three overlapping crops at most. The minor axis fits a single tile.
        z=min(7.,1120/max(1,box.width,box.height),422/max(1,min(box.width,box.height)))
    elif mode=='智能修复' and box.width/max(1.,box.height)>4.8 and box.width>220:
        # Keep wide complex-background lines crisp enough for multi-tile restoration.
        z=min(6.,960/max(1,box.width,box.height),422/max(1,min(box.width,box.height)))
    x=(box.x0+box.x1)*.5;y=(box.y0+box.y1)*.5
    import pymupdf as pdf
    dx=max(256/z,box.width*.5+56/z) if (mode=='AI 精细' or box.width*z>448 or box.height*z>448) else 256/z
    dy=max(256/z,box.height*.5+56/z) if (mode=='AI 精细' or box.width*z>448 or box.height*z>448) else 256/z
    canvas=pdf.Rect(x-dx,y-dy,x+dx,y+dy)&page.rect
    source,z,ox,oy=render(page,z,canvas)
    x0=max(0,round(box.x0*z-ox));y0=max(0,round(box.y0*z-oy))
    w=max(1,round(box.width*z));h=max(1,round(box.height*z))
    patch,pz,pox,poy=render(page,min(5.,2000/max(1,box.width,box.height)),box)
    quad=None
    if getattr(block,'quad',None) and abs(getattr(block,'angle',0.))>=1.8:
        quad=tuple((float(px*pz-pox),float(py*pz-poy)) for px,py in block.quad)
    return source,patch,(x0,y0,w,h),block.color,quad

def _quad_mask(shape,quad):
    h,w=shape
    pts=np.array(quad,dtype=np.float32).reshape(-1,2)
    mask=np.zeros((h,w),np.uint8)
    cv2.fillConvexPoly(mask,np.rint(pts).astype(np.int32),255)
    pad=max(3,min(14,round(min(h,w)*.08)))
    k=pad*2+1
    return cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k)))

def detect(arr,color,quad=None):
    """Separate strokes from complex, textured, gradient, or mixed dark/light backgrounds."""
    h,w=arr.shape[:2]
    edge=np.vstack([arr[0],arr[-1],arr[:,0],arr[:,-1]]).astype(np.float32)
    bg=np.median(edge,axis=0)
    ink=np.array([(color>>16)&255,(color>>8)&255,color&255],np.float32)
    # Perceptual Lab distance separates colored/shaded strokes cleanly from textured paper/photos.
    lab=cv2.cvtColor(arr,cv2.COLOR_RGB2LAB).astype(np.float32)
    ink_lab=cv2.cvtColor(np.uint8([[ink]]),cv2.COLOR_RGB2LAB)[0,0].astype(np.float32)
    bg_lab=cv2.cvtColor(np.uint8([[bg]]),cv2.COLOR_RGB2LAB)[0,0].astype(np.float32)
    k=min(71,max(5,int(min(w,h)*.52)|1))
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
    # Dual-polarity local backdrop handles gradients and mixed light/dark photo backgrounds.
    close_bg=cv2.morphologyEx(arr,cv2.MORPH_CLOSE,kernel)
    open_bg=cv2.morphologyEx(arr,cv2.MORPH_OPEN,kernel)
    light=bg.mean()>=ink.mean()
    primary_bg=close_bg if light else open_bg
    alt_bg=open_bg if light else close_bg
    diff_pri=np.max(cv2.absdiff(arr,primary_bg),axis=2).astype(np.float32)
    diff_alt=np.max(cv2.absdiff(arr,alt_bg),axis=2).astype(np.float32)
    # Use perceptual distance to the sampled ink color to disambiguate strokes vs background texture.
    d_ink=np.linalg.norm(lab-ink_lab,axis=2)
    d_ref=float(np.linalg.norm(ink_lab-bg_lab))
    d_local=np.linalg.norm(lab-cv2.cvtColor(primary_bg,cv2.COLOR_RGB2LAB).astype(np.float32),axis=2)
    # Allow alternate polarity pixels when ink closely matches them (e.g. text crossing light+dark photo).
    d_alt_local=np.linalg.norm(lab-cv2.cvtColor(alt_bg,cv2.COLOR_RGB2LAB).astype(np.float32),axis=2)
    contrast=np.where(d_ink<max(24.,d_ref*.42),np.maximum(d_local,d_alt_local),d_local)
    intensity=np.maximum(diff_pri,np.where(d_ink<max(24.,d_ref*.38),diff_alt,0))
    cutoff=max(9.,min(52.,float(np.percentile(intensity,97))*.22))
    lab_cut=max(8.,min(36.,float(np.percentile(contrast,97))*.24))
    if d_ref>22.:
        near=d_ink<max(18.,min(65.,d_ref*.38))
        stroke_band=((intensity>cutoff)|(contrast>lab_cut))&(d_ink<max(32.,d_ref*.84))
        mask=near|stroke_band
        if float(np.mean(near))<.003:
            mask=(intensity>cutoff)|(contrast>lab_cut)
    else:
        mask=(intensity>cutoff)|(contrast>lab_cut)
    mask=mask.astype('uint8')*255
    if quad is not None:
        qmask=_quad_mask((h,w),quad)
        mask=cv2.bitwise_and(mask,qmask)
    # Remove tiny isolated background grain specks while keeping genuine thin/handwritten strokes.
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    if n>2:
        min_area=max(2,int(min(w,h)*.025))
        keep=np.zeros(n,dtype=bool)
        for i in range(1,n):
            sx,sy,sw,sh,area=stats[i]
            if area<min_area:continue
            # Drop border-hugging texture blobs far from the ink color.
            if d_ref>28. and (sx==0 or sy==0 or sx+sw==w or sy+sh==h):
                comp_ink=float(np.percentile(d_ink[labels==i],25))
                if comp_ink>max(42.,d_ref*.78):continue
            keep[i]=True
        cleaned=np.where(keep[labels],255,0).astype('uint8')
        if cleaned.mean()>=.4:
            mask=cleaned
    if mask.mean()<.5:
        mask[:]=_quad_mask((h,w),quad) if quad is not None else 255
    radius=max(1,min(5,round(min(w,h)*.038)))
    mask=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(radius*2+1,)*2))
    if quad is not None:
        mask=cv2.bitwise_and(mask,_quad_mask((h,w),quad))
    return mask,bg

def _match_tone_and_grain(patch,fill,mask):
    """Align subtle LaMa brightness/tint drift and match paper/photo grain inside the mask."""
    out=fill.astype(np.float32).copy()
    src=patch.astype(np.float32)
    h,w=mask.shape
    ring_outer=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))
    ring_inner=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)))
    ring=(ring_outer>0)&(ring_inner==0)
    if np.count_nonzero(ring)>=24:
        delta=np.median(src[ring]-out[ring],axis=0)
        # Clamp shift gently so we fix real exposure/tint drift without over-correcting edges.
        out+=np.clip(delta,-10.,10.)
    # Transfer subtle scanned paper / camera grain so repaired strokes don't look plastic-smooth.
    unmasked=mask==0
    if np.count_nonzero(unmasked)>=max(64,int(h*w*.15)):
        src_y=0.299*src[:,:,0]+0.587*src[:,:,1]+0.114*src[:,:,2]
        smooth_y=cv2.GaussianBlur(src_y,(5,5),1.0)
        hi=src_y-smooth_y
        sigma=float(np.std(hi[unmasked]))
        fill_y=0.299*out[:,:,0]+0.587*out[:,:,1]+0.114*out[:,:,2]
        fill_sigma=float(np.std((fill_y-cv2.GaussianBlur(fill_y,(5,5),1.0))[mask>0])) if np.any(mask>0) else 0.
        need=max(0.,sigma-fill_sigma)
        if 1.6<=sigma<=15. and need>0.8:
            seed=(h*73856093 ^ w*19349663 ^ int(src_y.mean()*100)) & 0x7FFFFFFF
            rng=np.random.default_rng(seed)
            noise=rng.normal(0.,1.,(h,w)).astype(np.float32)
            noise=cv2.GaussianBlur(noise,(3,3),0.65)
            nstd=float(noise.std()) or 1.0
            grain=noise*(min(need,sigma*.85)/nstd)
            out+=grain[:,:,None]
    return np.clip(out,0,255)

def _outer_ring_paper(patch,source,roi):
    if source is None or roi is None:return None
    rx,ry,rw,rh=roi
    sh,sw=source.shape[:2]
    pad=max(4,min(10,round(min(rw,rh)*.35)))
    y0,y1=max(0,ry-pad),min(sh,ry+rh+pad)
    x0,x1=max(0,rx-pad),min(sw,rx+rw+pad)
    ring_mask=np.ones((y1-y0,x1-x0),dtype=bool)
    ring_mask[max(0,ry-y0):min(y1-y0,ry+rh-y0),max(0,rx-x0):min(x1-x0,rx+rw-x0)]=False
    ring_px=source[y0:y1,x0:x1][ring_mask].astype(float)
    if len(ring_px)<24:return None
    base=np.median(ring_px,axis=0)
    clean=ring_px[np.max(np.abs(ring_px-base),axis=1)<=14]
    if len(clean)<.82*len(ring_px) or np.percentile(np.max(np.abs(clean-base),axis=1),94)>5:
        return None
    pborder=np.vstack((patch[0],patch[-1],patch[:,0],patch[:,-1])).astype(float)
    if np.median(np.max(np.abs(pborder-base),axis=1))>7:
        return None
    fill_col=np.clip(np.rint(np.median(clean,axis=0)),0,255).astype('uint8')
    return np.broadcast_to(fill_col,patch.shape).copy()

def smooth_paper(patch,mask,source=None,roi=None):
    # Fit a plane through unmasked paper, only accept it on very smooth surfaces.
    h,w=mask.shape
    step=max(1,int(np.sqrt(w*h/9000)))
    yi,xi=np.where(mask[::step,::step]==0)
    if len(xi)<max(16,.24*h*w/step**2):
        return _outer_ring_paper(patch,source,roi)
    ys=yi*step;xs=xi*step
    design=np.column_stack([np.ones_like(xs),xs,ys])
    obs=patch[ys,xs].astype(float)
    coefs=np.linalg.lstsq(design,obs,rcond=None)[0]
    residual=np.abs(design@coefs-obs)
    if np.percentile(residual,94)>5:
        # A light scan can have fine paper grain despite a flat local mean.
        # Require a bright, uniform border and reject broad detail and shadows.
        border=np.vstack((patch[0],patch[-1],patch[:,0],patch[:,-1]))
        base=np.median(border,axis=0)
        if (base.min()<225 or np.percentile(residual,94)>7 or
                np.percentile(np.max(abs(obs-base),axis=1),99.5)>14):
            return _outer_ring_paper(patch,source,roi)
        return _match_tone_and_grain(patch,np.broadcast_to(base,patch.shape),mask)
    plane=coefs[0]+np.arange(w)[None,:,None]*coefs[1]+np.arange(h)[:,None,None]*coefs[2]
    return np.clip(np.rint(plane),0,255).astype('uint8')

def fine_restore(source,mask,x,y,w,h):
    """Overlap windows and suppress false seams by downweighting their borders."""
    hh,ww=source.shape[:2]
    view=cv2.copyMakeBorder(source,0,max(0,512-hh),0,max(0,512-ww),cv2.BORDER_REFLECT)
    region=np.zeros(view.shape[:2],np.uint8)
    region[y:y+h,x:x+w]=cv2.resize(mask,(w,h),interpolation=cv2.INTER_AREA)
    region=cv2.dilate((region>5).astype('uint8'),np.ones((3,3),np.uint8))
    def offsets(n,a,b):
        if b<=448:return [max(0,min(a+b//2-256,n-512))]
        return np.linspace(max(0,a-48),min(n-512,a+b+48-512),2 if b<=800 else 3,dtype=int)
    axis=np.minimum(1.,(256.-np.abs(np.arange(512,dtype=np.float32)-255.5))/80)
    weights=axis[:,None]*axis[None,:]
    acc=np.zeros_like(view,dtype=np.float32)
    total=np.zeros(view.shape[:2],np.float32)
    for top in offsets(view.shape[0],y,h):
        for left in offsets(view.shape[1],x,w):
            sl=np.s_[top:top+512,left:left+512]
            if not region[sl].any():continue
            inp=np.ascontiguousarray(view[sl].transpose(2,0,1)[None],dtype=np.float32)/255.
            out=session().run(['output'],{'image':inp,'mask':region[sl][None,None].astype(np.float32)})[0]
            if not np.isfinite(out).all():raise ValueError('精细修复失败，请切换「快速修补」。')
            acc[sl]+=out[0].transpose(1,2,0)*weights[:,:,None]
            total[sl]+=weights
    sample=np.s_[y:y+h,x:x+w]
    fill=acc[sample]/np.maximum(total[sample][:,:,None],1e-6)
    return cv2.resize(fill,(mask.shape[1],mask.shape[0]),interpolation=cv2.INTER_CUBIC)

def repair_data(data,mode):
    if len(data)==5:
        source,patch,(x,y,w,h),color,quad=data
    else:
        source,patch,(x,y,w,h),color=data
        quad=None
    mask,bg=detect(patch,color,quad=quad)
    fill=smooth_paper(patch,mask,source=source,roi=(x,y,w,h)) if mode=='智能修复' else None
    label='底色拟合'
    if mode=='AI 精细':
        fill=fine_restore(source,mask,x,y,w,h)
        label='LaMa 精细修复'
    if fill is None:
        if mode=='智能修复' and (w>448 or h>448):
            fill=fine_restore(source,mask,x,y,w,h)
            label='LaMa 局部修复'
        else:
            # Pad beyond the physical page edge, never stretch the document to a square.
            height,width=source.shape[:2]
            view=cv2.copyMakeBorder(source,0,max(0,512-height),0,max(0,512-width),cv2.BORDER_REFLECT)[:512,:512]
            m=np.zeros((512,512),np.uint8)
            m[y:y+h,x:x+w]=cv2.resize(mask,(w,h),interpolation=cv2.INTER_AREA)
            m=cv2.dilate((m>6).astype('uint8'),np.ones((3,3),np.uint8))
            if mode=='AI 整框':
                if quad is not None:
                    qfull=_quad_mask(mask.shape,quad)
                    m[y:y+h,x:x+w]=(cv2.resize(qfull,(w,h),interpolation=cv2.INTER_AREA)>0).astype('uint8')
                    mask[:]=qfull
                else:
                    m[y:y+h,x:x+w]=1
                    mask[:]=255
            inp=np.ascontiguousarray(view.transpose(2,0,1)[None],dtype=np.float32)/255.
            raw=session().run(['output'],{'image':inp,'mask':m[None,None].astype(np.float32)})[0]
            if not np.isfinite(raw).all():raise ValueError('模型输出异常，请切换「快速修补」。')
            area=raw[0,:,y:y+h,x:x+w].transpose(1,2,0)
            fill=cv2.resize(area,(patch.shape[1],patch.shape[0]),interpolation=cv2.INTER_CUBIC)
            label='LaMa 局部修复' if mode!='AI 整框' else 'LaMa 整框修复'
    if label!='底色拟合':
        fill=_match_tone_and_grain(patch,fill,mask)
        alpha=cv2.GaussianBlur(mask,(5,5),.8)[:,:,None].astype(np.float32)/255.
    else:
        # On confirmed smooth paper, cover any antialiased stroke halo cleanly without edge bleed.
        clean_mask=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)))
        halo=(np.max(np.abs(patch.astype(np.float32)-fill.astype(np.float32)),axis=2)>10)
        clean_mask[halo]=255
        alpha=cv2.GaussianBlur(clean_mask,(3,3),.6)[:,:,None].astype(np.float32)/255.
        alpha=np.maximum(alpha,(clean_mask>0)[:,:,None].astype(np.float32))
    recovered=np.clip(np.rint(patch*(1-alpha)+fill*alpha),0,255).astype('uint8')
    ok,encoded=cv2.imencode('.png',recovered[:,:,::-1])
    if not ok:raise ValueError('无法生成修复图像。')
    return encoded.tobytes(),label
