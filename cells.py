"""Locate ruled cells from page geometry or a binarized scan, independent of OCR."""
import cv2
import numpy as np
import pymupdf as pdf
from dataclasses import replace

def locate(page):
    from engine import render
    arr,z,x,y=render(page,min(2.8,2450/max(page.rect.width,page.rect.height)))
    grey=cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY)
    bw=cv2.adaptiveThreshold(grey,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,23,8)
    lines=[]
    for horizontal in (True,False):
        def kernel(n):return np.ones((1,n) if horizontal else (n,1),np.uint8)
        layer=cv2.morphologyEx(bw,cv2.MORPH_CLOSE,kernel(max(2,round(z))))
        lines.append(cv2.morphologyEx(layer,cv2.MORPH_OPEN,kernel(max(13,round((20 if horizontal else 13)*z)))))
    grid=cv2.dilate(lines[0]|lines[1],np.ones((3,3),np.uint8))
    contours,hierarchy=cv2.findContours(grid,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
    groups={}
    if hierarchy is None:return []
    for contour,entry in zip(contours,hierarchy[0]):
        if entry[3]<0:continue
        l,t,w,h=cv2.boundingRect(contour)
        if w<max(12,16*z) or h<max(10,9*z) or cv2.contourArea(contour)<.82*w*h:continue
        cell=pdf.Rect((l+x+1)/z,(t+y+1)/z,(l+w+x-1)/z,(t+h+y-1)/z)
        groups.setdefault(entry[3],[]).append(cell)
    result=[]
    for group in groups.values():
        if len(group)<2:continue
        for cell in group:
            if any(a!=cell and (abs(a.y0-cell.y0)<3 or abs(a.x0-cell.x0)<3) for a in group):result.append(cell)
    return sorted(result,key=lambda r:(round(r.y0/3),r.x0))[:3000]

def inside(cell,b):
    return (b.box.tl+b.box.br)*.5 in cell

def align(r,content):
    l=content.x0-r.x0;right=r.x1-content.x1
    if abs(l-right)<max(2,r.width*.05):return 'center'
    if right<l and right<r.width*.19:return 'right'
    return 'left'

def block_at(rect,lines):
    from engine import Block
    actual=[b for b in lines if inside(rect,b)]
    if not actual:
        nearby=[b for b in lines if abs(b.box.y0-rect.y0)<rect.height*.9]
        ref=min(nearby,key=lambda b:abs(b.box.x0-rect.x0),default=Block(rect))
        return Block(rect,'',min(ref.size,rect.height*.68),ref.family,ref.color,'add',cell=rect,alignment='center')
    ordered=sorted(actual,key=lambda b:(round(b.box.y0/3),b.box.x0))
    area=pdf.Rect(ordered[0].box)
    parts=[];styles=[]
    import rich
    for i,b in enumerate(ordered):
        if (rect&b.box).get_area()<.87*b.box.get_area():
            raise ValueError('该行文字跨过表格边界，请改用「改文字」检查选区。')
        if i:parts.append('\n' if b.box.y0-ordered[i-1].box.y0>b.size*.65 else ' ')
        styles.extend(rich.shifted(b.styles,sum(map(len,parts))))
        parts.append(b.text);area|=b.box
    return replace(ordered[0],box=area,text=''.join(parts),areas=tuple(b.box for b in ordered),
                   cell=rect,alignment=align(rect,area),styles=tuple(styles))

def layout_cell(origin,text,family,size,flow):
    from engine import layout
    limit=origin.cell
    pad=min(3.,limit.width*.04)
    r=limit+(pad,0,-pad,0)
    if origin.kind!='add':
        if origin.alignment=='left':r.x0=max(limit.x0,min(origin.box.x0,r.x1-pad))
        if origin.alignment=='right':r.x1=min(limit.x1,max(origin.box.x1,r.x0+pad))
    box=replace(origin,box=r,baseline=0,leading=1.16)
    try:rows,_,sz,top=layout(box,text,family,min(size,limit.height),'固定字号' if flow=='固定字号' else '适应原框')
    except OverflowError:raise ValueError('单元格放不下这些文字，请缩短内容或调小字号。') from None
    if text.strip() and sz<min(size,5.5):raise ValueError('单元格过小，请缩短内容或手动调小字号。')
    total=sz*(1+max(0,len(rows)-1)*box.leading)
    top=(r.height-total)*.5+sz*.82
    if len(rows)==1 and origin.kind!='add':
        baseline=origin.box.y0+(origin.baseline or (origin.box.height-origin.size)*.5+.84*origin.size)-r.y0
        if .74*sz<=baseline<=r.height-.12*sz:top=baseline
    return box,rows,[],sz,top,origin.alignment,'单元格内排版'
