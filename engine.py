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
    '华文细黑':'STXIHEI.TTF','隶书':'SIMLI.TTF','幼圆':'SIMYOU.TTF',
    'Times New Roman Bold':'timesbd.ttf','Times New Roman Italic':'timesi.ttf','Times New Roman Bold Italic':'timesbi.ttf',
    'Arial Italic':'ariali.ttf','Arial Bold Italic':'arialbi.ttf','Arial Narrow':'arialn.ttf',
    'Calibri Bold':'calibrib.ttf','Calibri Italic':'calibrii.ttf','Calibri Bold Italic':'calibriz.ttf',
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
    gray=cv2.cvtColor(image,cv2.COLOR_RGB2GRAY)
    if np.median(gray)<120:gray=255-gray
    _,mask=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)
    cnt,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    noise=stats[:,cv2.CC_STAT_AREA]<max(2,gray.shape[0]*.03)
    mask[noise[labels]]=0
    target=norm(mask)
    options=['Arial','Arial Bold','Times New Roman','Calibri','Consolas'] if text.isascii() else ['微软雅黑','微软雅黑 粗体','宋体','楷体','黑体','仿宋','等线']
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
    import cv2
    gray=cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY)
    edge=np.hstack([gray[0],gray[-1],gray[:,0],gray[:,-1]])
    light=np.median(edge)>120
    k=max(3,min(51,int(min(gray.shape)*.45)|1))
    bg=cv2.morphologyEx(gray,cv2.MORPH_CLOSE if light else cv2.MORPH_OPEN,
                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k)))
    diff=cv2.absdiff(gray,bg)
    limit=max(10,min(65,int(np.percentile(diff,96)*.26)))
    mask=(diff>limit).astype('uint8')*255
    return mask,diff

def stroke_bounds(image,a,b,c,d):
    # OCR can cut through a thin initial or final stroke. Extend only connected
    # strokes, with a small paper margin and a hard cap on growth.
    import cv2
    h,w=image.shape[:2]
    pad=max(2,min(round((d-b)*.20),28))
    l,t=max(0,a-pad),max(0,b-pad)
    r,u=min(w,c+pad),min(h,d+pad)
    mask,_=ink_mask(image[t:u,l:r])
    if np.mean(mask>0)>.35:return a,b,c,d
    n,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    ids=np.unique(labels[b-t:d-t,a-l:c-l])
    margin=min(4,max(1,round((d-b)*.035)))
    left,top,right,bottom=a,b,c,d
    for i in ids:
        if not i:continue
        x,y,sw,sh,area=stats[i]
        if area<3 or sw>=r-l or sh>=u-t:continue
        left=min(left,x+l-margin);right=max(right,x+l+sw+margin)
        top=min(top,y+t-margin);bottom=max(bottom,y+t+sh+margin)
    return max(l,left),max(t,top),min(r,right),min(u,bottom)

import threading
_reader_lock=threading.Lock()

def recognize(image,z,x,y,limit):
    with _reader_lock:
        return _recognize_locked(image,z,x,y,limit)

def _recognize_locked(image,z,x,y,limit):
    found,_=model()(image[:,:,::-1].copy())
    out=[]
    for polygon,txt,score in (found or []):
        pts=np.array(polygon)
        a,b=np.maximum(0,np.floor(pts.min(0)).astype(int))
        c,d=np.minimum([image.shape[1],image.shape[0]],np.ceil(pts.max(0)).astype(int))
        if d<=b+1 or c<=a+1: continue
        a,b,c,d=stroke_bounds(image,a,b,c,d)
        crop=image[b:d,a:c]
        mask,diff=ink_mask(crop)
        ink=crop[(mask>0)&(diff>=np.percentile(diff,94))]
        col=np.median(ink,axis=0).astype(int) if len(ink) else [25,32,36]
        rect=pdf.Rect((a+x)/z,(b+y)/z,(c+x)/z,(d+y)/z)&limit
        if rect.is_empty: continue
        face=visual_match(crop,txt)
        size=min(rect.height*.9,rect.width/max(.3,specimen_font(face).getlength(txt)/48))
        size,base,offset=faces.fit_scan(crop,txt,face,z,size)
        out.append(Block(rect,txt,round(max(4,size),1),face,int(col[0]*65536+col[1]*256+col[2]),'ocr',base,float(score),ink_offset=offset))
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

def edit(doc,index,block,text,family,size,color,flow='适应原框',background='快速修补',patch=None,report=None,styles=(),alignment=None,latin=None):
    text,marks=rich.normalize(text,styles)
    page=doc[index];origin=block
    align='left';why='原框'
    resource=None
    if origin.kind=='text' and origin.family==family and text.strip():
        try:resource=faces.original_codes(page,origin)
        except (ValueError,RuntimeError,ZeroDivisionError):pass
    if latin:
        size,top,aspect=latin
        rows,extra=[text],[]
        if any(not font(family).has_glyph(ord(c),fallback=0) for c in text):
            raise ValueError('字体缺字，请手动选择字体。')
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
        top=min(block.box.height-size*.08,max(.72*size,origin.baseline))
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
    if block.kind=='text':erase_text(page,block if why=='仅改动差异文字' else origin)
    elif block.kind=='ocr':
        if any((origin.box & pdf.Rect(w[:4])).get_area()>0 for w in page.get_text('words')):
            erase_text(page,origin)
        if background in ('智能修复','AI 笔画','AI 整框','AI 精细'):
            if patch is None:
                import restore
                patch=restore.repair_data(restore.prepare(page,origin,background),background)
            page.insert_image(origin.box,stream=patch[0],keep_proportion=False)
            if report is not None:report.update(repair=patch[1])
        else:repair(page,origin.box,background)
    palette=rich.Painter(text,marks,family)
    def paint(p,lines,x,y,align='left',width=None):
        for i,line in enumerate(lines):
            if not line.strip():
                list(palette.parts(line));continue
            shift=0
            if align!='left':
                space=max(0,(width or r.width)-font(family).text_length(line,fontsize=size))
                shift=space/2 if align=='center' else space
            length=font(family).text_length(line,fontsize=size)
            if origin.kind=='ocr' and origin.cell is None and not alignment:
                shift=max(0,min(origin.ink_offset,r.width-length))
            palette.draw(p,line,x+shift,y+i*size*block.leading,size,color,resource if p is page else None)
            used_fonts=palette.fonts
            if report is not None:report['font']=next(iter(used_fonts)) if len(used_fonts)==1 else '原字形 + 缺字补齐'
    if latin:
        pt=pdf.Point(r.x0+max(0,min(origin.ink_offset,r.width-font(family).text_length(text,fontsize=size))),r.y0+top)
        page.insert_text(pt,text,fontsize=size,fontfile=fontpath(family),fontname=ALIAS+str(list(FONTS).index(family)),
                         color=rgb(color),morph=(pt,pdf.Matrix(aspect,1)))
    else:paint(page,rows,r.x0,r.y0+top,align)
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
