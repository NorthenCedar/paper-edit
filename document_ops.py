"""Document-level edits. Always work on a private PDF, returning one undo step."""
import re,io
from dataclasses import dataclass
from PIL import Image,ImageOps
from engine import pdf,native,load,edit,font,paragraphs
import geometry_edit

def page_edit(raw,i,action,target=None):
    with pdf.open(stream=raw,filetype='pdf') as d:
        n=len(d);dest=i
        if not 0<=i<n:raise ValueError('页码已变化，请重新选择。')
        if action in ('before','after'):
            r=d[i].rect;dest=i+int(action=='after')
            d.new_page(pno=dest if dest<n else -1,width=r.width,height=r.height)
        elif action=='copy':
            if d[i].first_widget:raise ValueError('表单页不能安全复制。')
            dest=i+1;d.fullcopy_page(i,dest if dest<n else -1)
        elif action=='delete':
            if n==1:raise ValueError('至少保留一页。')
            d.delete_page(i);dest=min(i,n-2)
        elif action=='move':
            if target==i:return raw,i
            if not 0<=target<n:raise ValueError('目标页码无效。')
            dest=target
            before=target+int(target>i)
            d.move_page(i,before if before<n else -1)
        elif action=='import':
            with pdf.open(stream=load(target),filetype='pdf') as src:
                dest=i+1
                d.insert_pdf(src,start_at=dest)
        else:raise ValueError('未知页面操作。')
        d[dest].get_pixmap(matrix=pdf.Matrix(.12,.12))
        return d.tobytes(),dest

def rotate_pages(raw,indices,delta=90):
    idxs=sorted({i for i in indices if i>=0})
    if not idxs:return raw,0
    with pdf.open(stream=raw,filetype='pdf') as d:
        n=len(d)
        for i in idxs:
            if 0<=i<n:
                p=d[i]
                p.set_rotation((p.rotation+delta)%360)
                p.remove_rotation()
        return d.tobytes(),min(idxs[0],n-1)

def delete_pages(raw,indices):
    idxs=sorted({i for i in indices if i>=0})
    with pdf.open(stream=raw,filetype='pdf') as d:
        n=len(d)
        valid=[i for i in idxs if 0<=i<n]
        if not valid:return raw,0
        if len(valid)>=n:raise ValueError('至少保留一页。')
        for i in reversed(valid):
            d.delete_page(i)
        dest=min(valid[0],len(d)-1)
        return d.tobytes(),dest

def extract_pages(raw,indices,dest):
    idxs=sorted({i for i in indices if i>=0})
    with pdf.open(stream=raw,filetype='pdf') as src:
        valid=[i for i in idxs if 0<=i<len(src)]
        if not valid:raise ValueError('没有可提取的页面。')
        with pdf.open() as out:
            for i in valid:
                out.insert_pdf(src,from_page=i,to_page=i)
            out.save(str(dest),garbage=3,deflate=True)

def export_page_image(raw,index,dest,scale=3.0):
    with pdf.open(stream=raw,filetype='pdf') as d:
        if not 0<=index<len(d):raise ValueError('页码无效。')
        p=d[index]
        z=min(scale,4200/max(1.,p.rect.width,p.rect.height))
        px=p.get_pixmap(matrix=pdf.Matrix(z,z),alpha=False,colorspace=pdf.csRGB)
        im=Image.frombytes('RGB',(px.width,px.height),px.samples)
        ext=str(dest).lower()
        if ext.endswith(('.jpg','.jpeg')):
            im.save(str(dest),format='JPEG',quality=94,subsampling=0)
        else:
            im.save(str(dest),format='PNG')

def picture(path):
    with Image.open(path) as image:
        if image.width*image.height>60000000:raise ValueError('图片过大，请缩小后再试。')
        im=ImageOps.exif_transpose(image)
        out=io.BytesIO()
        im.convert('RGBA' if 'A' in im.getbands() or 'transparency' in im.info else 'RGB').save(out,format='PNG')
        return out.getvalue(),im.width,im.height

