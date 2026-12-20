"""Local single-page editing. Page coordinates in PDF points, apply operations to a copy."""
from pathlib import Path
import os, io, re, tempfile, math, functools, uuid
from dataclasses import dataclass
import pymupdf as pdf
from PIL import Image, ImageOps
import numpy as np
import faces,cells,rich

pdf.TOOLS.set_small_glyph_heights(True)
ALIAS='Ink'+uuid.uuid4().hex[:10]
BASE = Path(__file__).resolve().parent
FONTS = {'微软雅黑':'msyh.ttc','微软雅黑 粗体':'msyhbd.ttc','宋体':'simsun.ttc','黑体':'simhei.ttf',
         '楷体':'simkai.ttf','仿宋':'simfang.ttf','Arial':'arial.ttf','Arial Bold':'arialbd.ttf',
         'Times New Roman':'times.ttf','Calibri':'calibri.ttf'}
def fontpath(name):
    return str(Path(os.environ['WINDIR']) / 'Fonts' / FONTS[name])

@functools.lru_cache(12)
def font(name):
    return pdf.Font(fontfile=fontpath(name))

# Bundle no system font files. Resolve installed faces by PostScript, family and style.
for name,file in {
    '微软雅黑 细体':'msyhl.ttc','等线':'Deng.ttf','等线 粗体':'Dengb.ttf','等线 细体':'Dengl.ttf',
    '华文细黑':'STXIHEI.TTF','华文楷体':'STKAITI.TTF','华文行楷':'STXINGKA.TTF','方正舒体':'FZSTK.TTF',
    '华文仿宋':'STFANGSO.TTF','华文宋体':'STSONG.TTF','华文中宋':'STZHONGS.TTF','方正姚体':'FZYTK.TTF',
    '隶书':'SIMLI.TTF','幼圆':'SIMYOU.TTF',
    'Times New Roman Bold':'timesbd.ttf','Times New Roman Italic':'timesi.ttf','Times New Roman Bold Italic':'timesbi.ttf',
    'Arial Italic':'ariali.ttf','Arial Bold Italic':'arialbi.ttf','Arial Narrow':'arialn.ttf',
    'Calibri Bold':'calibrib.ttf','Calibri Italic':'calibrii.ttf','Calibri Bold Italic':'calibriz.ttf',
    'Segoe Print':'segoepr.ttf','Segoe Script':'segoesc.ttf','Ink Free':'Inkfree.ttf','Bradley Hand':'BRADHITC.TTF','Comic Sans MS':'comic.ttf',
    'Courier New':'cour.ttf','Courier New Bold':'courbd.ttf','Consolas':'consola.ttf','Consolas Bold':'consolab.ttf',
    'Verdana':'verdana.ttf','Verdana Bold':'verdanab.ttf','Georgia':'georgia.ttf','Georgia Bold':'georgiab.ttf',
    'Tahoma':'tahoma.ttf','Tahoma Bold':'tahomabd.ttf'}.items():
    if (Path(os.environ['WINDIR'])/'Fonts'/file).is_file():FONTS[name]=file

def keyname(n):
    n=re.sub(r'^[A-Z]{6}\+','',n)
    return re.sub(r'(regular|psmt|ps|mt|gb2312|std|identityh|[\s,_.-])','',n.lower())

ALIASES={'msyh':'微软雅黑','microsoftyahei':'微软雅黑','microsoftyaheiui':'微软雅黑','yahei':'微软雅黑',
         'simhei':'黑体','heiti':'黑体','stxihei':'华文细黑','stsong':'宋体','simsun':'宋体','nsimsun':'宋体',
         'fangsong':'仿宋','kaiti':'楷体','stkaiti':'楷体','dengxian':'等线','deng':'等线','youyuan':'幼圆',
         'simli':'隶书','helvetica':'Arial','courier':'Courier New','times':'Times New Roman'}
def guess_font(s):
    n=keyname(s['font'])
    bold=bool(s['flags']&16) or any(k in n for k in ('bold','粗体','semibold'))
    italic=bool(s['flags']&2) or 'italic' in n or 'oblique' in n
    light='light' in n or '细体' in n
    family=re.sub(r'(semibold|bold|italic|oblique|light|粗体|细体)','',n)
    base=ALIASES.get(family) or next((name for name in FONTS if keyname(name)==family),None)
    if not base:
        base='宋体' if ('song' in n or 'sung' in n or '宋' in n) else '楷体' if 'kai' in n else '微软雅黑'
    if not s['text'].isascii() and base.isascii():
        base='微软雅黑'
    suffix=(' Bold' if bold else '')+(' Italic' if italic else '') if base.isascii() else ' 粗体' if bold else ' 细体' if light else ''
    return next((v for v in (base+suffix,base+' Bold' if bold else base,base,'微软雅黑') if v in FONTS),'微软雅黑')

def match_note(b):
    if b.kind=='add':return '在纸面输入文字，也可以在此粘贴长文。'
    if b.kind=='ocr':return '按字形估计字体，请校对识别结果。'
    src=b.source.split('+')[-1] or '未知'
    return '原字体  '+src[:36]+'\n缺字备用  '+b.family

