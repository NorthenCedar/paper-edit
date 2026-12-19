"""Geometry changes operate on a disposable document, then validate before commit."""
import pymupdf as pdf
import grid_edit,rich
from engine import native,erase_text,faces,font

def translate(box,dx,dy,limit):
    dx=max(limit.x0-box.x0,min(dx,limit.x1-box.x1))
    dy=max(limit.y0-box.y0,min(dy,limit.y1-box.y1))
    return box+(dx,dy,dx,dy)

def stretch(box,k,x,y,limit):
    corners=(box.tl,box.tr,box.br,box.bl)
    anchor=corners[(k+2)%4]
    delta=corners[k]-anchor
    width=limit.x1-anchor.x if delta.x>0 else anchor.x-limit.x0
    height=limit.y1-anchor.y if delta.y>0 else anchor.y-limit.y0
    scale=((x-anchor.x)*delta.x+(y-anchor.y)*delta.y)/(delta.x**2+delta.y**2)
    scale=min(width/box.width,height/box.height,max(8/min(box.width,box.height),scale))
    return pdf.Rect(anchor,anchor+delta*scale).normalize()

def protected(page,rects):
    if any(a.type[0]==pdf.PDF_ANNOT_REDACT for a in page.annots()):return True
    items=[a.rect for a in page.annots()]+[a.rect for a in page.widgets()]
    items.extend(pdf.Rect(l['from']) for l in page.get_links() if l.get('from'))
    return any(r.intersects(q) for r in rects for q in items)

def apply(doc,index,obj,dest):
    page=doc[index];old=obj.box
    if protected(page,(old,dest)):raise ValueError('对象或目标位置含链接、批注或表单，已保留原位置。')
    if not (page.rect+(-.01,-.01,.01,.01)).contains(dest):raise ValueError('对象超出页面。')
    nearby=native(page)
    for tr in page.get_texttrace():
        if tr.get('type')==3 or abs(tr['dir'][0]-1)>.001:
            area=pdf.Rect(tr['bbox'])
            if area.intersects(old) or area.intersects(dest):raise ValueError('与隐藏文字或旋转文字重叠，已保留原位置。')
    if obj.kind=='image':
        info=page.get_image_info(xrefs=True)
        hits=[a for a in info if pdf.Rect(a['bbox']).intersects(old)]
        if len(hits)!=1 or not hits[0]['xref']:
            raise ValueError('图片有叠层或无法独立提取，已保留原图。')
        img=hits[0];a,b,c,d,_,_=img['transform']
        if a<=0 or d<=0 or abs(b)+abs(c)>.01 or max(abs(x-y) for x,y in zip(old,img['bbox']))>.08:
            raise ValueError('暂不支持旋转、镜像或超出页面的图片。')
        if any(q.box.intersects(dest) or q.box.intersects(old) for q in nearby):
            raise ValueError('图片与文字重叠，请换一个空白位置。')
        if any(pdf.Rect(i['bbox']).intersects(dest) for i in info if i is not img):
            raise ValueError('目标位置已有其他图片。')
        page.add_redact_annot(old+(.2,.2,-.2,-.2),fill=False,cross_out=False)
        page.apply_redactions(images=1,graphics=0,text=1)
        if len(doc[index].get_image_info())!=len(info)-1:raise ValueError('无法单独移动该图片。')
        page.insert_image(dest,xref=img['xref'],keep_proportion=False)
        if len(doc[index].get_image_info())!=len(info):raise ValueError('图片位置校验失败。')
    else:
        selected=[b for b in nearby if b.box in obj.areas]
        if not selected or len(selected)!=len(obj.areas):raise ValueError('未能确定文字位置，请重新选择。')
        if any(q.box.intersects(dest) for q in nearby if q.box not in obj.areas):
            raise ValueError('目标位置已有文字，请选择留白。')
        delta=dest.tl-old.tl
        fonts={}
        for b in selected:
            if b.source not in fonts:fonts[b.source]=faces.original_codes(page,b)
            if abs(font(b.family).text_length(b.text,fontsize=b.size)-b.box.width)>max(2,.06*b.box.width):
                raise ValueError('字体宽度差异较大，移动可能改变排版。')
        erase_text(page,obj)
        for b in selected:
            text,marks=rich.normalize(b.text,b.styles)
            rich.Painter(text,marks,b.family).draw(page,text,b.box.x0+delta.x,b.box.y0+delta.y+b.baseline,b.size,b.color,fonts[b.source])

def divider(rects,x,y,tol):
    for a in rects or []:
        vertical=abs(y-a.y1)<=tol and a.x0<=x<=a.x1
        if not vertical and not (abs(x-a.x1)<=tol and a.y0<=y<=a.y1):continue
        try:rows,i,j=grid_edit.matrix(rects,a)
        except ValueError:continue
        if vertical and i+1>=len(rows) or not vertical and j+1>=len(rows[0]):continue
        first,last=rows[0][0],rows[-1][-1]
        if vertical:
            b=rows[i+1][j]
            return a,True,(a.y1+b.y0)/2,first.x0,last.x1,a.y0+13,b.y1-13
        b=rows[i][j+1]
        return a,False,(a.x1+b.x0)/2,first.y0,last.y1,a.x0+20,b.x1-20