def fit_picture(page,pic,x,y,box=None):
    _,w,h=pic
    if box is None:
        scale=min(.48*page.width/w,.35*page.height/h,1)
        width,height=w*scale,h*scale
        l=min(max(x-width/2,0),page.width-width)
        t=min(max(y-height/2,0),page.height-height)
    else:
        scale=min(box.width/w,box.height/h)
        width,height=w*scale,h*scale
        l=box.x0+(box.width-width)/2;t=box.y0+(box.height-height)/2
    if min(width,height)<3:raise ValueError('插入区域太小，请重新拖框。')
    return pdf.Rect(l,t,l+width,t+height)

def insert_picture(raw,i,pic,rect):
    with pdf.open(stream=raw,filetype='pdf') as d:
        page=d[i]
        if not (page.rect+(-.01,-.01,.01,.01)).contains(rect):raise ValueError('图片超出页面。')
        if geometry_edit.protected(page,[rect]):raise ValueError('选区含有批注、链接或表单，请换一个位置。')
        page.insert_image(rect,stream=pic[0],keep_proportion=False)
        return d.tobytes()

@dataclass
class Hit:
    page:int
    block:object
    start:int
    end:int
    boxes:list

def locate(page,query,case=False,visual=None):
    if not query:return []
    pattern=re.compile(re.escape(query),0 if case else re.I)
    if visual is None:
        lines=native(page)
        units_in=paragraphs(lines,page) if len(lines)<1800 else lines
    else:
        import visual_search
        lines=visual
        units_in=visual_search.groups(page,lines)
    # Restrict replacements to the smallest text region that contains a match.
    hits=[]
    for group in units_in:
        matches=list(pattern.finditer(group.text))
        if not matches:continue
        if group.members and all(any(l<=m.start() and m.end()<=l+len(t) for l,t,_ in group.members) for m in matches):
            units=[a for a in lines if a.box in group.areas]
        else:units=[group]
        for b in units:
            rows=b.members or ((0,b.text,b.box),)
            for m in pattern.finditer(b.text):
                boxes=[]
                for offset,t,r in rows:
                    l=max(0,m.start()-offset);right=min(len(t),m.end()-offset)
                    if right<=l:continue
                    face=font(b.family)
                    total_w=max(.01,face.text_length(t,fontsize=1))
                    if abs(getattr(b,'angle',0.))>=1.8 and len(getattr(b,'quad',()))==4 and not b.members:
                        t0=face.text_length(t[:l],fontsize=1)/total_w
                        t1=face.text_length(t[:right],fontsize=1)/total_w
                        tl,tr,br,bl=b.quad
                        lerp=lambda p,q,s:(p[0]+(q[0]-p[0])*s,p[1]+(q[1]-p[1])*s)
                        pts=(lerp(tl,tr,t0),lerp(tl,tr,t1),lerp(bl,br,t1),lerp(bl,br,t0))
                        boxes.append(pdf.Rect(min(p[0] for p in pts),min(p[1] for p in pts),
                                              max(p[0] for p in pts),max(p[1] for p in pts)))
                    else:
                        z=r.width/total_w
                        boxes.append(pdf.Rect(r.x0+face.text_length(t[:l],fontsize=1)*z,r.y0,
                                              r.x0+face.text_length(t[:right],fontsize=1)*z,r.y1))
                hits.append(Hit(page.number,b,m.start(),m.end(),boxes))
    return hits

def substitute(b,changes,repl):
    text=b.text
    styles=[(False,None)]*len(text)
    for l,r,bold,c in b.styles:styles[l:r]=[(bold,c)]*(r-l)
    for hit in reversed(changes):
        l,r=hit.start,hit.end
        text=text[:l]+repl+text[r:]
        styles[l:r]=[styles[l]]*len(repl)
    result=[]
    for j,(bold,c) in enumerate(styles):
        if not bold and c is None:continue
        if result and result[-1][1]==j and result[-1][2:]==(bold,c):
            result[-1]=(result[-1][0],j+1,bold,c)
        else:result.append((j,j+1,bold,c))
    return text,tuple(result)