@functools.lru_cache(20)
def specimen_font(family):
    from PIL import ImageFont
    return ImageFont.truetype(fontpath(family),48)

SCRIPT_FONTS={'华文行楷','方正舒体','Segoe Print','Segoe Script','Ink Free','Bradley Hand','Comic Sans MS'}

def visual_match(image,text):
    """Compare normalized silhouettes of the same short string at a common scale."""
    import cv2
    from PIL import ImageDraw
    if len(text.strip())<2 or min(image.shape[:2])<10:return '微软雅黑'
    def norm(mask):
        points=cv2.findNonZero(mask)
        if points is None:return None
        x,y,w,h=cv2.boundingRect(points)
        if min(h,w)<4:return None
        return cv2.GaussianBlur(cv2.resize(mask[y:y+h,x:x+w],(width,42),interpolation=cv2.INTER_AREA),(5,5),1.1)
    text=text.strip()
    original=text
    if len(text)>22:
        text=text[:16]
        image=image[:,:max(1,round(image.shape[1]*len(text)/len(original)))]
    width=min(720,max(64,round(image.shape[1]*42/image.shape[0])))
    # Run Otsu on local-backdrop contrast instead of raw gray: immune to gradients/photos
    # while preserving exact stroke thickness (doesn't fatten thin Songti into Heiti).
    _,combined=ink_mask(image)
    norm_u8=np.clip(np.rint(combined*(255./max(1.,float(combined.max())))),0,255).astype('uint8')
    _,mask=cv2.threshold(norm_u8,0,255,cv2.THRESH_BINARY|cv2.THRESH_OTSU)
    cnt,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    if cnt>1:
        noise=stats[:,cv2.CC_STAT_AREA]<max(2,image.shape[0]*.03)
        mask[noise[labels]]=0
    target=norm(mask)
    options=(['Arial','Arial Bold','Times New Roman','Calibri','Consolas','Segoe Print','Ink Free','Segoe Script','Bradley Hand']
             if text.isascii() else
             ['微软雅黑','微软雅黑 粗体','宋体','楷体','黑体','仿宋','等线','华文楷体','华文行楷','方正舒体'])
    best=options[0];best_err=1e6
    if target is None:return best
    for face in options:
        if face not in FONTS:continue
        f=specimen_font(face)
        x,y,r,b=f.getbbox(text)
        if r<=x or b<=y:continue
        im=Image.new('L',(r-x,b-y))
        ImageDraw.Draw(im).text((-x,-y),text,fill=255,font=f)
        sample=norm(np.array(im))
        if sample is None:continue
        diff=cv2.absdiff(sample,target).mean()+abs(sample.mean()-target.mean())*.52
        if face in SCRIPT_FONTS:diff*=1.05
        if diff<best_err:best=face;best_err=diff
    return best

def rgb(c):
    return tuple(((c >> shift)&255)/255 for shift in (16,8,0))

@dataclass
class Block:
    box: pdf.Rect
    text: str=''
    size: float=12
    family: str='微软雅黑'
    color: int=0x202a35
    kind: str='text'
    baseline: float=0
    score: float=1
    areas: tuple=()
    leading: float=1.30
    source: str=""
    cell: object=None
    alignment: str="left"
    ink_offset: float=0.
    members: tuple=()
    styles: tuple=()
    angle: float=0.
    quad: tuple=()

def native(page):
    result=[]
    strokes=set()
    if any(k=='stroke-text' for k,_ in page.get_bboxlog()):
        for tr in page.get_texttrace():
            if tr['type']==1 and abs((tr.get('linewidth') or 0)-.032*tr['size'])<.01:
                strokes.update((round(pt[0],1),round(pt[1],1)) for _,_,pt,_ in tr['chars'])
    for b in page.get_text('dict',flags=0,sort=True)['blocks']:
        lines=[l for l in b.get('lines',[]) if l['dir'][0]>.99 and l['spans']]
        for item in lines:
            group=[item]
            chunks=[s for l in group for s in l['spans']]
            main=max(chunks,key=lambda s:len(s['text']))
            if strokes:
                for span in chunks:
                    x,y=span['origin']
                    span['ink_stroke']=(round(x,1),round(y,1)) in strokes
            # Prefer the regular face as the base when only some words are bold.
            regular=[s for s in chunks if not s['flags']&16]
            if regular and len(regular)<len(chunks):main=max(regular,key=lambda s:len(s['text']))
            txt='\n'.join(''.join(s['text'] for s in l['spans']) for l in group)
            if not txt.strip() or not any(s.get('alpha',255) for s in chunks): continue
            areas=tuple(pdf.Rect(l['bbox']) for l in group)
            box=pdf.Rect(areas[0])
            for a in areas: box|=a
            box &= page.rect
            if box.is_empty: continue
            size=main['size']
            lead=1.25
            if len(areas)>1:
                lead=max(1.0,(areas[-1].y0-areas[0].y0)/max(1,size)/(len(areas)-1))
            result.append(Block(box,txt,size,guess_font(main),main['color'],'text',
                                chunks[0]['origin'][1]-box.y0,1,areas,lead,main['font'],styles=rich.collect(chunks,main)))
    # A PDF may have separate drawing commands for the replaced substring.
    joined=[]
    for item in result:
        prev=joined[-1] if joined else None
        if (prev and abs(prev.box.y0-item.box.y0)<.36 and abs(prev.box.x1-item.box.x0)<.45
                and prev.family==item.family and prev.color==item.color and abs(prev.size-item.size)<.1):
            prev.box|=item.box
            prev.styles+=rich.shifted(item.styles,len(prev.text))
            prev.text+=item.text
            prev.areas=(pdf.Rect(prev.box),)
        else:joined.append(item)
    return joined

