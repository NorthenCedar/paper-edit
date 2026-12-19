"""Pointer gestures for the paper widget. Mutations happen on release only."""
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QColor,QPen
import pymupdf as pdf
import geometry_edit as geo
import grid_edit

def rect(r,z):
    return QRectF(r.x0*z,r.y0*z,r.width*z,r.height*z)

class Gestures:
    def __init__(self,host):
        self.h=host
        self.clear()
    def clear(self):
        self.obj=self.edge=self.start=self.target=self.pos=self.handle=None
    def abort(self):
        self.clear();self.h.paper.unsetCursor();self.h.paper.update()
    def corner(self,x,y):
        if self.obj and self.obj.kind=='image':
            r=self.obj.box
            for i,p in enumerate((r.tl,r.tr,r.br,r.bl)):
                if max(abs(p.x-x),abs(p.y-y))*self.h.z<9:return i
        return None
    def pick(self,x,y):
        h=self.h
        for b in h.groups:
            if (x,y) in b.box:return b
        return min((b for b in h.images if (x,y) in b.box and min(b.box.width,b.box.height)>8 and b.box.get_area()<.92*h.page.rect.get_area()),
                   key=lambda b:b.box.get_area(),default=None)
    def press(self,x,y):
        h=self.h
        if h.mode==6:
            self.handle=self.corner(x,y)
            if self.handle is None:self.obj=self.pick(x,y)
            self.start=(x,y) if self.obj else None
            self.target=self.obj.box if self.obj else None
            h.paper.setFocus()
            h.paper.update()
            if self.obj:h.status.setText('拖动图片移动，拖四角等比缩放。Esc 取消。' if self.obj.kind=='image' else '拖动文字块，松开后应用。Ctrl+Z 撤销。')
            else:h.status.setText('请选择独立的图片或文字块。整页扫描件需先识别文字。')
            return True
        if h.mode==5:
            edge=geo.divider(h.cellRects,x,y,5/h.z)
            if edge:
                self.edge=edge;self.pos=edge[2];self.start=(x,y)
                return True
        return False
    def move(self,x,y):
        h=self.h
        if h.mode==5:
            if not self.start:self.edge=geo.divider(h.cellRects,x,y,5/h.z)
            if self.edge:
                a,vert,prev,lo,hi,mn,mx=self.edge
                h.paper.setCursor(Qt.SizeVerCursor if vert else Qt.SizeHorCursor)
                if self.start:
                    self.pos=min(mx,max(mn,y if vert else x))
                    h.status.setText(f'调整{"行高" if vert else "列宽"}　{self.pos-prev:+.1f} pt　松开应用，Esc 取消。')
                h.paper.update()
                return True
            h.paper.unsetCursor()
        if h.mode!=6:return False
        if self.start:
            if self.handle is None:self.target=geo.translate(self.obj.box,x-self.start[0],y-self.start[1],h.page.rect)
            else:self.target=geo.stretch(self.obj.box,self.handle,x,y,h.page.rect)
            t=self.target
            h.status.setText(f'左 {t.x0:.1f}　上 {t.y0:.1f}　宽 {t.width:.1f}　高 {t.height:.1f} pt　Esc 取消。')
        else:
            k=self.corner(x,y)
            h.paper.hover=self.pick(x,y)
            h.paper.setCursor((Qt.SizeFDiagCursor if k%2==0 else Qt.SizeBDiagCursor) if k is not None else Qt.OpenHandCursor if h.paper.hover else Qt.ArrowCursor)
        h.paper.update();return True
    def release(self,x,y):
        if not self.start:return False
        h=self.h;self.move(x,y)
        edge,pos=self.edge,self.pos
        obj,t=self.obj,self.target
        self.start=self.edge=self.handle=self.pos=self.target=None
        h.paper.update()
        def commit():
            try:
                with pdf.open(stream=h.raw,filetype='pdf') as doc:
                    if edge:
                        a,vert,*_=edge
                        grid_edit.revise(doc,h.index,h.cellRects,a,vert,'resize',pos)
                    else:geo.apply(doc,h.index,obj,t)
                    raw=doc.tobytes()
                h.commit(raw)
                if obj:
                    self.obj=self.pick((t.x0+t.x1)/2,(t.y0+t.y1)/2)
                    h.paper.update()
                h.status.setText('已调整表格。Ctrl+Z 撤销。' if edge else '已调整对象。Ctrl+Z 撤销。')
            except Exception as e:
                h.status.setText('未调整位置。'+str(e))
                h.status.setToolTip(str(e))
        if edge and abs(pos-edge[2])*h.z>2:h.finishThen(commit)
        elif obj and max(abs(a-b) for a,b in zip(t,obj.box))*h.z>2:commit()
        return True
    def paint(self,p):
        h=self.h;z=h.z
        if self.edge:
            a,vert,prev,lo,hi,*_=self.edge
            v=self.pos if self.start else prev
            p.setPen(QPen(QColor('#18854a'),2.6))
            if vert:p.drawLine(QPointF(lo*z,v*z),QPointF(hi*z,v*z))
            else:p.drawLine(QPointF(v*z,lo*z),QPointF(v*z,hi*z))
        if not self.obj:return
        q=rect(self.target or self.obj.box,z)
        if self.start:
            p.save();p.setOpacity(.7)
            source=rect(self.obj.box,h.pic.width()/h.page.rect.width)
            p.drawPixmap(q,h.pic,source)
            p.restore()
        p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor('#167440'),1.8))
        p.drawRect(q)
        if self.obj.kind=='image':
            p.setBrush(QColor('white'))
            for c in (q.topLeft(),q.topRight(),q.bottomLeft(),q.bottomRight()):
                p.drawRoundedRect(QRectF(c.x()-4,c.y()-4,8,8),1.5,1.5)