def replace_steps(raw,hits,repl,cache):
    """A private document lives until completion or cancellation. Yield arrays for inpainting."""
    from visual_search import segments,check_region,latin_style
    import restore
    groups={}
    for hit in hits:groups.setdefault((hit.page,id(hit.block)),[]).append(hit)
    with pdf.open(stream=raw,filetype='pdf') as doc:
        checked=set()
        for (i,_),changes in groups.items():
            b=changes[0].block
            page=doc[i]
            try:
                if b.kind=='ocr':
                    lines=cache.get(i,[b])
                    for piece,part in segments(page,b,changes,repl,lines):
                        check_region(page,piece,lines)
                        patch=yield i,restore.prepare(page,piece,'智能修复')
                        report={}
                        latin=latin_style(page,piece,part)
                        sz,_=edit(doc,i,piece,part,piece.family,piece.size,piece.color,
                                  '适应原框','智能修复',patch=patch,report=report,latin=latin)
                        if sz<piece.size*.72 or report['rows']>1:
                            raise ValueError('替换后原行空间不足，请缩短文字或框选改字。')
                else:
                    if i not in checked:
                        if any(t['type']==3 for t in page.get_texttrace()):
                            raise ValueError('含隐藏文字层，请用框选改字。')
                        checked.add(i)
                    if geometry_edit.protected(page,b.areas):
                        raise ValueError('选区与链接、表单或批注重叠。')
                    text,styles=substitute(b,changes,repl)
                    if text==b.text:continue
                    sz,_=edit(doc,i,b,text,b.family,b.size,b.color,'适应原框',styles=styles)
                    if sz<b.size*.72:raise ValueError('替换后字号过小，请缩短文字或手动改段落。')
            except Exception as e:raise ValueError(f'第 {i+1} 页未能排版，本次替换已取消。\\n{e}') from e
        return doc.tobytes()

def replace_hits(raw,hits,repl,cache=None):
    if not hits:return raw
    import restore
    steps=replace_steps(raw,hits,repl,cache or {})
    patch=None
    try:
        while True:
            _,data=steps.send(patch)
            patch=restore.repair_data(data,'智能修复')
    except StopIteration as done:return done.value
    finally:steps.close()

def line_frame(page,origin,frame):
    """Limit one-line alignment to the free horizontal span around its ink."""
    r=origin.box
    import cells
    if any(k in ('stroke-path','fill-path') for k,_ in page.get_bboxlog()):
        for cell in cells.locate(page):
            if cells.inside(cell,origin):
                inner=cell+(3,0,-3,0)
                if inner.width>=frame.width:return pdf.Rect(inner.x0,frame.y0,inner.x1,frame.y1)
                return frame
    margin=min(page.rect.width*.08,r.x0,page.rect.width-r.x1)
    left,right=margin,page.rect.width-margin
    obstacles=list(page.get_bboxlog())
    obstacles.extend(('interactive',a.rect) for a in page.annots())
    obstacles.extend(('interactive',a.rect) for a in page.widgets())
    obstacles.extend(('interactive',l['from']) for l in page.get_links() if l.get('from'))
    pad=max(2,origin.size*.25)
    for kind,region in obstacles:
        a=pdf.Rect(region)
        if a.y1<=r.y0 or a.y0>=r.y1:continue
        if kind.endswith('text') and a.intersects(r):continue
        if a.x1<=r.x0+1:left=max(left,a.x1+pad)
        elif a.x0>=r.x1-1:right=min(right,a.x0-pad)
        elif kind=='fill-path' and a.contains(r):
            left=max(left,a.x0+pad);right=min(right,a.x1-pad)
        else:return frame
    return pdf.Rect(min(frame.x0,left),frame.y0,max(frame.x1,right),frame.y1)