def render(page,scale,rect=None):
    r=page.rect if rect is None else rect
    scale=min(scale, math.sqrt(17000000/max(1,r.get_area())),10000/max(r.width,r.height,1))
    pix=page.get_pixmap(matrix=pdf.Matrix(scale,scale),clip=r,alpha=False,colorspace=pdf.csRGB,annots=False)
    return np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width,3).copy(),scale,pix.x,pix.y

def bitmap(path):
    with Image.open(path) as im:
        if im.width*im.height>60000000: raise ValueError('图片过大，请先缩小至 6000 万像素以内。')
        im=ImageOps.exif_transpose(im).convert('RGBA')
        out=Image.new('RGB',im.size,'white')
        out.paste(im,mask=im.getchannel('A'))
        f=io.BytesIO()
        out.save(f,format='PNG')
        return f.getvalue(),out.width,out.height

def load(path):
    if Path(path).suffix.lower()!='.pdf':
        data,w,h=bitmap(path)
        d=pdf.open()
        k=842/max(w,h)
        p=d.new_page(width=w*k,height=h*k)
        p.insert_image(p.rect,stream=data)
    else:
        d=pdf.open(stream=Path(path).read_bytes(),filetype='pdf')
        if d.needs_pass or not d.permissions & pdf.PDF_PERM_MODIFY:
            raise ValueError('文件已加密或限制编辑。请用你有权编辑的副本。')
        if d.get_sigflags()>0 or any(w.field_type==pdf.PDF_WIDGET_TYPE_SIGNATURE for p in d if p.first_widget for w in p.widgets()):
            raise ValueError('文件包含签名或签名栏。为保护签名，暂不支持编辑。')
        if not d.page_count: raise ValueError('文档没有页面。')
        for p in d:
            if p.rotation: p.remove_rotation()
    return d.tobytes()

@functools.lru_cache(1)
def model():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=4,inter_op_num_threads=1)

def ink_mask(arr):
    """Extract foreground text strokes robustly over textured, gradient, or mixed backgrounds."""
    import cv2
    gray=cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY)
    edge=np.hstack([gray[0],gray[-1],gray[:,0],gray[:,-1]])
    light=np.median(edge)>120
    k=max(3,min(51,int(min(gray.shape)*.45)|1))
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
    bg_primary=cv2.morphologyEx(gray,cv2.MORPH_CLOSE if light else cv2.MORPH_OPEN,kernel)
    diff=cv2.absdiff(gray,bg_primary)
    # Include Lab chromatic contrast so colored text on equal-luminance backgrounds is preserved.
    lab=cv2.cvtColor(arr,cv2.COLOR_RGB2LAB).astype(np.float32)
    ab_edge=np.vstack([lab[0,:,1:],lab[-1,:,1:],lab[:,0,1:],lab[:,-1,1:]])
    ab_med=np.median(ab_edge,axis=0)
    chroma=np.linalg.norm(lab[:,:,1:]-ab_med,axis=2)
    combined=np.maximum(diff.astype(np.float32),chroma*.85)
    limit=max(10.,min(65.,float(np.percentile(combined,96))*.26))
    mask=(combined>limit).astype('uint8')*255
    return mask,combined

def sample_ink_color(crop,mask,diff):
    """Sample ink color from stroke core pixels to avoid background bleed on thin/antialiased edges."""
    import cv2
    if not np.any(mask>0):return [25,32,36]
    dist=cv2.distanceTransform((mask>0).astype('uint8'),cv2.DIST_L2,3)
    peak=float(dist.max())
    core=(mask>0)&(diff>=np.percentile(diff[mask>0],75))
    if peak>=1.6:
        ridge=core&(dist>=peak*.45)
        if np.count_nonzero(ridge)>=6:core=ridge
    ink=crop[core]
    if not len(ink):ink=crop[mask>0]
    return np.median(ink,axis=0).astype(int).tolist() if len(ink) else [25,32,36]

