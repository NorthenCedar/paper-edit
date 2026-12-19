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
    return ort.InferenceSession(str(WEIGHTS),options,providers=['CPUExecutionProvider'])

def prepare(page,block,mode=None):
    from engine import render
    box=block.box
    z=min(6.,448/max(1,box.width,box.height))
    if mode=='AI 精细':
        # Three overlapping crops at most. The minor axis fits a single tile.
        z=min(7.,1120/max(1,box.width,box.height),422/max(1,min(box.width,box.height)))
    x=(box.x0+box.x1)*.5;y=(box.y0+box.y1)*.5
    import pymupdf as pdf
    canvas=pdf.Rect(x-256/z,y-256/z,x+256/z,y+256/z)&page.rect
    if mode=='AI 精细':
        dx=max(256/z,box.width*.5+56/z)
        dy=max(256/z,box.height*.5+56/z)
        canvas=pdf.Rect(x-dx,y-dy,x+dx,y+dy)&page.rect
    source,z,ox,oy=render(page,z,canvas)
    x0=max(0,round(box.x0*z-ox));y0=max(0,round(box.y0*z-oy))
    w=max(1,round(box.width*z));h=max(1,round(box.height*z))
    patch,_,_,_=render(page,min(5.,2000/max(1,box.width,box.height)),box)
    return source,patch,(x0,y0,w,h),block.color

def detect(arr,color):
    """Separate strokes from the surrounding paper, even on dark or coloured paper."""
    rgb=arr.astype(np.float32)
    h,w=arr.shape[:2]
    edge=np.vstack([arr[0],arr[-1],arr[:,0],arr[:,-1]]).astype(np.float32)
    bg=np.median(edge,axis=0)
    ink=np.array([(color>>16)&255,(color>>8)&255,color&255],np.float32)
    delta=ink-bg
    # Suppress long gradients and textures using local channel contrast.
    k=min(81,max(5,int(min(w,h)*.58)|1))
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
    light=bg.mean()>=ink.mean()
    backdrop=cv2.morphologyEx(arr,cv2.MORPH_CLOSE if light else cv2.MORPH_OPEN,kernel)
    intensity=np.max(cv2.absdiff(arr,backdrop),axis=2)
    cutoff=max(9,min(55,np.percentile(intensity,97)*.23))
    norm=np.linalg.norm(delta)
    distance=np.linalg.norm(rgb-ink,axis=2)
    if norm>40:
        near=(distance<max(23,min(100,norm*.40)))
        mask=near|((intensity>cutoff)&(distance<norm*.81))
        if np.mean(near)<.004:mask=intensity>cutoff
    else:
        mask=intensity>cutoff
    mask=mask.astype('uint8')*255
    if mask.mean()<.5:mask[:]=255
    radius=max(1,min(5,round(min(w,h)*.036)))
    mask=cv2.dilate(mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(radius*2+1,)*2))
    return mask,bg

def smooth_paper(patch,mask):
    # Fit a plane through unmasked paper, only accept it on very smooth surfaces.
    h,w=mask.shape
    step=max(1,int(np.sqrt(w*h/9000)))
    yi,xi=np.where(mask[::step,::step]==0)
    if len(xi)<max(16,.24*h*w/step**2):return None
    ys=yi*step;xs=xi*step
    design=np.column_stack([np.ones_like(xs),xs,ys])
    obs=patch[ys,xs].astype(float)
    coefs=np.linalg.lstsq(design,obs,rcond=None)[0]
    if np.percentile(np.abs(design@coefs-obs),94)>5:return None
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
    source,patch,(x,y,w,h),color=data
    mask,bg=detect(patch,color)
    fill=smooth_paper(patch,mask) if mode=='智能修复' else None
    label='底色拟合'
    if mode=='AI 精细':
        fill=fine_restore(source,mask,x,y,w,h)
        label='LaMa 精细修复'
    if fill is None:
        # Pad beyond the physical page edge, never stretch the document to a square.
        height,width=source.shape[:2]
        view=cv2.copyMakeBorder(source,0,max(0,512-height),0,max(0,512-width),cv2.BORDER_REFLECT)[:512,:512]
        m=np.zeros((512,512),np.uint8)
        m[y:y+h,x:x+w]=cv2.resize(mask,(w,h),interpolation=cv2.INTER_AREA)
        m=cv2.dilate((m>6).astype('uint8'),np.ones((3,3),np.uint8))
        if mode=='AI 整框':
            m[y:y+h,x:x+w]=1
            mask[:]=255
        inp=np.ascontiguousarray(view.transpose(2,0,1)[None],dtype=np.float32)/255.
        raw=session().run(['output'],{'image':inp,'mask':m[None,None].astype(np.float32)})[0]
        if not np.isfinite(raw).all():raise ValueError('模型输出异常，请切换「快速修补」。')
        area=raw[0,:,y:y+h,x:x+w].transpose(1,2,0)
        fill=cv2.resize(area,(patch.shape[1],patch.shape[0]),interpolation=cv2.INTER_CUBIC)
        label='LaMa 局部修复' if mode!='AI 整框' else 'LaMa 整框修复'
    alpha=cv2.GaussianBlur(mask,(5,5),.8)[:,:,None].astype(np.float32)/255.
    recovered=np.clip(np.rint(patch*(1-alpha)+fill*alpha),0,255).astype('uint8')
    ok,encoded=cv2.imencode('.png',recovered[:,:,::-1])
    if not ok:raise ValueError('无法生成修复图像。')
    return encoded.tobytes(),label
