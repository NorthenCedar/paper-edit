"""Local single-page editing. Page coordinates in PDF points, apply operations to a copy."""
from pathlib import Path
import os, io, re, tempfile, math, functools, uuid
from dataclasses import dataclass
import pymupdf as pdf
from PIL import Image, ImageOps
import numpy as np
import faces,cells,rich
import local_fonts

pdf.TOOLS.set_small_glyph_heights(True)
ALIAS='Ink'+uuid.uuid4().hex[:10]
def local_alias(page,suffix):
    # Reopening a subsetted export in this process can resolve an old Ink name
    # to a font without a Unicode cmap. Never send fresh text through that subset.
    names={a[4]:a[3] for a in page.get_fonts()}
    if isinstance(suffix,int):
        private=local_fonts.entries.get(list(FONTS)[suffix])
        if private:suffix='L'+private.digest[:14]
    tag=ALIAS+str(suffix)
    while tag in names and '+' in names[tag]:
        tag+='F'
    return tag

BASE = Path(__file__).resolve().parent
FONTS = {'微软雅黑':'msyh.ttc','微软雅黑 粗体':'msyhbd.ttc','宋体':'simsun.ttc','黑体':'simhei.ttf',
         '楷体':'simkai.ttf','仿宋':'simfang.ttf','Arial':'arial.ttf','Arial Bold':'arialbd.ttf',
         'Times New Roman':'times.ttf','Calibri':'calibri.ttf'}
def fontpath(name):
    if name in local_fonts.entries:return str(local_fonts.entries[name].path)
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
    '华文新魏':'STXINWEI.TTF','华文隶书':'STLITI.TTF','华文琥珀':'STHUPO.TTF','华文彩云':'STCAIYUN.TTF',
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
    for name,item in tuple(local_fonts.entries.items()):
        if any(n==keyname(alias) for alias in item.aliases) and local_fonts.supports(name,s['text']):
            return name
    bold=rich.weight(s)
    italic=bool(s['flags']&2) or 'italic' in n or 'oblique' in n
    light='light' in n or '细体' in n
    family=re.sub(r'(semibold|bold|italic|oblique|light|粗体|细体)','',n)
    base=ALIASES.get(family) or next((name for name in FONTS if keyname(name)==family),None)
    if not base:
        base='宋体' if ('song' in n or 'sung' in n or '宋' in n) else '楷体' if 'kai' in n else '微软雅黑'
    if not local_fonts.is_cjk(base) and any('\u3400'<=c<='\u9fff' for c in s['text']):
        base='微软雅黑'
    suffix=(' Bold' if bold else '')+(' Italic' if italic else '') if not local_fonts.is_cjk(base) else ' 粗体' if bold else ' 细体' if light else ''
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

def visual_match(image,text,include_local=True):
    """Compare normalized silhouettes of the same short string at a common scale."""
    import cv2
    from PIL import ImageDraw
    if len(text.strip())<2 or min(image.shape[:2])<10:return '微软雅黑'
    def norm(mask):
        points=cv2.findNonZero(mask)
        if points is None:return None
        x,y,w,h=cv2.boundingRect(points)
        if min(h,w)<4:return None
        return cv2.GaussianBlur(cv2.resize(mask[y:y+h,x:x+w],(width,32),interpolation=cv2.INTER_AREA),(5,5),1.0)
    text=text.strip()
    original=text
    if len(text)>22:
        text=text[:16]
        image=image[:,:max(1,round(image.shape[1]*len(text)/len(original)))]
    width=min(360,max(56,round(image.shape[1]*32/image.shape[0])))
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
    if include_local:
        options.extend(n for n in tuple(local_fonts.entries) if local_fonts.supports(n,text))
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
    region_lines: tuple=()
    sections: tuple=()
    scan_grid: tuple=()

def native(page):
    from scan_match import layers,stamped
    scan_layers=layers(page)
    result=[]
    type3=faces.type3_names(page)
    strokes=set()
    if any(k=='stroke-text' for k,_ in page.get_bboxlog()):
        for tr in page.get_texttrace():
            if tr['type']==1 and abs((tr.get('linewidth') or 0)-.032*tr['size'])<.01:
                strokes.update((round(pt[0],1),round(pt[1],1)) for _,_,pt,_ in tr['chars'])
    packed=any(name.startswith('PaperOutline') for name in type3)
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
            regular=[s for s in chunks if not rich.weight(s) and not rich.slanted(s) and not s['font'].startswith('Type3')]
            if regular and len(regular)<len(chunks):main=max(regular,key=lambda s:len(s['text']))
            txt='\n'.join(''.join(s['text'] for s in l['spans']) for l in group)
            if packed and any(s['font'].startswith('PaperOutline') for s in chunks) and txt.startswith('• '):
                # MuPDF synthesizes a space after a wide hanging marker.
                raw=page.get_text('rawdict',flags=0,clip=pdf.Rect(item['bbox'])+(-1,-1,1,1))
                cs=[c for g in raw['blocks'] for l in g.get('lines',()) for s in l['spans'] for c in s['chars']]
                if len(cs)>1 and cs[1].get('synthetic'):txt=txt[0]+txt[2:]
            if not txt.strip():continue
            hidden=not any(s.get('alpha',255) or s['font'] in type3 for s in chunks)
            if hidden and not stamped(chunks,scan_layers):continue
            areas=tuple(pdf.Rect(l['bbox']) for l in group)
            box=pdf.Rect(areas[0])
            for a in areas: box|=a
            box &= page.rect
            if box.is_empty: continue
            size=main['size']
            lead=1.25
            if len(areas)>1:
                lead=max(1.0,(areas[-1].y0-areas[0].y0)/max(1,size)/(len(areas)-1))
            ink_color=main['color']
            if (hidden or main['font'].startswith('Type3')) and ink_color==0 and box.width>=4 and box.height>=4:
                try:
                    crop=render(page,min(3.,max(1.5,24./max(4.,box.height))),box)[0]
                    if min(crop.shape[:2])>=4:
                        m_t3,d_t3=ink_mask(crop)
                        c_t3=sample_ink_color(crop,m_t3,d_t3)
                        ink_color=int(c_t3[0]*65536+c_t3[1]*256+c_t3[2])
                except Exception:
                    pass
            result.append(Block(box,txt,size,guess_font(main),ink_color,'text',
                                chunks[0]['origin'][1]-box.y0,1,areas,lead,('PaperScan:' if hidden else '')+main['font'],styles=rich.collect(chunks,main)))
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
    faces.recover_unmapped(page,joined)
    import decorations
    return decorations.collect(page,faces.join_symbol_runs(joined))