def enhance_contrast(arr):
    """Normalize uneven illumination and lift faint handwriting / complex-bg contrast."""
    import cv2
    lab=cv2.cvtColor(arr,cv2.COLOR_RGB2LAB)
    l,a,b=cv2.split(lab)
    tile=max(4,min(8,min(arr.shape[:2])//24 or 4))
    clahe=cv2.createCLAHE(clipLimit=2.6,tileGridSize=(tile,tile))
    merged=cv2.merge([clahe.apply(l),a,b])
    return cv2.cvtColor(merged,cv2.COLOR_LAB2RGB)

def polygon_geometry(pts):
    """Order 4 OCR polygon vertices as (TL, TR, BR, BL), returning angle (deg) and true (w, h)."""
    p=np.array(pts,dtype=np.float32).reshape(4,2)
    # Identify the two longer (text-direction) edges vs short (height) edges.
    edges=[(i,(i+1)%4,float(np.hypot(*(p[(i+1)%4]-p[i])))) for i in range(4)]
    pair0=(edges[0][2]+edges[2][2])*.5
    pair1=(edges[1][2]+edges[3][2])*.5
    if pair1>pair0*1.15:
        p=np.roll(p,-1,axis=0)
    # Ensure p[0]->p[1] runs left-to-right (or top-to-bottom if nearly vertical).
    dx,dy=float(p[1,0]-p[0,0]),float(p[1,1]-p[0,1])
    if dx<0 or (abs(dx)<1e-3 and dy<0):
        p=np.array([p[2],p[3],p[0],p[1]],dtype=np.float32)
    # Ensure p[3] is below p[0] relative to the top edge normal.
    v01=p[1]-p[0]; v03=p[3]-p[0]
    if v01[0]*v03[1]-v01[1]*v03[0]<0:
        p=np.array([p[3],p[2],p[1],p[0]],dtype=np.float32)
    top_v=p[1]-p[0]; bot_v=p[2]-p[3]
    avg_v=(top_v+bot_v)*.5
    angle=math.degrees(math.atan2(float(avg_v[1]),float(avg_v[0])))
    if angle>90:angle-=180
    elif angle<=-90:angle+=180
    rot_w=max(2.,float((np.hypot(*top_v)+np.hypot(*bot_v))*.5))
    rot_h=max(2.,float((np.hypot(*(p[3]-p[0]))+np.hypot(*(p[2]-p[1])))*.5))
    if abs(angle)<1.8 or abs(angle)>65.:
        angle=0.
    return p,angle,rot_w,rot_h

def deskew_crop(image,quad_px,rot_w,rot_h):
    """Perspective-warp an oriented text quad into a crisp upright rectangular crop."""
    import cv2
    w=max(8,int(round(rot_w)))
    h=max(8,int(round(rot_h)))
    dst=np.array([[0,0],[w-1,0],[w-1,h-1],[0,h-1]],dtype=np.float32)
    M=cv2.getPerspectiveTransform(quad_px.astype(np.float32),dst)
    return cv2.warpPerspective(image,M,(w,h),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)

def _rec_best(ocr,crops,current_text,current_score,min_gain=0.04):
    """Run direct recognizer on upright/enhanced crops and accept only confident improvements."""
    best_t,best_s=current_text,float(current_score)
    valid=[c[:,:,::-1].copy() for c in crops if c is not None and min(c.shape[:2])>=6]
    if not valid:return best_t,best_s
    try:
        recs,_=ocr.text_rec(valid)
    except Exception:
        return best_t,best_s
    for txt,sc in (recs or []):
        txt=(txt or '').strip(); sc=float(sc or 0.)
        if not txt:continue
        if (not best_t and sc>=0.30) or (sc>=best_s+min_gain):
            best_t,best_s=txt,sc
    return best_t,best_s

def stroke_bounds(image,a,b,c,d):
    # OCR can cut through a thin initial/final stroke or descender (g/y/p/q). Extend
    # connected strokes with a small margin and a hard cap on growth.
    import cv2
    h,w=image.shape[:2]
    pad=max(3,min(round((d-b)*.20),28))
    l,t=max(0,a-pad),max(0,b-pad)
    r,u=min(w,c+pad),min(h,d+pad)
    margin=min(4,max(2,round((d-b)*.045)))
    mask,_=ink_mask(image[t:u,l:r])
    if np.mean(mask>0)>.35:
        return max(0,a-margin),max(0,b-margin),min(w,c+margin),min(h,d+margin)
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    ids=np.unique(labels[b-t:d-t,a-l:c-l])
    left,top,right,bottom=a,b,c,d
    for i in ids:
        if not i:continue
        x,y,sw,sh,area=stats[i]
        if area<3 or sw>=r-l or sh>=u-t:continue
        left=min(left,x+l-margin);right=max(right,x+l+sw+margin)
        top=min(top,y+t-margin);bottom=max(bottom,y+t+sh+margin)
    return max(l,min(left,a-1)),max(t,min(top,b-1)),min(r,max(right,c+1)),min(u,max(bottom,d+margin))

def _merge_focused_row(found):
    """Merge horizontal word fragments on the same row inside a user-selected box."""
    if not found or len(found)<2:return found
    items=[]
    for poly,txt,sc in found:
        pts=np.array(poly,dtype=np.float32).reshape(4,2)
        _,ang,rw,rh=polygon_geometry(pts)
        a,b=pts.min(0); c,d=pts.max(0)
        items.append([pts,txt,float(sc),ang,float(a),float(b),float(c),float(d)])
    items.sort(key=lambda it:(it[5],it[4]))
    rows=[]
    for it in items:
        placed=False
        for row in rows:
            ref=row[-1]
            if abs(ref[3])>=6. or abs(it[3])>=6. or abs(ref[3]-it[3])>=5.:continue
            h_ref=max(1.,ref[7]-ref[5]); h_it=max(1.,it[7]-it[5])
            ov=min(ref[7],it[7])-max(ref[5],it[5])
            if ov>=.45*min(h_ref,h_it) and .50<=h_it/h_ref<=2.0:
                row.append(it); placed=True; break
        if not placed:rows.append([it])
    merged=[]
    for row in rows:
        row.sort(key=lambda it:it[4])
        if len(row)==1:
            it=row[0]; merged.append((it[0].tolist(),it[1],it[2]))
            continue
        cur=[row[0]]
        for it in row[1:]:
            prev=cur[-1]
            gap=it[4]-prev[6]
            h_avg=((prev[7]-prev[5])+(it[7]-it[5]))*.5
            if gap<=h_avg*2.2:
                cur.append(it)
            else:
                pts=np.vstack([x[0] for x in cur])
                a,b=pts.min(0); c,d=pts.max(0)
                txt=''
                for x in cur:
                    t=x[1].strip()
                    if txt and txt[-1:].isascii() and t[:1].isascii():txt+=' '
                    txt+=t
                merged.append(([[a,b],[c,b],[c,d],[a,d]],txt,min(x[2] for x in cur)))
                cur=[it]
        pts=np.vstack([x[0] for x in cur])
        a,b=pts.min(0); c,d=pts.max(0)
        txt=''
        for x in cur:
            t=x[1].strip()
            if txt and txt[-1:].isascii() and t[:1].isascii():txt+=' '
            txt+=t
        merged.append(([[a,b],[c,b],[c,d],[a,d]],txt,min(x[2] for x in cur)))
    return merged

import threading
_reader_lock=threading.Lock()

def recognize(image,z,x,y,limit,focused=False):
    with _reader_lock:
        return _recognize_locked(image,z,x,y,limit,focused=focused)

def _recognize_locked(image,z,x,y,limit,focused=False):
    import cv2
    ocr=model()
    pad=0
    work=image
    if focused and min(image.shape[:2])>=8:
        pad=max(16,min(36,round(min(image.shape[:2])*.32)))
        work=cv2.copyMakeBorder(image,pad,pad,pad,pad,cv2.BORDER_REPLICATE)
    found,_=ocr(work[:,:,::-1].copy())
    # Retry with contrast normalization & looser detection on difficult handwritten / low-contrast boxes.
    if focused and (not found or max(float(s) for _,_,s in found)<0.65):
        enh=enhance_contrast(work)
        try:
            alt,_=ocr(enh[:,:,::-1].copy(),box_thresh=0.28,thresh=0.18)
        except TypeError:
            alt,_=ocr(enh[:,:,::-1].copy())
        if alt and (not found or max(float(s) for _,_,s in alt)>max(float(s) for _,_,s in found)+0.04):
            found=alt
    # Final fallback for tight user-selected handwritten/stylized single-line boxes missed by DBNet.
    if focused and not found and min(image.shape[:2])>=8:
        txt,sc=_rec_best(ocr,[image,enhance_contrast(image)],'',0.,min_gain=0.)
        if txt:
            h0,w0=image.shape[:2]
            found=[([[pad,pad],[pad+w0-1,pad],[pad+w0-1,pad+h0-1],[pad,pad+h0-1]],txt,sc)]
    if focused and found and len(found)>1:
        found=_merge_focused_row(found)
    out=[]
    h_img,w_img=image.shape[:2]
    for polygon,txt,score in (found or []):
        pts=np.array(polygon,dtype=np.float32)-pad
        pts[:,0]=np.clip(pts[:,0],0,max(0,w_img-1))
        pts[:,1]=np.clip(pts[:,1],0,max(0,h_img-1))
        quad_px,angle,rot_w,rot_h=polygon_geometry(pts)
        a,b=np.maximum(0,np.floor(quad_px.min(0)).astype(int))
        c,d=np.minimum([w_img,h_img],np.ceil(quad_px.max(0)).astype(int))
        if d<=b+1 or c<=a+1: continue
        if abs(angle)>=1.8:
            crop=deskew_crop(image,quad_px,rot_w,rot_h)
            txt,score=_rec_best(ocr,[crop,enhance_contrast(crop)],txt,score,min_gain=0.02)
            mask,diff=ink_mask(crop)
            col=sample_ink_color(crop,mask,diff)
            rect=pdf.Rect((a+x)/z,(b+y)/z,(c+x)/z,(d+y)/z)&limit
            if rect.is_empty: continue
            quad_pdf=tuple((float((px+x)/z),float((py+y)/z)) for px,py in quad_px)
            face=visual_match(crop,txt)
            w_pt,h_pt=rot_w/z,rot_h/z
            size=min(h_pt*.9,w_pt/max(.3,specimen_font(face).getlength(txt)/48))
            size,base,offset=faces.fit_scan(crop,txt,face,z,size)
            out.append(Block(rect,txt,round(max(4,size),1),face,int(col[0]*65536+col[1]*256+col[2]),'ocr',
                             base,float(score),ink_offset=offset,angle=round(angle,2),quad=quad_pdf))
        else:
            a,b,c,d=stroke_bounds(image,a,b,c,d)
            if any(ch in 'gjpqy' for ch in txt):
                d=min(h_img,d+max(2,round((d-b)*.10)))
            crop=image[b:d,a:c]
            if float(score)<0.82 and min(crop.shape[:2])>=8:
                txt,score=_rec_best(ocr,[enhance_contrast(crop)],txt,score,min_gain=0.04)
            mask,diff=ink_mask(crop)
            col=sample_ink_color(crop,mask,diff)
            rect=pdf.Rect((a+x)/z,(b+y)/z,(c+x)/z,(d+y)/z)&limit
            if rect.is_empty: continue
            face=visual_match(crop,txt)
            size=min(rect.height*.9,rect.width/max(.3,specimen_font(face).getlength(txt)/48))
            size,base,offset=faces.fit_scan(crop,txt,face,z,size)
            out.append(Block(rect,txt,round(max(4,size),1),face,int(col[0]*65536+col[1]*256+col[2]),'ocr',
                             base,float(score),ink_offset=offset))
    return out

def repair(page,box,mode):
    import cv2
    if mode=='白底':
        page.draw_rect(box,color=None,fill=(1,1,1))
        return
    arr,z,x,y=render(page, min(5,2400/max(box.width,box.height)),box)
    border=np.vstack([arr[0],arr[-1],arr[:,0],arr[:,-1]])
    col=np.median(border,axis=0)/255.
    spread=np.ptp(np.percentile(border,[5,95],axis=0),axis=0)
    if mode=='纯色' or (spread.max()<=17 and min(col)>.71):
        page.draw_rect(box,color=None,fill=tuple(col.tolist()))
        return
    mask,_=ink_mask(arr)
    mask=cv2.dilate(mask,np.ones((3,3),np.uint8))
    restored=cv2.inpaint(arr,mask,4,cv2.INPAINT_TELEA)
    buf=io.BytesIO()
    Image.fromarray(restored).save(buf,format='PNG')
    page.insert_image(box,stream=buf.getvalue(),keep_proportion=False)

from typeset import break_lines as wrap, choose, localized

def layout(block,text,family,size,flow):
    r=block.box
    face=font(family)
    if not text.strip(): return [],[],size,0
    if len(text)>60000: raise ValueError('单次修改请控制在 6 万字以内。')
    for ch in set(text)-{'\n',' '}:
        if not face.has_glyph(ord(ch),fallback=0):
            raise ValueError('当前字体缺少字符「'+ch+'」，请改用其他字体。')
    def measure(s):
        lines=wrap(text,face,s,r.width)
        top=(block.baseline/block.size if block.baseline and block.size else .84)*s
        count=max(0,1+math.floor((r.height-top-.16*s+.35)/(s*block.leading)))
        if any(face.text_length(l,fontsize=s)>r.width+.4 for l in lines): count=0
        return lines,count,top
    lines,n,top=measure(size)
    if (len(lines)>n and flow=='适应原框') or (n<1 and flow=='自动续页'):
        lo,hi=min(4,size),size
        if len(text)>20000: raise ValueError('文字较长，请选择「自动续页」。')
        for _ in range(10):
            mid=(lo+hi)/2
            a,b,_=measure(mid)
            if (1 if flow=='自动续页' else len(a))<=b: lo=mid
            else: hi=mid
        size=math.floor(lo*100)/100
        lines,n,top=measure(size)
    if n<1 or (len(lines)>n and flow!='自动续页'):
        raise OverflowError('原框放不下这些文字。请减小字号，或选择「自动续页」。')
    if len(lines)==1 and not block.baseline: top=(r.height-size)*.5+.84*size
    return lines[:n],lines[n:],size,top

def erase_text(page,block):
    if any(a.type[0]==pdf.PDF_ANNOT_REDACT for a in page.annots()):
        raise ValueError('本页已有待处理的涂黑批注，暂不支持直接改字。')
    for area in block.areas or (block.box,):
        r=pdf.Rect(area)
        # Only the middle strip needs to hit the glyphs. Avoid adjacent rows.
        r.y0+=area.height*.28; r.y1-=area.height*.28
        r.x0+=min(.2,area.width*.1); r.x1-=min(.2,area.width*.1)
        page.add_redact_annot(r,fill=False,cross_out=False)
    page.apply_redactions(images=0,graphics=0,text=0)

def _rotated_quad_for_box(box,angle,quad=()):
    """Compute a centered rotated quad for manual angle adjustment on OCR blocks."""
    rad=math.radians(angle)
    ux,uy=math.cos(rad),math.sin(rad)
    vx,vy=-uy,ux
    if len(quad)==4:
        tl,tr,br,bl=quad
        cx=sum(p[0] for p in quad)/4.; cy=sum(p[1] for p in quad)/4.
        rw=(math.hypot(tr[0]-tl[0],tr[1]-tl[1])+math.hypot(br[0]-bl[0],br[1]-bl[1]))*.5
        rh=(math.hypot(bl[0]-tl[0],bl[1]-tl[1])+math.hypot(br[0]-tr[0],br[1]-tr[1]))*.5
    else:
        cx,cy=(box.x0+box.x1)*.5,(box.y0+box.y1)*.5
        rw,rh=box.width,box.height
    hw,hh=rw*.5,rh*.5
    return (
        (cx-hw*ux-hh*vx,cy-hw*uy-hh*vy),
        (cx+hw*ux-hh*vx,cy+hw*uy-hh*vy),
        (cx+hw*ux+hh*vx,cy+hw*uy+hh*vy),
        (cx-hw*ux+hh*vx,cy-hw*uy+hh*vy),
    )

def edit(doc,index,block,text,family,size,color,flow='适应原框',background='快速修补',patch=None,report=None,styles=(),alignment=None,latin=None,angle=None,blend=False):
    from dataclasses import replace as dc_replace
    text,marks=rich.normalize(text,styles)
    page=doc[index];origin=block
    align='left';why='原框'
    eff_angle=float(origin.angle if angle is None else angle)
    eff_quad=origin.quad
    if origin.kind=='ocr' and abs(eff_angle)>=1.8:
        if angle is not None and abs(eff_angle-getattr(origin,'angle',0.))>=0.05:
            eff_quad=_rotated_quad_for_box(origin.box,eff_angle,origin.quad)
        elif len(eff_quad)!=4:
            eff_quad=_rotated_quad_for_box(origin.box,eff_angle)
    elif origin.kind=='ocr' and angle is not None and abs(eff_angle)<1.8:
        eff_angle=0.; eff_quad=()
    tilted=origin.kind=='ocr' and abs(eff_angle)>=1.8 and len(eff_quad)==4
    rot_w=rot_h=0.
    if tilted:
        tl,tr,br,bl=eff_quad
        rot_w=max(2.,(math.hypot(tr[0]-tl[0],tr[1]-tl[1])+math.hypot(br[0]-bl[0],br[1]-bl[1]))*.5)
        rot_h=max(2.,(math.hypot(bl[0]-tl[0],bl[1]-tl[1])+math.hypot(br[0]-tr[0],br[1]-tr[1]))*.5)
        work_block=dc_replace(origin,box=pdf.Rect(0,0,rot_w,rot_h),areas=(pdf.Rect(0,0,rot_w,rot_h),))
    else:
        work_block=block
    resource=None
    if origin.kind=='text' and origin.family==family and text.strip():
        try:resource=faces.original_codes(page,origin)
        except (ValueError,RuntimeError,ZeroDivisionError):pass
    if latin:
        size,top,aspect=latin
        rows,extra=[text],[]
        if any(not font(family).has_glyph(ord(c),fallback=0) for c in text):
            raise ValueError('字体缺字，请手动选择字体。')
    elif tilted:
        rows,extra,size,top=layout(work_block,text,family,size,'适应原框' if flow=='智能排版' else flow)
        why='倾斜原位'
    elif origin.cell is not None:
        block,rows,extra,size,top,align,why=cells.layout_cell(origin,text,family,size,flow)
    elif flow=='智能排版':
        small=None if styles or alignment else localized(page,block,text,family,size,color)
        if small:
            block,text=small
            size=block.size
            rows,extra,top=[text],[],block.baseline
            why='仅改动差异文字'
        else:
            block,rows,extra,size,top,align,why=choose(page,block,text,family,size)
    else:
        rows,extra,size,top=layout(block,text,family,size,flow)
    if not latin and origin.kind=='ocr' and not origin.cell and origin.baseline and len(rows)==1:
        box_h=rot_h if tilted else block.box.height
        top=min(box_h-size*.08,max(.72*size,origin.baseline))
    r=pdf.Rect(block.box)
    if alignment:
        align=alignment
        if origin.cell is not None:
            pad=min(3.,origin.cell.width*.04)
            r=origin.cell+(pad,0,-pad,0)
        elif origin.kind=='text' and len(origin.areas)==1 and flow=='智能排版' and len(rows)==1:
            from document_ops import line_frame
            r=line_frame(page,origin,r)
    if report is not None:report.update(reason=why,align=align,box=r,rows=len(rows),size=size)
    orig_crop=None
    if block.kind=='ocr' and blend and rows:
        orig_crop=render(page,min(4.,1600/max(1.,origin.box.width,origin.box.height)),origin.box)[0]
    blended_visual=False
    if block.kind=='text':erase_text(page,block if why=='仅改动差异文字' else origin)
    elif block.kind=='ocr':
        if any((origin.box & pdf.Rect(w[:4])).get_area()>0 for w in page.get_text('words')):
            erase_text(page,origin)
        if background in ('智能修复','AI 笔画','AI 整框','AI 精细'):
            if patch is None:
                import restore
                patch=restore.repair_data(restore.prepare(page,origin,background),background)
            stream=patch[0]
            if blend and rows and not marks:
                fits_patch=(not tilted) or all((origin.box+(-1,-1,1,1)).contains(pdf.Point(px,py)) for px,py in eff_quad)
                if fits_patch:
                    import scan_blend
                    stream=scan_blend.composite_text(stream,orig_crop,origin.box,rows,family,size,color,block.leading,top,align,
                                                     origin.ink_offset if (origin.cell is None and not alignment) else 0.,
                                                     eff_angle if tilted else 0.,eff_quad if tilted else (),styles,latin)
                    blended_visual=True
            page.insert_image(origin.box,stream=stream,keep_proportion=False)
            if report is not None:report.update(repair=patch[1]+(' · 质感融合' if blended_visual else ''))
        else:repair(page,origin.box,background)
    palette=rich.Painter(text,marks,family)
    def paint(p,lines,x,y,align='left',width=None,ang=0.,invisible=False):
        rad=math.radians(ang) if abs(ang)>=1.8 else 0.
        ux,uy=(math.cos(rad),math.sin(rad)) if abs(ang)>=1.8 else (1.,0.)
        vx,vy=(-uy,ux) if abs(ang)>=1.8 else (0.,1.)
        for i,line in enumerate(lines):
            if not line.strip():
                list(palette.parts(line));continue
            shift=0
            span_w=width or (rot_w if abs(ang)>=1.8 else r.width)
            if align!='left':
                space=max(0,span_w-font(family).text_length(line,fontsize=size))
                shift=space/2 if align=='center' else space
            length=font(family).text_length(line,fontsize=size)
            if origin.kind=='ocr' and origin.cell is None and not alignment:
                shift=max(0,min(origin.ink_offset,span_w-length))
            dy_line=i*size*block.leading
            lx=x+shift*ux+dy_line*vx
            ly=y+shift*uy+dy_line*vy
            palette.draw(p,line,lx,ly,size,color,resource if p is page else None,angle=ang,invisible=invisible)
            used_fonts=palette.fonts
            if report is not None:report['font']=next(iter(used_fonts)) if len(used_fonts)==1 else '原字形 + 缺字补齐'
    if tilted:
        tl=eff_quad[0]
        rad=math.radians(eff_angle)
        ux,uy=math.cos(rad),math.sin(rad)
        vx,vy=-uy,ux
        if latin:
            shift=max(0,min(origin.ink_offset,rot_w-font(family).text_length(text,fontsize=size)))
            pt=pdf.Point(tl[0]+shift*ux+top*vx,tl[1]+shift*uy+top*vy)
            page.insert_text(pt,text,fontsize=size,fontfile=fontpath(family),fontname=ALIAS+str(list(FONTS).index(family)),
                             color=rgb(color),render_mode=3 if blended_visual else 0,
                             morph=(pt,pdf.Matrix(aspect,1)*pdf.Matrix(-eff_angle)))
        else:
            paint(page,rows,tl[0]+top*vx,tl[1]+top*vy,align,rot_w,ang=eff_angle,invisible=blended_visual)
    elif latin:
        pt=pdf.Point(r.x0+max(0,min(origin.ink_offset,r.width-font(family).text_length(text,fontsize=size))),r.y0+top)
        page.insert_text(pt,text,fontsize=size,fontfile=fontpath(family),fontname=ALIAS+str(list(FONTS).index(family)),
                         color=rgb(color),render_mode=3 if blended_visual else 0,morph=(pt,pdf.Matrix(aspect,1)))
    else:paint(page,rows,r.x0,r.y0+top,align,invisible=blended_visual)
    count=0
    if extra:
        width,height=page.rect.width,page.rect.height
        margin=min(48,width*.09,height*.09)
        usable=width-2*margin
        # Consume the exact source through the last fitted row, carrying explicit breaks.
        offset=0
        for ln in rows:
            if not text.startswith(ln,offset):
                while offset<len(text) and text[offset]==' ' and not text.startswith(ln,offset):offset+=1
            if not text.startswith(ln,offset):raise ValueError('无法安全断行，请调整选区。')
            offset+=len(ln)
            if offset<len(text) and text[offset]=='\n':offset+=1
        palette.offset=offset
        rest=wrap(text[offset:],font(family),size,usable)
        capacity=int((height-margin*2)/(size*block.leading))
        if not capacity or max(font(family).text_length(t,fontsize=size) for t in rest)>usable+1:
            raise ValueError('续页无法容纳当前字号，请缩小字号。')
        for start in range(0,len(rest),capacity):
            count+=1
            p=doc.new_page(pno=index+count,width=width,height=height)
            paint(p,rest[start:start+capacity],margin,margin+size,alignment or 'left',usable)
    return size,count

def replace_picture(page,box,path):
    data,w,h=bitmap(path)
    with Image.open(io.BytesIO(data)) as im:
        out=ImageOps.fit(im,(max(1,round(box.width*min(w/box.width,h/box.height))),
                              max(1,round(box.height*min(w/box.width,h/box.height)))))
        buf=io.BytesIO(); out.save(buf,format='PNG')
    page.insert_image(box,stream=buf.getvalue(),keep_proportion=False)

def export(raw,src,dest):
    dest=Path(dest).resolve()
    if src and (Path(src).resolve()==dest or (dest.exists() and os.path.samefile(src,dest))):
        raise ValueError('请给副本换个名字，原文件将保持不变。')
    fd,temp=tempfile.mkstemp(suffix='.pdf',dir=dest.parent)
    os.close(fd)
    try:
        with pdf.open(stream=raw,filetype='pdf') as d:
            d.subset_fonts()
            d.save(temp,garbage=3,deflate=True)
        with pdf.open(temp) as check:
            check[0].get_pixmap(matrix=pdf.Matrix(.15,.15))
        os.replace(temp,dest)
    finally:
        Path(temp).unlink(missing_ok=True)

def paragraphs(blocks,page=None):
    from paragraphs import group
    return group(blocks,page)