def render(page,scale,rect=None):
    r=page.rect if rect is None else rect
    scale=min(scale, math.sqrt(17000000/max(1,r.get_area())),10000/max(r.width,r.height,1))
    pix=page.get_pixmap(matrix=pdf.Matrix(scale,scale),clip=r,alpha=False,colorspace=pdf.csRGB,annots=False)
    return np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width,3).copy(),scale,pix.x,pix.y

def bitmap(path,transparent=False):
    with Image.open(path) as im:
        if im.width*im.height>60000000: raise ValueError('图片过大，请先缩小至 6000 万像素以内。')
        im=ImageOps.exif_transpose(im).convert('RGBA')
        if transparent and im.getchannel('A').getextrema()[0]<255:out=im
        else:
            out=Image.new('RGB',im.size,'white')
            out.paste(im,mask=im.getchannel('A'))
        f=io.BytesIO()
        out.save(f,format='PNG')
        return f.getvalue(),out.width,out.height

def _base_image_stream(page,name):
    matrix=f'{page.rect.width:.9f} 0 0 {page.rect.height:.9f} 0 0'
    return f'q\n{matrix} cm\n/{name} Do\nQ\n'.encode('ascii')


def load(path):
    if Path(path).suffix.lower()!='.pdf':
        data,w,h=bitmap(path,transparent=True)
        d=pdf.open()
        k=842/max(w,h)
        p=d.new_page(width=w*k,height=h*k)
        ref=p.insert_image(p.rect,stream=data,keep_proportion=False)
        # PyMuPDF rounds the placement scale in insert_image. A tiny overshoot
        # can snap to a whole extra pixel on export, resampling the entire scan.
        # This fresh page has just one image and no other drawing operations.
        img=next(im for im in p.get_images() if im[0]==ref)
        d.update_stream(p.get_contents()[0],_base_image_stream(p,img[7]))
        if img[1]:
            # The PDF soft mask already carries opacity. Retain straight RGB
            # so partially transparent edges do not suffer two rounding passes.
            with Image.open(io.BytesIO(data)) as original:
                d.update_stream(ref,original.convert('RGB').tobytes())
            d.xref_set_key(ref,'PaperEditStraightAlpha','true')
        d.xref_set_key(p.xref,'PaperEditImageSize',pdf.get_pdf_str(f'{w} {h}'))
    else:
        d=pdf.open(stream=Path(path).read_bytes(),filetype='pdf')
        if d.needs_pass or not d.permissions & pdf.PDF_PERM_MODIFY:
            raise ValueError('文件已加密或限制编辑。请用你有权编辑的副本。')
        if d.get_sigflags()>0 or any(w.field_type==pdf.PDF_WIDGET_TYPE_SIGNATURE for p in d if p.first_widget for w in p.widgets()):
            raise ValueError('文件包含签名或签名栏。为保护签名，暂不支持编辑。')
        if not d.page_count: raise ValueError('文档没有页面。')
        for p in d:
            if p.rotation: p.remove_rotation()
            faces.upgrade_legacy_stamps(p)
    return d.tobytes()

@functools.lru_cache(1)
def model():
    from rapidocr_onnxruntime import RapidOCR
    threads=min(6,max(2,(os.cpu_count() or 4)//2))
    return RapidOCR(intra_op_num_threads=threads,inter_op_num_threads=1)

_prewarm_started=False
def prewarm_ocr():
    """Warm up RapidOCR ONNX sessions on a background daemon thread so first click is instant."""
    global _prewarm_started
    if _prewarm_started:return
    _prewarm_started=True
    def _work():
        try:
            with _reader_lock:
                model()
        except Exception:
            pass
    threading.Thread(target=_work,name='ocr-prewarm',daemon=True).start()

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
    top_ang=math.degrees(math.atan2(float(top_v[1]),float(top_v[0])))
    bot_ang=math.degrees(math.atan2(float(bot_v[1]),float(bot_v[0])))
    def _wrap_deg(a):
        return a-180 if a>90 else (a+180 if a<=-90 else a)
    top_ang=_wrap_deg(top_ang); bot_ang=_wrap_deg(bot_ang)
    if abs(top_ang-bot_ang)>2.5:
        # Trapezoidal box caused by tall leading capital (e.g. 'Proton'): trust the flatter baseline edge.
        angle=bot_ang if abs(bot_ang)<=abs(top_ang) else top_ang
    else:
        avg_v=(top_v+bot_v)*.5
        angle=_wrap_deg(math.degrees(math.atan2(float(avg_v[1]),float(avg_v[0]))))
    rot_w=max(2.,float((np.hypot(*top_v)+np.hypot(*bot_v))*.5))
    rot_h=max(2.,float((np.hypot(*(p[3]-p[0]))+np.hypot(*(p[2]-p[1])))*.5))
    min_tilt=4.2 if (rot_w/max(1.,rot_h))<5.0 else 1.8
    if abs(angle)<min_tilt or abs(angle)>65.:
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

def _review_small(ocr,crop,text,score):
    """Recheck an uncertain Chinese line at a second sampling scale."""
    import cv2
    from difflib import SequenceMatcher
    h,w=crop.shape[:2]
    if (not 6<=len(text)<=60 or not 22<=h<=112 or w>2400 or score>=.985
            or any(not ('\u3400'<=c<='\u9fff' or c in '，。！？、：；（）《》') for c in text)):
        return text,score
    scale=max(.42,18/h)
    small=cv2.resize(crop,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    a,sa=_rec_best(ocr,[small],text,score,min_gain=.01)
    b,sb=_rec_best(ocr,[crop],text,score,min_gain=.01)
    if a==b and a!=text and min(sa,sb)>=.91:result,confidence=a,max(sa,sb)
    elif sa>score+.06 and sa>.95:result,confidence=a,sa
    else:return text,score
    if (abs(len(text)-len(result))>1 or SequenceMatcher(None,text,result).ratio()<.76
            or (text.endswith(('。','！','？')) and not result.endswith(text[-1]))):
        return text,score
    return result,confidence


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

def _scan_ending(image,a,b,c,d,text):
    """Recover a detached, hollow Chinese full stop missed by a row detector."""
    import cv2
    h=d-b
    if (h<15 or h>240 or c-a<1.7*h or not text
            or not ('\u3400'<=text[-1]<='\u9fff' or text[-1]=='。')):return c,text
    left=max(a,c-round(h*1.18))
    right=min(image.shape[1],c+round(.6*h))
    if right-left<.8*h:return c,text
    _,dist=ink_mask(image[b:d,left:right])
    peak=float(np.percentile(dist,99))
    if peak<45:return c,text
    mask=np.uint8(dist>max(24.,.25*peak))
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    for idx,(x,y,w,t,area) in enumerate(stats[1:],1):
        if not (.12*h<=w<=.31*h and .12*h<=t<=.31*h and .72<=w/t<=1.38
                and .61<=(y+.5*t)/h<=.94 and .23<area/(w*t)<.86):continue
        if x+left<c-.42*h or x+left>c+.28*h or x+w>=right-left:continue
        # Require a closed ring, blank space after it and the nearby stroke
        # of a full-height character. Solid dots, separators and noise stay obstacles.
        part=np.uint8(labels[y:y+t,x:x+w]==idx)
        _,_,inner,_=cv2.connectedComponentsWithStats(1-part,connectivity=4)
        if not any(i>0 and j>0 and i+u<w and j+v<t and count>=max(2,.055*w*t)
                   for i,j,u,v,count in inner[1:]):
            # JPEG fringes can almost fill the centre of a tiny hollow mark.
            # Require a closed, central hole at both thresholds.
            def hole(regions,fraction):
                return any(i>0 and j>0 and i+u<w and j+v<t and count>=max(3,fraction*w*t)
                           and .32*w<i+.5*u<.68*w and .32*t<j+.5*v<.68*t
                           for i,j,u,v,count in regions[1:])
            if not hole(inner,.028):continue
            core=np.uint8(dist[y:y+t,x:x+w]>.38*peak)
            if not hole(cv2.connectedComponentsWithStats(1-core,connectivity=4)[2],.06):continue
        if mask[:,x:x+w].sum()>area+1 or mask[:,x+w:x+w+max(2,round(.08*h))].any():continue
        earlier=np.where(mask[:,:x].any(axis=0))[0]
        if not len(earlier) or not 1<=x-earlier[-1]-1<=.32*h:continue
        if not mask[:h//2,max(0,x-h):x].any():continue
        return max(c,min(right,left+x+w+max(1,round(.05*h)))),text if text.endswith('。') else text+'。'
    return c,text


def _recover_gap_marks(ocr,image,found,pad):
    """Recover isolated thin separators (e.g. '/', '·', '-', '|') missed by DBNet inside a user-boxed row."""
    import cv2
    if not found:return found
    h_img,w_img=image.shape[:2]
    items=[]
    for poly,txt,sc in found:
        pts=np.array(poly,dtype=np.float32).reshape(4,2)-pad
        pts[:,0]=np.clip(pts[:,0],0,max(0,w_img-1))
        pts[:,1]=np.clip(pts[:,1],0,max(0,h_img-1))
        _,ang,_,_=polygon_geometry(pts)
        a,b=pts.min(0); c,d=pts.max(0)
        items.append((float(a),float(b),float(c),float(d),float(ang)))
    # Group nearly horizontal detections into visual rows
    rows=[]
    for it in sorted(items,key=lambda x:(x[1],x[0])):
        if abs(it[4])>=6.:continue
        placed=False
        for row in rows:
            ref=row[-1]
            h_ref=max(1.,ref[3]-ref[1]); h_it=max(1.,it[3]-it[1])
            ov=min(ref[3],it[3])-max(ref[1],it[1])
            if ov>=.45*min(h_ref,h_it) and .50<=h_it/h_ref<=2.0:
                row.append(it); placed=True; break
        if not placed:rows.append([it])
    added=[]
    for row in rows:
        row.sort(key=lambda x:x[0])
        if len(row)<2:continue
        for prev,nxt in zip(row,row[1:]):
            h_avg=((prev[3]-prev[1])+(nxt[3]-nxt[1]))*.5
            gx0=int(math.ceil(prev[2]))+2
            gx1=int(math.floor(nxt[0]))-2
            if gx1-gx0<max(6,int(h_avg*.40)) or gx1-gx0>int(h_avg*14):continue
            gy0=max(0,int(math.floor(min(prev[1],nxt[1])-h_avg*.15)))
            gy1=min(h_img,int(math.ceil(max(prev[3],nxt[3])+h_avg*.15)))
            if gy1-gy0<6:continue
            gap_img=image[gy0:gy1,gx0:gx1]
            mask,_=ink_mask(gap_img)
            n,_,stats,_=cv2.connectedComponentsWithStats(mask)
            if n<2 or n>5:continue
            gh,gw=gap_img.shape[:2]
            for i in range(1,n):
                sx,sy,sw,sh,area=stats[i]
                if area<max(6,int(h_avg*.18)):continue
                if sx<=1 or sx+sw>=gw-1:continue
                if sh<h_avg*.18 or sh>h_avg*1.25 or sw>h_avg*1.4:continue
                mpad=max(6,int(h_avg*.35))
                cx0,cy0=max(0,gx0+sx-mpad),max(0,gy0+sy-mpad)
                cx1,cy1=min(w_img,gx0+sx+sw+mpad),min(h_img,gy0+sy+sh+mpad)
                crop=image[cy0:cy1,cx0:cx1]
                if min(crop.shape[:2])<6:continue
                txt,sc=_rec_best(ocr,[crop,enhance_contrast(crop)],'',0.,min_gain=0.)
                if not txt:continue
                # Accept only genuine isolated punctuation/separator marks, never hallucinated CJK/letter noise.
                if len(txt)<=2 and sc>=0.45 and all(c in '/\\|·•-—–:;+×=~.,' for c in txt):
                    mx0,my0=float(gx0+sx+pad),float(gy0+sy+pad)
                    mx1,my1=float(gx0+sx+sw+pad),float(gy0+sy+sh+pad)
                    added.append(([[mx0,my0],[mx1,my0],[mx1,my1],[mx0,my1]],txt,sc))
    return list(found)+added if added else found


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
            if gap<=h_avg*1.15:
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

def recognize(image,z,x,y,limit,focused=False,cancelled=lambda:False):
    with _reader_lock:
        if cancelled():return []
        return _recognize_locked(image,z,x,y,limit,focused=focused,cancelled=cancelled)

def _recognize_locked(image,z,x,y,limit,focused=False,cancelled=lambda:False):
    import cv2
    ocr=model()
    pad=0
    work=image
    if focused and min(image.shape[:2])>=8:
        pad=max(16,min(36,round(min(image.shape[:2])*.32)))
        work=cv2.copyMakeBorder(image,pad,pad,pad,pad,cv2.BORDER_REPLICATE)
    if cancelled():return []
    found,_=ocr(work[:,:,::-1].copy())
    if cancelled():return []
    # Retry with contrast normalization & looser detection on difficult handwritten / low-contrast boxes.
    if focused and (not found or max(float(s) for _,_,s in found)<0.65):
        enh=enhance_contrast(work)
        try:
            alt,_=ocr(enh[:,:,::-1].copy(),box_thresh=0.28,thresh=0.18)
        except TypeError:
            alt,_=ocr(enh[:,:,::-1].copy())
        if alt and (not found or max(float(s) for _,_,s in alt)>max(float(s) for _,_,s in found)+0.04):
            found=alt
    if cancelled():return []
    # Final fallback for tight user-selected handwritten/stylized single-line boxes missed by DBNet.
    if focused and not found and min(image.shape[:2])>=8:
        txt,sc=_rec_best(ocr,[image,enhance_contrast(image)],'',0.,min_gain=0.)
        if txt:
            h0,w0=image.shape[:2]
            found=[([[pad,pad],[pad+w0-1,pad],[pad+w0-1,pad+h0-1],[pad,pad+h0-1]],txt,sc)]
    if focused and found:
        found=_recover_gap_marks(ocr,image,found,pad)
    if focused and found and len(found)>1:
        found=_merge_focused_row(found)
    out=[]
    h_img,w_img=image.shape[:2]
    for polygon,txt,score in (found or []):
        if cancelled():return []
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
            face=visual_match(crop,txt,focused)
            w_pt,h_pt=rot_w/z,rot_h/z
            size=min(h_pt*.9,w_pt/max(.3,specimen_font(face).getlength(txt)/48))
            size,base,offset=faces.fit_scan(crop,txt,face,z,size)
            out.append(Block(rect,txt,round(max(4,size),1),face,int(col[0]*65536+col[1]*256+col[2]),'ocr',
                             base,float(score),ink_offset=offset,angle=round(angle,2),quad=quad_pdf))
        else:
            a,b,c,d=stroke_bounds(image,a,b,c,d)
            c,txt=_scan_ending(image,a,b,c,d,txt)
            if any(ch in 'gjpqy' for ch in txt):
                d=min(h_img,d+max(2,round((d-b)*.10)))
            crop=image[b:d,a:c]
            if float(score)<0.82 and min(crop.shape[:2])>=8:
                txt,score=_rec_best(ocr,[enhance_contrast(crop)],txt,score,min_gain=0.04)
            if focused and not cancelled():
                txt,score=_review_small(ocr,crop,txt,float(score))
            mask,diff=ink_mask(crop)
            col=sample_ink_color(crop,mask,diff)
            rect=pdf.Rect((a+x)/z,(b+y)/z,(c+x)/z,(d+y)/z)&limit
            if rect.is_empty: continue
            face=visual_match(crop,txt,focused)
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

def layout(block,text,family,size,flow,resource=None):
    r=block.box
    face=faces.measure_face(font(family),resource)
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

def erase_text_clean(page,block):
    """Erase native text; if visible ink still remains (e.g. vector/XObject/Type3-overlay),
    fall back to clean local background fill so old glyphs never ghost behind new text."""
    areas=tuple(a for a in (block.areas or (block.box,)) if a.width>=2 and a.height>=2)
    before_snaps=[]
    for a in areas:
        try:
            clip=pdf.Rect(a)&page.rect
            if not clip.is_empty:
                before_snaps.append((clip,render(page,min(2.5,max(1.2,28./max(4.,clip.height))),clip)[0]))
        except Exception:
            pass
    erase_text(page,block)
    for clip,b_arr in before_snaps:
        try:
            a_arr=render(page,min(2.5,max(1.2,28./max(4.,clip.height))),clip)[0]
            if a_arr.shape==b_arr.shape:
                diff=float(np.mean(np.abs(a_arr.astype(np.float32)-b_arr.astype(np.float32))))
                if diff<0.8 and float(np.ptp(b_arr))>20.:
                    repair(page,clip,'快速修补')
        except Exception:
            pass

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

def edit(doc,index,block,text,family,size,color,flow='适应原框',background='快速修补',patch=None,report=None,styles=(),alignment=None,latin=None,angle=None,blend=False,custom_box=False,target_box=None,allow_continuation=True,scan_line=False,scan_match=None,scan_layout=None):
    from dataclasses import replace as dc_replace
    import decorations
    if scan_layout is not None:
        scan_layout.write(doc[index],scan_match,report)
        return size,0
    if flow=='借用行高':
        from space_options import borrow_row
        return borrow_row(doc,index,block,text,family,size,color,styles,alignment,report)
    if block.sections and flow in ('智能排版','借用留白','适应原框','自动续页') and not (custom_box or alignment or latin):
        from paragraph_flow import edit_sections
        result=edit_sections(doc,index,block,text,family,size,color,styles,report,flow)
        if result is not None:return result
    if block.region_lines and not latin:
        from region_edit import keeps_lines,fixed_lines
        if keeps_lines(block,text,flow,custom_box,alignment,angle):
            return fixed_lines(doc,index,block,text,family,size,color,flow,background,report,styles,blend,patch,scan_match)
    text,marks=rich.normalize(text,styles)
    page=doc[index];origin=block
    underline=any(f&rich.UNDERLINE for _,_,f,_ in block.styles)
    rule_geometry=decorations.geometry(page,block) if underline and block.kind=="text" else []
    urls=decorations.links(page,block) if block.kind=='text' else []
    outline=None
    if (block.kind=='text' and block.source.startswith(('Type3 (','PaperOutline')) and family==block.family
            and not block.region_lines and not block.cell and text.strip() and not latin):
        from outline_font import lookup
        try:outline=lookup(page,block)
        except (ValueError,RuntimeError,IndexError,OverflowError,KeyError):pass
    if (not outline and not underline and not urls and block.kind=='text' and block.cell is None and not custom_box and not alignment
            and not latin and family==block.family and abs(size-block.size)<.051 and color==block.color
            and flow in ('智能排版','适应原框','固定字号') and text.strip()):
        from native_spans import local_edit
        if local_edit(page,block,text,marks,report):return block.size,0
        # Earlier versions drew native text over a rectangular repair image.
        # Check the actual pixels in the new advance, not the bounds of that image.
        if (flow=='智能排版' and not block.members and not block.styles and not marks
                and text.startswith(block.text) and text!=block.text and '\n' not in text
                and any(pdf.Rect(im['bbox']).intersects(block.box) for im in page.get_image_info())):
            import line_tail
            try:
                rect,stops=line_tail.append(page,block,text,block.text,(),background)
            except OverflowError:pass
            else:
                if report is not None:
                    report.update(reason='保留原行并向右延伸',box=rect,rows=1,size=block.size,align='left',
                                  preserved_members=((0,text,rect),),tail_rows={0:stops})
                return block.size,0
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
        try:resource=outline or faces.original_codes(page,origin)
        except (ValueError,RuntimeError,ZeroDivisionError):pass
    requested_ink=color
    original_face=family==origin.family
    if outline and family==origin.family:
        from outline_font import fallback
        family=fallback(outline,family)
    elif resource and family==origin.family and 'inter-' in origin.source.lower() and not family.isascii():
        family='Arial Bold' if 'bold' in origin.source.lower() else 'Arial'
    planned=None
    if outline and color==origin.color and hasattr(outline,'ink'):
        color=sum(round(v*255) << shift for v,shift in zip(outline.ink,(16,8,0)))
    if target_box is not None:
        if tilted or origin.cell is not None:raise ValueError('旋转文字或表格内的文字暂不支持自由移动。')
        block=dc_replace(origin,box=pdf.Rect(target_box))
        blend=False
    if latin:
        size,top,aspect=latin
        rows,extra=[text],[]
        mface=faces.measure_face(font(family),resource)
        if any(not mface.has_glyph(ord(c),fallback=0) for c in text):
            raise ValueError('字体缺字，请手动选择字体。')
    elif tilted:
        rows,extra,size,top=layout(work_block,text,family,size,'适应原框' if flow=='智能排版' else flow,resource=resource)
        why='倾斜原位'
    elif origin.cell is not None:
        block,rows,extra,size,top,align,why=cells.layout_cell(origin,text,family,size,flow)
    elif scan_line and flow=='智能排版' and abs(size-origin.size)<.051:
        import flow_edit
        from scan_flow import redraw
        frame,rows,top,planned=redraw(page,origin,text,font(family),size)
        block=dc_replace(origin,box=frame)
        why='原字号自动换行' if len(rows)>1 else '横向留白'
        extra=[]
        if report is not None:report.update(preserved_members=planned,scan_wrap=True)
    elif flow=='借用留白':
        if origin.kind!='text' or custom_box or urls or origin.region_lines:
            raise ValueError('请对普通正文段落使用借用留白。')
        import flow_edit
        from space_options import borrow
        frame,rows,top,planned=borrow(page,origin,text,faces.measure_face(font(family),resource),size,alignment)
        block=dc_replace(origin,box=frame)
        extra=[]
        why='借用留白 · 原字号'
        if report is not None:report['preserved_members']=planned
    elif flow=='智能排版' and (target_box is not None or outline or (origin.kind=='add' and '\n' in text) or
            (origin.kind=='text' and not origin.region_lines and not custom_box and
             (origin.members or urls or underline or (not allow_continuation and not alignment and
              ('\n' in text or len(text)>len(origin.text)))))):
        import flow_edit
        if origin.kind=='add' and target_box is None:target_box=origin.box
        frame,rows,top,planned=flow_edit.layout(page,origin,text,faces.measure_face(font(family),resource),
                                               size,target_box,alignment,report)
        block=dc_replace(origin,box=frame)
        extra=[]
        why='自定义框' if target_box is not None else '段内换行'
        if report is not None:report['preserved_members']=planned
    elif flow=='智能排版':
        small=None if styles or alignment or custom_box or resource and family!=origin.family else localized(page,block,text,family,size,color)
        if small:
            block,text=small
            size=block.size
            rows,extra,top=[text],[],block.baseline
            why='仅改动差异文字'
        else:
            block,rows,extra,size,top,align,why=choose(page,block,text,family,size,resource=resource,custom_box=custom_box)
    else:
        rows,extra,size,top=layout(block,text,family,size,flow,resource=resource)
    if urls and extra:raise OverflowError('为保留链接范围，链接文字请使用适应原框。')
    if urls and planned is None and len(rows)==1:
        import flow_edit
        planned=flow_edit.map_rows(text,rows,pdf.Rect(block.box),top,size,block.leading,align,
                                   faces.measure_face(font(family),resource))
    if extra and not allow_continuation:
        raise OverflowError('当前页空间不足，请拉宽或移动文本框，或选择「适应原框」「自动续页」。')
    if planned is None and not latin and origin.kind=='ocr' and not origin.cell and origin.baseline and len(rows)==1:
        box_h=rot_h if tilted else block.box.height
        top=min(box_h-size*.08,max(.72*size,origin.baseline))
    r=pdf.Rect(block.box)
    if alignment:
        align=alignment
        if origin.cell is not None:
            pad=min(3.,origin.cell.width*.04)
            r=origin.cell+(pad,0,-pad,0)
        elif planned is None and origin.kind=='text' and len(origin.areas)==1 and flow=='智能排版' and len(rows)==1:
            from document_ops import line_frame
            r=line_frame(page,origin,r)
    if (planned is None and not extra and not tilted and len(rows)>1 and origin.cell is None
            and origin.kind in ('text','add') and not origin.region_lines):
        # Single lines may become paragraphs on typing, without touching a handle.
        import flow_edit
        planned=flow_edit.map_rows(text,rows,r,top,size,block.leading,align,
                                   faces.measure_face(font(family),resource))
        if report is not None:report['preserved_members']=planned
    # Keep original PDF operators and pixels for untouched rows, including Type 3 artwork.
    kept=set()
    erase_origin=origin
    if (planned and origin.members and origin.kind=='text' and not origin.region_lines
            and target_box is None and original_face and abs(size-origin.size)<.051
            and not alignment and not urls and not underline
            and requested_ink==origin.color):
        import paragraph_flow
        kept,planned,erase_origin=paragraph_flow.keep_rows(origin,planned,marks,top)
        if report is not None:report['preserved_members']=planned
    if report is not None:report.update(reason=why,align=align,box=r,rows=len(rows),size=size)
    orig_crop=None
    want_cutout=(origin.cell is None and not scan_line and target_box is None and block.kind=='ocr' and not tilted and rows and len(rows)==1 and not marks and not latin
                 and origin.text.strip() and text.strip()!=origin.text.strip()
                 and abs(size-origin.size)<=max(1.5,origin.size*0.18)
                 and color==origin.color)
    if block.kind=='ocr' and (blend or want_cutout) and rows:
        orig_crop=render(page,min(4.5,1800/max(1.,origin.box.width,origin.box.height)),origin.box)[0]
    blended_visual=False
    cutout_used=False
    if block.kind=='text' and erase_origin is not None:
        if underline and not getattr(outline,'path_fill',False):
            if any(a.type[0]==pdf.PDF_ANNOT_REDACT for a in page.annots()):
                raise ValueError('页面存在未处理的涂黑批注。')
            decorations.clear_rules(page,origin)
        if getattr(outline,'path_fill',False):
            from outline_font import clear_paths
            clear_paths(page,erase_origin)
        else:erase_text_clean(page,block if why=='仅改动差异文字' else erase_origin)
    elif block.kind=='ocr':
        if any((origin.box & pdf.Rect(w[:4])).get_area()>0 for w in page.get_text('words')):
            erase_text(page,origin)
        if background in ('智能修复','AI 笔画','AI 整框','AI 精细'):
            if patch is None:
                import restore
                patch=restore.repair_data(restore.prepare(page,origin,background),background)
            stream=patch[0]
            if want_cutout and orig_crop is not None and not blend:
                try:
                    import glyph_cutout
                    cut_png=glyph_cutout.compose_cutout(orig_crop,stream,origin.text,text,family,color)
                    if cut_png is not None:
                        stream=cut_png
                        blended_visual=True
                        cutout_used=True
                except Exception:
                    pass
            if not cutout_used and blend and rows and not marks:
                fits_patch=(not tilted) or all((origin.box+(-1,-1,1,1)).contains(pdf.Point(px,py)) for px,py in eff_quad)
                if fits_patch:
                    import scan_blend
                    stream=scan_blend.composite_text(stream,orig_crop,origin.box,rows,family,size,color,block.leading,top,align,
                                                     origin.ink_offset if (origin.cell is None and not alignment) else 0.,
                                                     eff_angle if tilted else 0.,eff_quad if tilted else (),styles,latin)
                    blended_visual=True
            page.insert_image(origin.box,stream=stream,keep_proportion=False)
            if report is not None:
                tag=' · 原字迹保留' if cutout_used else (' · 质感融合' if blended_visual else '')
                report.update(repair=patch[1]+tag)
        else:repair(page,origin.box,background)
    palette=rich.Painter(text,marks,family)
    def paint(p,lines,x,y,align='left',width=None,ang=0.,invisible=False):
        rad=math.radians(ang) if abs(ang)>=1.8 else 0.
        ux,uy=(math.cos(rad),math.sin(rad)) if abs(ang)>=1.8 else (1.,0.)
        vx,vy=(-uy,ux) if abs(ang)>=1.8 else (0.,1.)
        for i,line in enumerate(lines):
            if not line.strip() or (p is page and i in kept):
                list(palette.parts(line));continue
            shift=0
            mface=faces.measure_face(font(family),resource if p is page else None)
            span_w=width or (rot_w if abs(ang)>=1.8 else r.width)
            if align!='left':
                space=max(0,span_w-mface.text_length(line,fontsize=size))
                shift=space/2 if align=='center' else space
            length=mface.text_length(line,fontsize=size)
            if origin.kind=='ocr' and origin.cell is None and not alignment:
                shift=max(0,min(origin.ink_offset,span_w-length))
            dy_line=i*size*block.leading
            lx=x+shift*ux+dy_line*vx
            ly=y+shift*uy+dy_line*vy
            if planned is not None and p is page:
                rect=planned[i][2]
                lx,ly=rect.x0,rect.y0+top
            rule=rule_geometry[min(i,len(rule_geometry)-1)] if rule_geometry else None
            fitted=(scan_match and origin.kind=='ocr' and family==origin.family and color==origin.color
                    and not invisible and not marks and not ang and p is page
                    and scan_match.draw(p,origin,line,lx,ly,size,report))
            palette.draw(p,line,lx,ly,size,color,resource if p is page else None,angle=ang,invisible=invisible or bool(fitted),rule=rule)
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
            page.insert_text(pt,text,fontsize=size,fontfile=fontpath(family),fontname=local_alias(page,list(FONTS).index(family)),
                             color=rgb(color),render_mode=3 if blended_visual else 0,
                             morph=(pt,pdf.Matrix(aspect,1)*pdf.Matrix(-eff_angle)))
        else:
            paint(page,rows,tl[0]+top*vx,tl[1]+top*vy,align,rot_w,ang=eff_angle,invisible=blended_visual)
    elif latin:
        pt=pdf.Point(r.x0+max(0,min(origin.ink_offset,r.width-font(family).text_length(text,fontsize=size))),r.y0+top)
        page.insert_text(pt,text,fontsize=size,fontfile=fontpath(family),fontname=local_alias(page,list(FONTS).index(family)),
                         color=rgb(color),render_mode=3 if blended_visual else 0,morph=(pt,pdf.Matrix(aspect,1)))
    else:paint(page,rows,r.x0,r.y0+top,align,invisible=blended_visual)
    if planned is not None and origin.kind in ('text','add','ocr'):
        flow_edit.remember(page,origin.box,planned,text,top)
        if urls:decorations.relink(page,urls,planned,marks,faces.measure_face(font(family),resource),size,top)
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
        cont_face=faces.measure_face(font(family),None)
        rest=wrap(text[offset:],cont_face,size,usable)
        capacity=int((height-margin*2)/(size*block.leading))
        if not capacity or max(cont_face.text_length(t,fontsize=size) for t in rest)>usable+1:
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

def image_size(page):
    kind,data=page.parent.xref_get_key(page.xref,'PaperEditImageSize')
    if kind!='string' or not re.fullmatch(r'[0-9]{1,8} [0-9]{1,8}',data):return
    w,h=map(int,data.split())
    if not (0<w*h<=60000000):return
    if (w>h)!=(page.rect.width>page.rect.height):w,h=h,w
    return w,h


def _alpha_base(page,w,h,images):
    """Separate the untransformed imported background on the export copy only."""
    doc=page.parent
    streams=page.get_contents()
    if not streams or page.rotation:return
    for ref,mask,iw,ih,bits,space,_,name,*_ in images:
        if not mask or (iw,ih,bits,space)!=(w,h,8,'DeviceRGB'):continue
        if doc.xref_get_key(ref,'PaperEditStraightAlpha')!=('bool','true'):continue
        if doc.xref_stream(streams[0])!=_base_image_stream(page,name):continue
        base=Image.frombytes('RGB',(w,h),doc.xref_stream(ref))
        base.putalpha(Image.frombytes('L',(w,h),doc.xref_stream(mask)))
        doc.update_stream(streams[0],b'q Q')
        return base


def export_image(raw,src,dest):
    dest=Path(dest).resolve()
    if src and (Path(src).resolve()==dest or (dest.exists() and os.path.samefile(src,dest))):
        raise ValueError('请给图片副本换个名字，原图将保持不变。')
    fmt={'.png':'PNG','.jpg':'JPEG','.jpeg':'JPEG','.webp':'WEBP'}.get(dest.suffix.lower())
    if not fmt:raise ValueError('请使用 PNG、JPG 或 WebP 格式。')
    with pdf.open(stream=raw,filetype='pdf') as doc:
        if len(doc)!=1 or not image_size(doc[0]):raise ValueError('请使用另存 PDF，保留文档的全部页面。')
        p=doc[0]
        w,h=image_size(p)
        images=p.get_images()
        alpha=fmt!='JPEG' and any(i[1] for i in images)
        base=_alpha_base(p,w,h,images) if alpha else None
        px=p.get_pixmap(matrix=pdf.Matrix(w/p.rect.width,h/p.rect.height),alpha=alpha)
        im=Image.frombytes('RGBa' if alpha else 'RGB',(px.width,px.height),px.samples)
        if im.size!=(w,h):im=im.crop((0,0,w,h))
        if alpha:
            im=im.convert('RGBA')
            if base is not None:im=Image.alpha_composite(base,im)
            # A transparent glyph overlay does not make opaque paper transparent.
            if im.getchannel('A').getextrema()==(255,255):im=im.convert('RGB')
    fd,temp=tempfile.mkstemp(suffix=dest.suffix,dir=dest.parent)
    os.close(fd)
    try:
        options={'JPEG':dict(quality=97,subsampling=0),'WEBP':dict(lossless=True)}
        im.save(temp,format=fmt,**options.get(fmt,{}))
        with Image.open(temp) as check:check.verify()
        os.replace(temp,dest)
    finally:
        Path(temp).unlink(missing_ok=True)


def _canonical_text(doc,resources):
    """Prefer standard Chinese code points in newly generated ToUnicode maps.

    Source Han maps some compatibility characters and their common equivalents
    to the same glyph. MuPDF emits the last code point, which breaks exact search.
    """
    import unicodedata
    seen=set()
    for page in doc:
        for xref,_,_,_,tag,*_ in page.get_fonts():
            if tag not in resources or xref in seen:continue
            seen.add(xref)
            kind,ref=doc.xref_get_key(xref,'ToUnicode')
            if kind!='xref':continue
            stream=int(ref.split()[0])
            original=doc.xref_stream(stream)
            if not original:continue
            face=font(resources[tag])
            def canonical(m):
                cp=int(m[2],16)
                alt={0xa0:' ',0x30fb:'·'}.get(cp)
                if 0xf900<=cp<=0xfaff:alt=unicodedata.normalize('NFC',chr(cp))
                if not alt or ord(alt)==cp or ord(alt)>65535:return m[0]
                gid=face.has_glyph(ord(alt),fallback=0)
                if not gid or gid!=face.has_glyph(cp,fallback=0):return m[0]
                return m[1]+b'%04x>' % ord(alt)
            # Only replace single mappings. Never change a range or content stream.
            mapped=re.sub(rb'(?im)^(<[0-9a-f]{4}>[ \t]+<)(00a0|30fb|f[9a][0-9a-f]{2})>$',canonical,original)
            if mapped!=original:doc.update_stream(stream,mapped)


def export(raw,src,dest):
    dest=Path(dest).resolve()
    if src and (Path(src).resolve()==dest or (dest.exists() and os.path.samefile(src,dest))):
        raise ValueError('请给副本换个名字，原文件将保持不变。')
    fd,temp=tempfile.mkstemp(suffix='.pdf',dir=dest.parent)
    os.close(fd)
    try:
        with pdf.open(stream=raw,filetype='pdf') as d:
            # MuPDF's native subsetter fails on the large CID-keyed CFFs.
            # Use its fontTools path only for documents using our bundled OTFs.
            cff={ALIAS+'L'+f.digest[:14]:name for name,f in local_fonts.entries.items()
                 if f.builtin and f.path.suffix=='.otf'}
            use_tools=bool(cff) and any(f[4] in cff for page in d for f in page.get_fonts())
            d.subset_fonts(fallback=use_tools)
            if use_tools:_canonical_text(d,cff)
            d.save(temp,garbage=3,deflate=True)
        with pdf.open(temp) as check:
            check[0].get_pixmap(matrix=pdf.Matrix(.15,.15))
        os.replace(temp,dest)
    finally:
        Path(temp).unlink(missing_ok=True)

def paragraphs(blocks,page=None):
    from paragraphs import group
    return group(blocks,page)
