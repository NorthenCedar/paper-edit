import sys,os,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
VERSION='1.0.0'
VISIBLE_MODES=(0,2,3,4,5,6,7,8)
os.chdir(ROOT)
(ROOT/'tmp').mkdir(exist_ok=True)
os.environ['TMP']=os.environ['TEMP']=str(ROOT/'tmp')
from PySide6.QtWidgets import *
from PySide6.QtCore import Qt,QRectF,QPointF,QSize,QThread,Signal,QTimer
from PySide6.QtGui import *
from engine import *
import restore,ink_session,glyph_finder,local_fonts
import paragraphs as reading
import paper_text,region_edit,scan_preview,scan_match,scan_paragraph
import grid_edit,gestures,text_format,document_ui,recovery,stamps,ui_polish,annotations

from desk import STYLE,Frame,Drag,Light,decorate
from PySide6.QtCore import QEvent,QPoint,QSignalBlocker

def label(t='',name='muted'):
    w=QLabel(t);w.setObjectName(name); return w

def btn(t,fn=None,name='',tip=''):
    w=QPushButton(t);w.setObjectName(name);w.setCursor(Qt.PointingHandCursor)
    if tip: w.setToolTip(tip)
    if fn: w.clicked.connect(lambda:fn())
    return w

def row(*items,space=6):
    l=QHBoxLayout();l.setSpacing(space);l.setContentsMargins(0,0,0,0)
    for item in items:
        if item is None:l.addStretch()
        else:l.addWidget(item)
    return l

def combo(options):
    w=QComboBox();w.addItems(options);return w

def qr(r,z):
    return QRectF(r.x0*z,r.y0*z,r.width*z,r.height*z)

def copy_name(src,directory,image):
    """Suggest a free name without appending another '已编辑' on each reopen."""
    import re
    stem=src.stem
    index=1
    while m:=re.fullmatch(r'(.+) - 已编辑(?: \((\d{1,6})\))?',stem):
        index=max(index+1,int(m.group(2) or '1')+1)
        stem=m.group(1)
    ext='.png' if image else '.pdf'
    while True:
        title=stem+' - 已编辑'+(f' ({index})' if index>1 else '')
        if not (directory/(title+ext)).exists():return title+('' if image else ext)
        index+=1

def pix(page,z):
    z=min(z,math.sqrt(12000000/max(1,page.rect.get_area())),10000/max(1,page.rect.width,page.rect.height))
    p=page.get_pixmap(matrix=pdf.Matrix(z,z),colorspace=pdf.csRGB,alpha=False)
    return QPixmap.fromImage(QImage(p.samples,p.width,p.height,p.stride,QImage.Format_RGB888).copy())

def brand():
    return QPixmap(str(ROOT/'paper.png'))

class Reader(QThread):
    ready=Signal(object,str)
    def __init__(self,data):
        super().__init__();self.data=data
    def run(self):
        try:
            result=recognize(*self.data,cancelled=self.isInterruptionRequested)
            if not self.isInterruptionRequested():self.ready.emit(result,'')
        except Exception as e: self.ready.emit([],str(e))

class Inpaint(QThread):
    ready=Signal(object,object,str)
    def __init__(self,key,payload):
        super().__init__()
        self.key=key;self.payload=payload
    def run(self):
        try:self.ready.emit(self.key,restore.repair_data(self.payload,self.key[1]),'')
        except Exception as e:self.ready.emit(self.key,None,str(e))

class _GlyphMaskHighlighter(QSyntaxHighlighter):
    """Hide Qt's ugly '?' replacement diamond for \\ufffd whenever a real captured glyph image exists."""
    def highlightBlock(self,text):
        if not faces.GLYPH_IMAGES:return
        fmt=QTextCharFormat()
        fmt.setForeground(QColor(0,0,0,0))
        for i,ch in enumerate(text):
            if ch in faces.GLYPH_IMAGES:
                self.setFormat(text_format.qtpos(text,i),1,fmt)


class GlyphTextEdit(QPlainTextEdit):
    """QPlainTextEdit that paints real captured glyph images inline in place of \\ufffd while editing."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._glyphHighlighter=_GlyphMaskHighlighter(self.document())
        self._glyphPixCache={}
    def _glyphPixmap(self,ch):
        entry=faces.GLYPH_IMAGES.get(ch)
        if not entry:return None
        png_bytes,w_ratio,h_ratio,asc_ratio=entry
        key=(ch,id(png_bytes))
        cached=self._glyphPixCache.get(key)
        if cached is None:
            pm=QPixmap()
            pm.loadFromData(png_bytes,'PNG')
            cached=(pm,w_ratio,h_ratio,asc_ratio)
            self._glyphPixCache={key:cached}
        return cached
    def keyPressEvent(self,e):
        # Forward canvas/tool/paste hotkeys to Editor instead of letting QListWidget swallow digits/Space as type-ahead search.
        if (e.key()==Qt.Key_Space or ((e.modifiers()&~(Qt.KeypadModifier|Qt.GroupSwitchModifier))==Qt.NoModifier and Qt.Key_1<=e.key()<=Qt.Key_8)
                or e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo)
                or e.matches(QKeySequence.Paste) or (e.key()==Qt.Key_V and bool(e.modifiers()&Qt.ControlModifier))
                or e.key() in (Qt.Key_PageUp,Qt.Key_PageDown)):
            self.host.keyPressEvent(e);return
        super().keyPressEvent(e)
    def paintEvent(self,e):
        super().paintEvent(e)
        if not faces.GLYPH_IMAGES:return
        p=QPainter(self.viewport())
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        fm=QFontMetrics(self.font())
        fpx=max(8.0,float(self.font().pixelSize() if self.font().pixelSize()>0 else fm.height()*0.82))
        cur=QTextCursor(self.document())
        vp_rect=self.viewport().rect()
        block=self.firstVisibleBlock()
        while block.isValid():
            txt=block.text()
            if any(c in faces.GLYPH_IMAGES for c in txt):
                base_pos=block.position()
                for idx,ch in enumerate(txt):
                    if ch not in faces.GLYPH_IMAGES:continue
                    cached=self._glyphPixmap(ch)
                    if not cached or cached[0].isNull():continue
                    pm,w_ratio,h_ratio,asc_ratio=cached
                    idx=text_format.qtpos(txt,idx)
                    cur.setPosition(base_pos+idx)
                    r0=self.cursorRect(cur)
                    if r0.top()>vp_rect.bottom():break
                    if r0.bottom()<vp_rect.top():continue
                    cur.setPosition(base_pos+idx+1)
                    r1=self.cursorRect(cur)
                    cell_w=max(4,r1.left()-r0.left()) if r1.top()==r0.top() else max(4,round(w_ratio*fpx))
                    draw_w=min(cell_w,max(4.0,w_ratio*fpx))
                    draw_h=max(4.0,h_ratio*fpx)
                    dx=r0.left()+max(0.0,(cell_w-draw_w)*0.5)
                    dy=r0.top()+fm.ascent()-asc_ratio*fpx
                    p.drawPixmap(QRectF(dx,dy,draw_w,draw_h),pm,QRectF(pm.rect()))
            block=block.next()
        p.end()


class SheetInput(paper_text.PaperInput,GlyphTextEdit):
    def __init__(self,parent):
        super().__init__(parent)
        self.setupCaret()

class Paper(QWidget):
    def __init__(self,host):
        super().__init__();self.host=host;self.setMouseTracking(True)
        self.start=self.drag=self.dragEnd=self.hover=None
        self.dropperPos=None;self.dropperColor=None
        self.panStart=None;self.panScroll=None
        self.boxDrag=None;self.boxHover=None;self.dragPic=None
    def _active_frame(self):
        h=self.host
        if self.boxDrag is not None:return qr(h.active.box,h.z).adjusted(-3,-3,3,3)
        if h.inline.isVisible():
            if h.inline.mapped():
                frame=qr(h.liveFrame,h.z)
                if h.inline.composing and h.active.cell is None:frame=frame.united(h.inline.compositionRect())
                return frame.adjusted(-3,-3,3,3)
            return QRectF(h.inline.geometry()).adjusted(-2,-2,2,2)
        return qr(h.active.box,h.z)
    def _active_handles(self):
        """Classic Windows 8-handle selection box: 4 corners + 4 edge midpoints centered ON the dashed border."""
        h=self.host
        if not h.active or h.active.cell is not None or h.busy or h.job or h.compare:return ()
        q=self._active_frame()
        l,t,r,b=q.left(),q.top(),q.right(),q.bottom()
        cx,cy=q.center().x(),q.center().y()
        def sq(x,y):return QRectF(x-3,y-3,6,6),QRectF(x-6,y-6,12,12)
        pts=[
            ('tl',l,t,Qt.SizeFDiagCursor),
            ('tr',r,t,Qt.SizeBDiagCursor),
            ('bl',l,b,Qt.SizeBDiagCursor),
            ('br',r,b,Qt.SizeFDiagCursor),
            ('top',cx,t,Qt.SizeVerCursor),
            ('bottom',cx,b,Qt.SizeVerCursor),
            ('left',l,cy,Qt.SizeHorCursor),
            ('right',r,cy,Qt.SizeHorCursor),
        ]
        return tuple((name,*sq(px,py),cur) for name,px,py,cur in pts)
    def _move_grip(self):
        q=self._active_frame()
        x=q.left()-26 if q.left()>=27 else min(self.width()-19,q.right()+8)
        y=q.center().y()-11
        if x<=q.right() and x>=q.left():
            x=q.left()+9
            y=q.top()-29 if q.top()>=29 else q.bottom()+7
        return QRectF(x,y,18,22)
    def _can_move(self):
        h=self.host
        return bool(h.active and h.active.cell is None and abs(h.active.angle)<1.8
                    and not h.busy and not h.job and not h.compare)
    def _hit_box_handle(self,pos):
        pt=QPointF(pos)
        for name,_,hit_r,cur in self._active_handles():
            if hit_r.contains(pt):return name,cur
        if self._can_move():
            q=self._active_frame()
            if self._move_grip().contains(pt) or (q.adjusted(-4,-4,4,4).contains(pt)
                    and not q.adjusted(3,3,-3,-3).contains(pt)):
                return 'move',Qt.SizeAllCursor
        return None,None
    def paintEvent(self,event):
        a=QPainter(self);a.setRenderHint(QPainter.SmoothPixmapTransform)
        h=self.host
        if not hasattr(h,'pic'):return
        moving=self.boxDrag and self.boxDrag[0]=='move' and self.dragPic is not None
        show_backdrop=(h.active and h.inline.isVisible() and not h.inline.mapped() and not h.inkPreview and not h.compare and getattr(h,'editBackdrop',None) is not None)
        a.drawPixmap(self.rect(),h.editBackdrop if (moving and h.editBackdrop) or show_backdrop else h.pic)
        if (h.active and h.inline.isVisible() and not moving and not h.compare and h.scanDraft):
            scan_preview.paint(h,a)
        if show_backdrop and h.active.kind=='ocr' and h.active.region_lines:
            # The viewport itself is translucent. Paint an opaque draft surface
            # on the sheet so the original scan cannot bleed through Qt text.
            a.fillRect(h.inline.geometry(),QColor('#fff9eb' if h.layoutBlocked else '#fffdf7'))
        if h.active and h.inline.isVisible() and h.inline.mapped() and h.inline.composing and not h.compare:
            h.inline.paintComposition(a)
        if moving:
            a.drawPixmap(qr(h.active.box,h.z),self.dragPic,self.dragCrop)
        if h.compare:return
        def mark(r,col,style=Qt.SolidLine):
            a.setPen(QPen(QColor(col),1.4,style));fill=QColor(col);fill.setAlpha(15)
            a.setBrush(fill);a.drawRect(qr(r,h.z).adjusted(-1,-2,1,2))
        def mark_block(b,col,style=Qt.SolidLine):
            if abs(getattr(b,'angle',0.))>=1.8 and len(getattr(b,'quad',()))==4:
                poly=QPolygonF([QPointF(px*h.z,py*h.z) for px,py in b.quad])
                a.setPen(QPen(QColor(col),1.5,style));fill=QColor(col);fill.setAlpha(18)
                a.setBrush(fill);a.drawPolygon(poly)
            else:
                mark(b.box,col,style)
        if h.busy:
            # Unmistakable live scanning animation + pill badge while local OCR is running.
            target_r=qr(getattr(h,'ocrTarget',None) or h.page.rect,h.z)
            phase=(getattr(h,'shimmerPhase',0)%100)/100.0
            a.save();a.setRenderHint(QPainter.Antialiasing)
            if getattr(h,'area',None) or getattr(h,'readCell',None) or getattr(h,'clickpoint',None):
                grad=QLinearGradient(target_r.left()-target_r.width()*.35+target_r.width()*1.7*phase,target_r.top(),
                                     target_r.left()+target_r.width()*1.7*phase,target_r.bottom())
                grad.setColorAt(0,QColor(38,107,59,18))
                grad.setColorAt(.5,QColor(68,188,112,92))
                grad.setColorAt(1,QColor(38,107,59,18))
                a.setPen(QPen(QColor('#266b3b'),1.6,Qt.DashLine));a.setBrush(grad)
                a.drawRoundedRect(target_r.adjusted(-2,-2,2,2),4,4)
            else:
                scan_y=target_r.top()+target_r.height()*phase
                band=QLinearGradient(0,scan_y-38,0,scan_y+12)
                band.setColorAt(0,QColor(38,107,59,0))
                band.setColorAt(.82,QColor(68,188,112,56))
                band.setColorAt(1,QColor(38,107,59,130))
                a.setPen(Qt.NoPen);a.setBrush(band)
                a.drawRect(QRectF(target_r.left(),max(target_r.top(),scan_y-38),target_r.width(),min(50,target_r.bottom()-max(target_r.top(),scan_y-38))))
                a.setPen(QPen(QColor('#288646'),2.0))
                a.drawLine(QPointF(target_r.left(),scan_y),QPointF(target_r.right(),scan_y))
            dots='·'*(1+(getattr(h,'shimmerPhase',0)//14)%3)
            label_txt=f'正在本地识别文字 {dots}  Esc 取消'
            a.setFont(QFont('Microsoft YaHei UI',9,QFont.DemiBold))
            fm=a.fontMetrics()
            pw=fm.horizontalAdvance(label_txt)+26; ph=30
            bx=max(10.,min(self.width()-pw-10.,target_r.center().x()-pw*.5))
            by=target_r.top()-ph-8 if target_r.top()>ph+14 else min(self.height()-ph-10.,target_r.bottom()+8)
            if not (getattr(h,'area',None) or getattr(h,'readCell',None) or getattr(h,'clickpoint',None)):
                by=max(16.,min(self.height()-ph-16.,h.scroll.verticalScrollBar().value()+h.scroll.viewport().height()*.42-22))
            a.setPen(QPen(QColor(255,255,255,55),1));a.setBrush(QColor(22,42,30,224))
            a.drawRoundedRect(QRectF(bx,by,pw,ph),15,15)
            a.setPen(QColor('#f4f9f5'))
            a.drawText(QRectF(bx,by,pw,ph),Qt.AlignCenter,label_txt)
            a.restore()
        elif h.active:
            if h.job:
                # Smooth emerald shimmer inside active OCR box while local LaMa is running.
                box_r=qr(h.active.box,h.z)
                phase=(getattr(h,'shimmerPhase',0)%100)/100.0
                grad=QLinearGradient(box_r.left()-box_r.width()*.4+box_r.width()*1.8*phase,box_r.top(),
                                     box_r.left()+box_r.width()*1.8*phase,box_r.bottom())
                grad.setColorAt(0,QColor(38,107,59,18))
                grad.setColorAt(.5,QColor(82,196,118,95))
                grad.setColorAt(1,QColor(38,107,59,18))
                a.setPen(QPen(QColor('#266b3b'),1.5,Qt.DashLine));a.setBrush(grad);a.drawRect(box_r)
            elif h.inline.isVisible():
                if abs(getattr(h.active,'angle',0.))>=1.8 and len(getattr(h.active,'quad',()))==4:
                    mark_block(h.active,'#266b3b')
                else:
                    q=self._active_frame()
                    a.save()
                    a.setPen(QPen(QColor('#266b3b'),1.0,Qt.DashLine))
                    a.setBrush(Qt.NoBrush);a.drawRect(q)
                    # Classic Windows 8 square handles directly on the 4 corners & 4 edges of the dashed line.
                    for hname,vrect,_,_ in self._active_handles():
                        hot=(self.boxDrag and self.boxDrag[0]==hname) or self.boxHover==hname
                        a.setPen(QPen(QColor('#1c6a37'),1.0))
                        a.setBrush(QColor('#266b3b' if hot else '#ffffff'))
                        a.drawRect(vrect)
                    if self._can_move():
                        grip=self._move_grip()
                        a.setPen(Qt.NoPen)
                        a.setBrush(QColor('#398957' if self.boxHover=='move' else '#24673c'))
                        a.drawRoundedRect(grip,5,5)
                        a.setBrush(QColor('#ffffff'))
                        for dx in (-2.5,2.5):
                            for dy in (-5.,0.,5.):
                                a.drawEllipse(grip.center()+QPointF(dx,dy),1.25,1.25)
                    a.restore()
            elif h.report.get('reason') and h.report.get('reason')!='仅改动差异文字':
                a.setPen(QPen(QColor(38,107,59,135),1,Qt.DashLine))
                a.setBrush(Qt.NoBrush);a.drawRect(qr(h.report.get('box',h.active.box),h.z).adjusted(-2,-2,2,2))
        else:
            if h.mode==5:
                for cell in h.cellRects or []:mark(cell,'#46855e')
            else:
                for b in h.ocr:mark_block(b,'#237569',Qt.DashLine)
            if self.hover:mark_block(self.hover,'#078474')
            if h.mode==8 and self.start and self.dragEnd:
                annotations.paint_preview(a,h.z,h.markupTool,self.start,self.dragEnd,h.markupColor,h.markupWidth)
            elif self.drag:
                if h.mode==7 and getattr(h,'redactMode','visual')!='visual':
                    rr=qr(self.drag,h.z)
                    is_blk=h.redactMode=='black'
                    a.save()
                    a.setPen(QPen(QColor('#111111' if is_blk else '#c2412c'),1.6,Qt.DashLine))
                    a.setBrush(QColor(20,20,20,165) if is_blk else QColor(255,255,255,205))
                    a.drawRect(rr)
                    a.restore()
                else:
                    mark(self.drag,'#c2412c' if h.mode==7 else '#078474',Qt.DashLine)
        h.gesture.paint(a);h.drawDocumentTools(a)
        if getattr(h,'pickingColor',False) and self.dropperPos is not None and self.dropperColor is not None:
            px,py=self.dropperPos; col=self.dropperColor
            bx=min(self.width()-108,px+16); by=max(6,py-36)
            a.save();a.setRenderHint(QPainter.Antialiasing)
            a.setPen(QPen(QColor('#2a3a30'),1));a.setBrush(QColor(250,250,247,238))
            a.drawRoundedRect(QRectF(bx,by,98,28),6,6)
            a.setBrush(QColor(f'#{col:06x}'));a.drawRoundedRect(QRectF(bx+6,by+6,16,16),3,3)
            a.setPen(QColor('#1c2620'));a.setFont(QFont('Consolas',9))
            a.drawText(QRectF(bx+27,by,68,28),Qt.AlignVCenter|Qt.AlignLeft,f'#{col:06X}')
            a.restore()
    def point(self,e):
        r=self.host.page.rect
        return (max(0,min(e.position().x()/self.host.z,r.width)),max(0,min(e.position().y()/self.host.z,r.height)))
    def _sample_pixel(self,pos):
        if not getattr(self.host,'base',None):return None
        dpr=self.host.base.devicePixelRatioF() or 1.0
        img=self.host.base.toImage()
        ix=max(0,min(img.width()-1,round(pos.x()*dpr)))
        iy=max(0,min(img.height()-1,round(pos.y()*dpr)))
        c=img.pixelColor(ix,iy)
        return (c.red()<<16)|(c.green()<<8)|c.blue()
    def mouseMoveEvent(self,e):
        h=self.host
        if self.panStart is not None:
            delta=e.globalPosition().toPoint()-self.panStart
            h.scroll.horizontalScrollBar().setValue(self.panScroll[0]-delta.x())
            h.scroll.verticalScrollBar().setValue(self.panScroll[1]-delta.y())
            return
        if getattr(h,'spacePan',False):
            self.setCursor(Qt.OpenHandCursor);return
        if getattr(h,'pickingColor',False):
            p=e.position().toPoint()
            self.dropperPos=(p.x(),p.y())
            self.dropperColor=self._sample_pixel(p)
            self.setCursor(Qt.CrossCursor);self.update();return
        if h.busy:return
        if self.boxDrag is not None and h.active:
            hname,orig=self.boxDrag
            x,y=self.point(e); pr=h.page.rect
            if hname=='move':
                from geometry_edit import translate
                h.resizeActiveBox(translate(orig,x-self.boxStart[0],y-self.boxStart[1],pr))
                return
            x=(orig.x0 if hname in ('left','tl','bl') else orig.x1)+x-self.boxStart[0]
            y=(orig.y0 if hname in ('top','tl','tr') else orig.y1)+y-self.boxStart[1]
            nx0,ny0,nx1,ny1=orig.x0,orig.y0,orig.x1,orig.y1
            min_h=max(10.,h.active.size*1.05)
            if hname in ('right','tr','br'):nx1=min(pr.width-4.,max(nx0+24.,x))
            if hname in ('left','tl','bl'):nx0=max(4.,min(nx1-24.,x))
            if hname in ('bottom','bl','br'):ny1=min(pr.height-4.,max(ny0+min_h,y))
            if hname in ('top','tl','tr'):ny0=max(4.,min(ny1-min_h,y))
            h.resizeActiveBox(pdf.Rect(nx0,ny0,nx1,ny1))
            return
        if h.picture:
            self.pictureMove(*self.point(e));return
        if h.gesture.move(*self.point(e)):return
        if h.active:
            hname,cur=self._hit_box_handle(e.position())
            if hname!=self.boxHover:
                self.boxHover=hname;self.update()
            if cur is not None:self.setCursor(cur)
            else:self.unsetCursor()
            return
        x,y=self.point(e)
        if self.start:
            a,b=self.start;self.dragEnd=(x,y);self.drag=pdf.Rect(min(a,x),min(b,y),max(a,x),max(b,y))
        else:self.hover=h.hit(x,y)
        self.setCursor(Qt.CrossCursor if h.mode in (2,3,7,8) else Qt.IBeamCursor if self.hover and h.mode!=4 else Qt.PointingHandCursor)
        self.update()
    def pictureMove(self,x,y):
        self.host.picturePoint=(x,y)
        if self.start:
            a,b=self.start;self.drag=pdf.Rect(min(a,x),min(b,y),max(a,x),max(b,y))
        self.setCursor(Qt.CrossCursor);self.update()
    def leaveEvent(self,e):
        self.host.picturePoint=None
        self.dropperPos=None;self.dropperColor=None
        self.hover=None
        if self.boxHover is not None and not self.boxDrag:
            self.boxHover=None
        if not self.host.gesture.start and not self.boxDrag:
            self.host.gesture.edge=None
            self.unsetCursor()
        self.update()
    def mousePressEvent(self,e):
        h=self.host
        if e.button()==Qt.MiddleButton or (e.button()==Qt.LeftButton and getattr(h,'spacePan',False)):
            self.panStart=e.globalPosition().toPoint()
            self.panScroll=(h.scroll.horizontalScrollBar().value(),h.scroll.verticalScrollBar().value())
            self.setCursor(Qt.ClosedHandCursor);return
        if getattr(h,'pickingColor',False):
            if e.button()==Qt.LeftButton:
                col=self._sample_pixel(e.position().toPoint())
                if col is not None:h.applyPickedColor(col)
            else:
                h.stopColorPick()
            return
        if e.button()==Qt.LeftButton and not h.busy and h.active and h.active.cell is None:
            hname,cur=self._hit_box_handle(e.position())
            if hname is not None:
                self.boxStart=self.point(e)
                h.captureDraft()
                self.dragPic=None
                if hname=='move' and h.inline.mapped() and h.editBackdrop:
                    self.dragPic=h.pic
                    r=h.liveFrame
                    sx,sy=self.dragPic.width()/h.page.rect.width,self.dragPic.height()/h.page.rect.height
                    self.dragCrop=QRectF(r.x0*sx,r.y0*sy,r.width*sx,r.height*sy)
                self.boxDrag=(hname,pdf.Rect(h.liveFrame if h.inline.mapped() else h.active.box))
                h.timer.stop()
                self.setCursor(cur);self.update();return
        if e.button()==Qt.LeftButton and not h.busy and h.gesture.press(*self.point(e)):return
        if e.button()==Qt.LeftButton and h.active:
            h.paperClick(*self.point(e));return
        if e.button()==Qt.LeftButton and not h.active and not h.busy:
            self.start=self.point(e);self.dragEnd=self.start;self.drag=None
    def mouseReleaseEvent(self,e):
        if self.panStart is not None:
            self.panStart=self.panScroll=None
            self.setCursor(Qt.OpenHandCursor if getattr(self.host,'spacePan',False) else Qt.ArrowCursor)
            return
        if self.boxDrag is not None:
            moving=self.boxDrag[0]=='move' and self.dragPic is not None
            self.boxDrag=None;self.dragPic=None;self.unsetCursor();self.update()
            if self.host.active:
                self.host.queue()
                if moving or self.host.expandedScan():
                    self.host.timer.stop()
                    self.host.preview()
                self.host.status.setText('拖绿色手柄移动，拖白色方块调大小。Ctrl+Enter 应用，Esc 取消。')
                if self.host.inline.isVisible():self.host.inline.setFocus(Qt.MouseFocusReason)
            return
        if self.host.gesture.release(*self.point(e)):return
        if not self.start:return
        x,y=self.point(e);r=self.drag;start=self.start;self.start=self.drag=self.dragEnd=self.hover=None;self.update()
        if self.host.picture:
            self.host.placePicture(x,y,r if r and min(r.width,r.height)>6 else None);return
        if self.host.mode==8 and not self.host.busy and not self.host.active:
            self.host.applyMarkup(start,(x,y));return
        if self.host.mode==0 and r and max(r.width,r.height)>4 and self.host.dragText(start,(x,y)):return
        if not self.host.busy and not self.host.active:
            self.host.select(x,y,r if r and r.width>6 and r.height>5 else None)
    def contextMenuEvent(self,e):
        h=self.host
        if h.busy or h.active or h.picture or getattr(h,'pickingColor',False):return
        pt=self.point(e)
        b=h.hit(*pt)
        menu=QMenu(self)
        menu.setStyleSheet('QMenu{background:#faf9f5;border:1px solid #ccd2cc;padding:5px} QMenu::item{padding:7px 16px;border-radius:4px} QMenu::item:selected{background:#e2eee4;color:#165a33}')
        if b and b.kind in ('text','ocr'):
            a1=menu.addAction('编辑此文字'); a1.triggered.connect(lambda:h.begin(b,pt))
            a2=menu.addAction('复制文字'); a2.triggered.connect(lambda:h.copyText(b.text))
            if b.kind=='ocr':
                a3=menu.addAction('无痕擦除此区域'); a3.triggered.connect(lambda:h.eraseBox(b.box))
            menu.addSeparator()
        a4=menu.addAction('框选擦除区域'); a4.triggered.connect(lambda:h.changeMode(7))
        a5=menu.addAction('在此处插入图片 / 印章…'); a5.triggered.connect(h.pictureMenu)
        menu.exec(e.globalPos()); menu.deleteLater()


class PageList(QListWidget):
    """Keep PDF page order authoritative, even if the user cancels a drag."""
    def __init__(self,host):
        super().__init__();self.host=host;self.origin=None;self.destination=-1
        self.setToolTip('拖动缩略图调序，右键管理页面')
    def mousePressEvent(self,e):
        item=self.itemAt(e.position().toPoint())
        if e.button()==Qt.LeftButton and item and not self.host.busy:
            self.origin=(self.row(item),e.position().toPoint())
        else:self.origin=None
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.origin and e.buttons()&Qt.LeftButton:
            start,pos=self.origin
            here=e.position().toPoint()
            if (here-pos).manhattanLength()>=QApplication.startDragDistance():
                if here.y()<12 or here.y()>self.viewport().height()-12:
                    bar=self.verticalScrollBar()
                    bar.setValue(bar.value()+(-18 if here.y()<12 else 18))
                self.destination=self.indexAt(here).row()
                self.viewport().setCursor(Qt.ClosedHandCursor)
                self.viewport().update()
                if self.destination>=0:
                    self.host.status.setText(f'松开将第 {start+1} 页移至第 {self.destination+1} 页。Esc 取消。')
                return
        super().mouseMoveEvent(e)
    def stopDrag(self):
        self.origin=None;self.destination=-1;self.viewport().unsetCursor();self.viewport().update()
    def mouseReleaseEvent(self,e):
        origin,dest=self.origin,self.destination
        self.stopDrag()
        super().mouseReleaseEvent(e)
        if origin and e.button()==Qt.LeftButton and 0<=dest<self.count() and dest!=origin[0] and self.indexAt(e.position().toPoint()).row()==dest:
            self.host.pageAction('move',origin[0],dest)
    def keyPressEvent(self,e):
        # Forward canvas/tool/paste hotkeys to Editor instead of letting QListWidget swallow digits/Space as type-ahead search.
        if (e.key()==Qt.Key_Space or ((e.modifiers()&~(Qt.KeypadModifier|Qt.GroupSwitchModifier))==Qt.NoModifier and Qt.Key_1<=e.key()<=Qt.Key_8)
                or e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo)
                or e.matches(QKeySequence.Paste) or (e.key()==Qt.Key_V and bool(e.modifiers()&Qt.ControlModifier))
                or e.key() in (Qt.Key_PageUp,Qt.Key_PageDown)):
            self.host.keyPressEvent(e);return
        super().keyPressEvent(e)
    def paintEvent(self,e):
        super().paintEvent(e)
        if 0<=self.destination<self.count():
            p=QPainter(self.viewport());p.setPen(QPen(QColor('#9aeba2'),2,Qt.DashLine))
            p.drawRoundedRect(self.visualItemRect(self.item(self.destination)).adjusted(1,1,-1,-1),6,6);p.end()

class Editor(document_ui.Tools,text_format.Formats,Frame,QMainWindow):
    visualReader=Reader
    def __init__(self):
        super().__init__()
        self.glyphFinder=glyph_finder.Finder(self)
        local_fonts.load(self.dataDir())
        self.resize(1370,900);self.setMinimumSize(970,665);self.setWindowIcon(QIcon(brand()))
        self.setAcceptDrops(True);self.mode=0;self.z=1.25;self.active=None;self.ocr=[];self.busy=False
        self.gesture=gestures.Gestures(self);self.scanGroups=[];self.autoParagraph=True;self.cellRects=None;self.nextAction=None;self.job=None;self.request=0;self.patches={};self.pending='';self.report={}
        self.journal=None;self.pickingColor=False;self.spacePan=False;self.shimmerPhase=0;self._eraseMode=False
        self.redactMode='visual';self.markupTool='highlight';self.markupColor=0xf7d83b;self.markupWidth=2.0;self._customMarkupColor=False
        self.editBackdrop=None;self.activeQtFont=None;self.ocrTarget=None;self._boxResized=False;self._freeRight=0.;self._origBox=None
        self.pageCache=ui_polish.PageCache(8)
        self.retiredReaders=set()
        QApplication.instance().aboutToQuit.connect(self.waitReaders)
        self.inkPreview=None;self.choosingInk=False
        self.inkStates={}
        self.compare=False;self.back=[];self.forward=[];self.raw=self.saved=None;self.doc=None
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.preview)
        self.thumbTimer=QTimer(self);self.thumbTimer.timeout.connect(self.thumb)
        self.shimmerTimer=QTimer(self);self.shimmerTimer.setInterval(45);self.shimmerTimer.timeout.connect(self._tickShimmer)
        self.prefetchTimer=QTimer(self);self.prefetchTimer.setSingleShot(True);self.prefetchTimer.timeout.connect(self._prefetchAdjacent)
        self.setup_frame()
        wrap=QWidget();self.setCentralWidget(wrap)
        main=row(space=0);wrap.setLayout(main)
        self.rail=QWidget();self.rail.setObjectName('rail');self.rail.setFixedWidth(222);main.addWidget(self.rail)
        rail=QVBoxLayout(self.rail);rail.setContentsMargins(14,8,14,16);rail.setSpacing(3)
        controls=Drag();controls.setFixedHeight(36);lights=row(space=0);controls.setLayout(lights)
        self.lights=[]
        for col,title,fn in [('#ff5f57','关闭',self.close),('#febc2e','最小化',self.showMinimized),('#28c840','最大化 / 还原',self.maximize)]:
            lamp=Light(col,title,fn);lights.addWidget(lamp);self.lights.append(lamp)
        lights.addStretch();lights.addWidget(label('v'+VERSION,'tag'));lights.addSpacing(4)
        rail.addWidget(controls)
        identity=Drag();ids=row(space=11);ids.setContentsMargins(4,8,0,12);identity.setLayout(ids)
        emblem=QLabel();emblem.setFixedSize(38,38)
        emblem.setPixmap(brand().scaled(76,76,Qt.KeepAspectRatio,Qt.SmoothTransformation));emblem.setScaledContents(True)
        ids.addWidget(emblem)
        names=QVBoxLayout();names.setSpacing(2);names.addWidget(label('纸上','brand'));names.addWidget(label('paper-edit · desk','subtitle'));ids.addLayout(names);ids.addStretch()
        rail.addWidget(identity)
        rail.addWidget(label('  编辑工具'))
        rail.addSpacing(4);self.modes=[]
        mode_defs=[
            ('改文字','text','点击文字直接输入  ·  快捷键 1',1),
            ('改文字','paragraph','合并相邻的同格式文字行',None),
            ('框选改字','box','拖框识别图中文字、手写体或倾斜字  ·  快捷键 2',2),
            ('加文字','add','拖出一个文本框  ·  快捷键 3',3),
            ('换图','image','点击原图或拖框替换  ·  快捷键 4',4),
            ('改表格','grid','拖动内部分隔线调整行高或列宽  ·  快捷键 5',5),
            ('移动对象','move','拖动文字块和图片，拖动图片四角等比缩放  ·  快捷键 6',6),
            ('擦除 / 脱敏','eraser','AI 无痕擦除水印，或物理安全涂黑脱敏  ·  快捷键 7',7),
            ('标注 / 打勾','annotate','荧光高亮、矩形框注、箭头与表单打勾 ✓  ·  快捷键 8',8),
        ]
        for i,(t,key,tip,badge) in enumerate(mode_defs):
            b=decorate(btn('  '+t,lambda j=i:self.changeMode(j),'mode',tip),key,'#e0e9e1')
            b.setCheckable(True);b.setFocusPolicy(Qt.NoFocus);self.modes.append(b)
            if i==1:b.setParent(self);b.hide()  # Legacy hidden mode kept for internal/test compatibility.
            else:
                ui_polish.attach_key_badge(b,badge)
                rail.addWidget(b)
        self.scan=decorate(btn('  识别本页',self.scanHere,'mode','本地 OCR 识别扫描件和照片'),'ocr','#e0e9e1')
        rail.addWidget(self.scan);rail.addSpacing(12)
        self.pageTotal=label('','subtitle');rail.addLayout(row(label('  页面'),None,self.pageTotal));rail.addSpacing(3)
        self.pages=PageList(self);self.pages.setSpacing(4)
        self.pages.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.pages.setViewMode(QListView.IconMode);self.pages.setMovement(QListView.Static)
        self.pages.setFlow(QListView.LeftToRight);self.pages.setWrapping(True)
        self.pages.setResizeMode(QListView.Adjust);self.pages.setIconSize(QSize(70,92))
        self.pages.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.pages.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pages.currentRowChanged.connect(self.navigate)
        rail.addWidget(self.pages,1)
        rule=QFrame();rule.setStyleSheet('background:rgba(255,255,255,35)');rule.setFixedHeight(1);rail.addWidget(rule)
        rail.addSpacing(6);self.state=label('就绪','state')
        self.state.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.lamp=label('●');self.lamp.setStyleSheet('color:#79d37c;font-size:16px')
        self.shortcutBtn=decorate(btn(' 快捷键',self.help,'mode','查看全部快捷键与使用技巧  ·  F1 / Ctrl+/'),'help','#d6dfd6')
        self.shortcutBtn.setStyleSheet('QPushButton#mode{padding:4px 7px;font-size:12px;color:#deebdf;border:1px solid rgba(255,255,255,32);border-radius:7px} QPushButton#mode:hover{background:rgba(236,244,236,36)}')
        status_row=row(self.lamp,self.state,self.shortcutBtn,space=6)
        status_row.setStretch(1,1)
        rail.addLayout(status_row)
        self.draftLabel=label('本地处理  ·  原件保留','subtitle');rail.addWidget(self.draftLabel)
        pane=QWidget();pane.setObjectName('pane');main.addWidget(pane,1)
        v=QVBoxLayout(pane);v.setSpacing(0);v.setContentsMargins(0,0,0,0)
        def bar(height,name):
            w=Drag();w.setObjectName(name);w.setFixedHeight(height);v.addWidget(w)
            l=QHBoxLayout(w);l.setContentsMargins(22,0,22,0);l.setSpacing(8);return l
        top=bar(68,'header')
        self.op=decorate(btn(' 打开文件',self.openAnother,'border','打开 PDF、JPG 或 PNG  ·  Ctrl+O'),'folder')
        self.recentBtn=decorate(btn('',self.recentMenu,'border','最近打开的文件'),'recent')
        self.recentBtn.setFixedWidth(34)
        self.save=decorate(btn(' 另存 PDF',self.saveAs,'primary','另存为副本  ·  Ctrl+S'),'save','white')
        self.title=label('','mono');self.title.setTextFormat(Qt.PlainText);self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.heading=label('编辑文档','title');self.imageSize=None
        top.addWidget(self.heading);top.addSpacing(5);top.addWidget(self.title,1)
        self.buildDocumentTools(top,v,btn,decorate)
        top.addWidget(self.op);top.addWidget(self.recentBtn);top.addWidget(self.save)
        tools=bar(48,'toolbar')
        self.openedRaw=None
        self.restoreBtn=btn('一键复原',self.restoreOriginal,'border','恢复到打开时的整份文档，已应用的修改可用 Ctrl+Z 找回')
        self.restoreBtn.setStyleSheet('padding:4px 6px;font-size:13px')
        self.undo=decorate(btn(' 撤销',lambda:self.undoEdit(-1),tip='Ctrl+Z'),'undo')
        self.redo=decorate(btn(' 重做',lambda:self.undoEdit(1),tip='Ctrl+Y'),'redo')
        self.zoom=btn('125%',self.zoomMenu,tip='点击选择缩放比例')
        self.zoom.setMinimumWidth(52);self.zoom.setStyleSheet('font:13px Consolas;color:#474b44;padding:4px 6px')
        for button in (self.undo,self.redo,self.restoreBtn):
            button.setFocusPolicy(Qt.NoFocus)
            tools.addWidget(button)
        self.autoBtn=btn('自动分段',self.toggleAuto,'border','点击切换自动识别段落或只改一行')
        self.autoBtn.setCheckable(True);self.autoBtn.setChecked(True)
        self.focusBtn=btn('只看纸面',self.togglePanel,'border','折叠右侧编辑栏，继续在纸面输入')
        self.focusBtn.setCheckable(True)
        tools.addWidget(self.autoBtn);tools.addWidget(self.focusBtn)
        self.formatBar=QWidget()
        fmt=row(space=3);self.formatBar.setLayout(fmt)
        self.styleButtons={}
        for name,title,tip,style in [
            ('bold','B','加粗 · Ctrl+B','font-weight:800'),
            ('italic','I','斜体 · Ctrl+I','font-style:italic'),
            ('underline','U','下划线 · Ctrl+U','text-decoration:underline'),
            ('strike','S','删除线 · Ctrl+Shift+X','text-decoration:line-through')]:
            button=btn(title,lambda n=name:self.applyStyle(n),'border',tip)
            button.setCheckable(True);button.setFixedWidth(29);button.setAccessibleName(tip.split()[0])
            button.setStyleSheet('QPushButton#border{padding:3px 1px;font-size:15px;'+style+'}QPushButton#border:checked{background:#d6eddb;color:#155a33;border-color:#81ae8a}')
            self.styleButtons[name]=button
        self.boldBtn=self.styleButtons['bold'];self.italicBtn=self.styleButtons['italic']
        self.inkBtn=btn('字色',lambda:self.applyStyle('color'),'border','更改选中文字的颜色')
        self.clearBtn=btn('清除格式',lambda:self.applyStyle('clear'),'border','清除所选文字的局部格式')
        for button in (self.inkBtn,self.clearBtn):button.setStyleSheet('padding:3px 5px;font-size:13px;')
        for button in (*self.styleButtons.values(),self.inkBtn,self.clearBtn):
            button.setFocusPolicy(Qt.NoFocus);fmt.addWidget(button)
        tools.addWidget(self.formatBar)
        self.tableBar=QWidget()
        layout=row(space=3);self.tableBar.setLayout(layout);self.tableButtons={}
        for name,vertical,action in [('上插行',True,'before'),('下插行',True,'after'),('左插列',False,'before'),('右插列',False,'after'),('删行',True,'delete'),('删列',False,'delete')]:
            b=btn(name,lambda v=vertical,a=action:self.tableCommand(v,a),'danger' if action=='delete' else 'border',name+'，固定表格外框')
            b.setStyleSheet('padding:4px 5px;font-size:13px')
            self.tableButtons[name]=b;layout.addWidget(b)
        tools.addWidget(self.tableBar);tools.addStretch()
        self.toolsLayout=tools
        self.moreTools=bar(40,'toolbar')
        self.moreTools.parentWidget().hide()
        self.toolsOnSecondRow=False
        for b in [decorate(btn('',lambda:self.scale(.8),tip='缩小'),'minus'),self.zoom,
                  decorate(btn('',lambda:self.scale(1.25),tip='放大'),'plus'),decorate(btn(' 适宽',self.fit,tip='适应窗口宽度'),'fit')]:tools.addWidget(b)
        body=row(space=0);v.addLayout(body,1)
        self.scroll=QScrollArea();self.scroll.setAlignment(Qt.AlignHCenter|Qt.AlignTop)
        self.paper=Paper(self);self.mat=QWidget();self.mat.setObjectName("mat");m=QVBoxLayout(self.mat);m.setContentsMargins(24,22,24,26);m.addWidget(self.paper)
        shadow=QGraphicsDropShadowEffect();shadow.setBlurRadius(17);shadow.setOffset(0,3);shadow.setColor(QColor(39,56,67,42))
        # Shadow on the sheet, leaving the caret and IME as native child widgets.
        self.paper.setGraphicsEffect(shadow)
        self.scroll.setWidget(self.mat);self.mat.setAutoFillBackground(False);body.addWidget(self.scroll,1)
        self.toast=ui_polish.Toast(self.scroll)
        self.dropOverlay=ui_polish.DropOverlay(self.scroll)
        self.scroll.installEventFilter(self)
        self.side=QFrame();self.side.setObjectName('side');self.side.setFixedWidth(288);body.addWidget(self.side)
        side_root=QVBoxLayout(self.side);side_root.setContentsMargins(0,0,0,0);side_root.setSpacing(0)
        self.sideStack=QStackedWidget();side_root.addWidget(self.sideStack)
        # Page 0: Docked idle/context panel wrapped in a frameless scroll area so compact windows never clip text
        self.idlePanel=QScrollArea();self.idlePanel.setWidgetResizable(True)
        self.idlePanel.setFrameShape(QFrame.NoFrame)
        self.idlePanel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        idle_body=QWidget()
        idle=QVBoxLayout(idle_body);idle.setContentsMargins(16,15,16,15);idle.setSpacing(10)
        self.idleTitle=label('改文字','title');idle.addWidget(self.idleTitle)
        self.idleDoc=label('','info');self.idleDoc.setWordWrap(True);idle.addWidget(self.idleDoc)
        self.idleGuide=label('','muted');self.idleGuide.setWordWrap(True);idle.addWidget(self.idleGuide)
        # Contextual card for Mode 7: AI Erase vs Physical Secure Redaction
        self.redactCard=QFrame()
        self.redactCard.setStyleSheet('QFrame{background:#f1f4ef;border:1px solid #d5ddd2;border-radius:8px}')
        rc_lay=QVBoxLayout(self.redactCard);rc_lay.setContentsMargins(10,10,10,10);rc_lay.setSpacing(6)
        rc_head=label('擦除 / 脱敏方式','info');rc_head.setStyleSheet('font-weight:600;color:#233329;border:none;background:transparent')
        rc_lay.addWidget(rc_head)
        self.redactButtons={}
        redact_style=('QPushButton#border{text-align:left;padding:6px 9px;font-size:12.5px;border-radius:6px}'
                      'QPushButton#border:checked{background:#d9eee0;color:#14562e;border-color:#5fa173;font-weight:600}')
        for rkey,rtitle,rtip in [
            ('visual','AI 无痕擦除（保留底纹）','使用本地 LaMa 纹理修复抹除水印、日期或污点'),
            ('black','安全涂黑脱敏（物理销毁）','彻底删除选区底层 PDF 文字流与位图像素并涂黑，不可复制恢复'),
            ('white','安全涂白脱敏（物理销毁）','彻底删除选区底层 PDF 文字流与位图像素并涂白，适合浅色表单'),
        ]:
            rb=btn(rtitle,lambda k=rkey:self.setRedactMode(k),'border',rtip)
            rb.setCheckable(True);rb.setChecked(rkey=='visual');rb.setFocusPolicy(Qt.NoFocus);rb.setStyleSheet(redact_style)
            self.redactButtons[rkey]=rb;rc_lay.addWidget(rb)
        self.redactNote=label('','muted');self.redactNote.setWordWrap(True)
        self.redactNote.setStyleSheet('font-size:11.5px;color:#4f5f53;border:none;background:transparent')
        rc_lay.addWidget(self.redactNote)
        self.redactCard.hide();idle.addWidget(self.redactCard)
        # Contextual card for Mode 8: Vector Annotations & Form Checkmarks
        self.markupCard=QFrame()
        self.markupCard.setStyleSheet('QFrame{background:#f1f4ef;border:1px solid #d5ddd2;border-radius:8px}')
        mc_lay=QVBoxLayout(self.markupCard);mc_lay.setContentsMargins(10,10,10,10);mc_lay.setSpacing(8)
        mc_head=label('标注与表单打勾','info');mc_head.setStyleSheet('font-weight:600;color:#233329;border:none;background:transparent')
        mc_lay.addWidget(mc_head)
        mc_grid=QGridLayout();mc_grid.setSpacing(5);mc_grid.setContentsMargins(0,0,0,0)
        self.markupButtons={}
        mk_style=('QPushButton#border{padding:6px 4px;font-size:12.5px;border-radius:6px}'
                  'QPushButton#border:checked{background:#d9eee0;color:#14562e;border-color:#5fa173;font-weight:600}')
        for idx,(mkey,mtitle,mtip) in enumerate(annotations.MARKUP_TOOLS):
            mb=btn(mtitle,lambda k=mkey:self.setMarkupTool(k),'border',mtip)
            mb.setCheckable(True);mb.setChecked(mkey==self.markupTool);mb.setFocusPolicy(Qt.NoFocus);mb.setStyleSheet(mk_style)
            self.markupButtons[mkey]=mb
            mc_grid.addWidget(mb,idx//2,idx%2)
        mc_lay.addLayout(mc_grid)
        sw_row=row(space=5)
        self.markupSwatches={}
        for cname,chex in annotations.MARKUP_COLORS:
            sw=btn('',lambda c=chex:self.setMarkupColor(c,True),'border',cname)
            sw.setFixedSize(26,26);sw.setFocusPolicy(Qt.NoFocus)
            self.markupSwatches[chex]=sw;sw_row.addWidget(sw)
        self.markupCustomCol=btn('自选',self.pickMarkupColor,'border','自定义标注颜色')
        self.markupCustomCol.setStyleSheet('padding:3px 6px;font-size:12px')
        sw_row.addStretch(1);sw_row.addWidget(self.markupCustomCol)
        mc_lay.addLayout(sw_row)
        w_lbl=label('线条粗细','muted');w_lbl.setStyleSheet('font-size:12px;color:#4f5f53;border:none;background:transparent')
        self.markupWidthSpin=QDoubleSpinBox();self.markupWidthSpin.setRange(1.0,6.0);self.markupWidthSpin.setSingleStep(0.5);self.markupWidthSpin.setDecimals(1);self.markupWidthSpin.setSuffix(' pt');self.markupWidthSpin.setValue(self.markupWidth);self.markupWidthSpin.setFixedWidth(84)
        self.markupWidthSpin.valueChanged.connect(lambda v:setattr(self,'markupWidth',float(v)))
        mc_lay.addLayout(row(w_lbl,None,self.markupWidthSpin))
        self.markupCard.hide();idle.addWidget(self.markupCard)
        idle_rule=QFrame();idle_rule.setStyleSheet('background:#dde2da');idle_rule.setFixedHeight(1);idle.addWidget(idle_rule)
        idle.addWidget(label('快捷操作','muted'))
        self.openImageBtn=decorate(btn(' 打开图片改字',lambda:self.finishThen(lambda:self.choose(True)),'border','打开照片或截图，识别并修改文字'),'folder')
        idle.addWidget(self.openImageBtn)
        self.pasteImageBtn=decorate(btn(' 粘贴截图改字  Ctrl+V',lambda:self.finishThen(lambda:self.pasteClipboardImage(False)),'border','直接粘贴剪贴板截图进入改字；Ctrl+Shift+V 可作为插图贴入当前页'),'paste')
        idle.addWidget(self.pasteImageBtn)
        idle.addWidget(decorate(btn(' 识别本页图中文字',self.scanHere,'border','本地 OCR 识别当前页的图片与扫描件'),'ocr'))
        self.libraryBtn=decorate(btn(' 本地字体库',self.fontLibrary,'border','导入字体，仅在纸上使用'),'text')
        idle.addWidget(self.libraryBtn)
        idle.addWidget(decorate(btn(' 快捷键与使用技巧',self.help,'border','查看全部快捷键  ·  F1 / Ctrl+/'),'help'))
        self.idleSave=decorate(btn(' 另存 PDF 副本',self.saveAs,'border','保存修改后的副本  ·  Ctrl+S'),'save')
        idle.addWidget(self.idleSave)
        idle.addStretch(1)
        self.idlePanel.setWidget(idle_body)
        self.sideStack.addWidget(self.idlePanel)
        # Page 1: Active selection property inspector
        self.editPanel=QWidget()
        s=QVBoxLayout(self.editPanel);s.setContentsMargins(16,15,16,15);s.setSpacing(10)
        self.sideStack.addWidget(self.editPanel)
        from match_panel import MatchPanel
        self.matchPanel=MatchPanel(self)
        self.sideStack.addWidget(self.matchPanel)
        self.matchButton=btn('匹配',self.matchPanel.open,'border','字体匹配 · 对照原稿，为新增字选择字体')
        self.matchButton.setAccessibleName('字体匹配')
        self.matchButton.setStyleSheet('font-size:12px;padding:3px 6px;color:#23753d')
        self.matchButton.hide()
        libraryBtn=btn('字体库',self.fontLibrary,'border','导入并自动匹配本地字体')
        libraryBtn.setStyleSheet('font-size:12px;padding:3px 6px')
        cancelBtn=btn('取消',self.cancel,tip='Esc')
        cancelBtn.setStyleSheet('font-size:12px;padding:3px 5px')
        self.kind=label('','title');self.kind.setStyleSheet('font-size:17px')
        s.addLayout(row(self.kind,None,libraryBtn,self.matchButton,cancelBtn,space=3))
        self.hint=label();self.hint.setTextFormat(Qt.PlainText);self.hint.setWordWrap(True);self.hint.setMaximumHeight(54);s.addWidget(self.hint)
        self.box=GlyphTextEdit();self.box.setPlaceholderText('这里和纸面同步，留空可删除原文');self.box.setMinimumHeight(65)
        self.syncing=False
        self.inline=SheetInput(self.paper);self.inline.setObjectName('inline')
        self.lastSurface=self.inline
        self.inline.hide();self.inline.document().setDocumentMargin(1)
        self.inline.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inline.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inline.installEventFilter(self)
        self.inline.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.inline.cursorPositionChanged.connect(self.growEditor)
        self.inline.setTabChangesFocus(False)
        self.inline.document().documentLayout().documentSizeChanged.connect(self.growEditor)
        self.inline.textChanged.connect(self.inlineChanged)
        self.box.textChanged.connect(self.sideChanged)
        for area in (self.inline,self.box):
            area.selectionChanged.connect(self.trackSelection)
            area.cursorPositionChanged.connect(self.updateFormatButtons)
            area.selectionChanged.connect(self.updateFormatButtons)
        self.box.setTabChangesFocus(True)
        self.typing=btn('回到纸面',self.startTyping,'border','把光标放回页面上的文字')
        self.proof=btn('排版方案',self.chooseLayout,'border','比较留白、字号及续页效果，再选用方案')
        self.alignment=combo(['原对齐','左对齐','居中','右对齐'])
        self.alignment.setToolTip('在可用区域内对齐，单行文字优先使用同一行的留白')
        self.alignment.setFixedWidth(80)
        for button in (self.typing,self.proof):button.setStyleSheet('padding:5px 3px;font-size:13px')
        self.alignment.setStyleSheet('font-size:13px;padding:5px 2px')
        s.addLayout(row(self.typing,self.proof,self.alignment))
        s.addWidget(self.box,1)
        self.sample=ui_polish.SplitPreview(interactive=True)
        self.sample.setAccessibleName('原稿与改后对比预览，左右移动分割线对比，点击查看整页')
        self.sample.setToolTip('左右滑动分割线对比「原稿 | 改后」，点击切到整页校对')
        self.sample.clicked.connect(self.proofreading)
        self.largeSample=ui_polish.SplitPreview(self,interactive=False)
        self.largeSample.hide()
        self.largeSample.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.sample.installEventFilter(self)
        s.addWidget(self.sample);self.sample.hide()
        self.box.installEventFilter(self)
        self.family=combo([]);ui_polish.style_font_combo(self.family,FONTS,font)
        self.family.view().setMinimumWidth(232);self.family.setMinimumWidth(121);self.family.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.family.setMaxVisibleItems(14)
        self.fontSize=QDoubleSpinBox();self.fontSize.setRange(2,500);self.fontSize.setSuffix(' pt');self.fontSize.setDecimals(1)
        s.addLayout(row(self.family,self.fontSize))
        self.col=btn('文字颜色',self.colorDialog,'border')
        self.dropperBtn=decorate(btn('',self.startColorPick,'border','从页面吸取颜色（Esc 取消）'),'dropper')
        self.dropperBtn.setFixedWidth(34)
        self.flow=combo(['智能排版','自动续页','适应原框','固定字号','借用留白','借用行高'])
        self.cellFit=label('格内自动排版')
        self.flowTitle=label('排版')
        s.addLayout(row(self.col,self.dropperBtn,None,self.flowTitle,self.flow,self.cellFit))
        self.bg=combo(['智能修复','AI 精细','AI 笔画','AI 整框','快速修补','纯色','白底']);self.bgLabel=label('背景')
        self.flow.setToolTip('点「排版方案」比较可行的调整。借用留白只移动本段，仅自动续页可插入新页。')
        self.bg.setToolTip('智能修复优先拟合纸色，复杂底图用本地 LaMa。AI 精细适合长条纹理和细字，AI 笔画只修字迹，AI 整框会重绘框内全部内容。')
        self.blurBtn=btn('模糊度 / 粗细',name='border')
        self.blurBtn.setStyleSheet('QPushButton{font-size:13px;padding:5px 7px;color:#216835}'
                                    'QPushButton:checked{background:#e1f2e6;border:1px solid #4a9960}')
        self.blurBtn.setCheckable(True);self.blurBtn.setFocusPolicy(Qt.NoFocus)
        self.blurBtn.toggled.connect(self.showInkControls);self.blurBtn.hide()
        s.addLayout(row(self.bgLabel,self.bg,None,self.blurBtn))
        self.ocrTuneRow=QWidget()
        tune=row(space=6);self.ocrTuneRow.setLayout(tune)
        self.angleLabel=label('角度')
        self.angleSpin=QDoubleSpinBox();self.angleSpin.setRange(-45,45);self.angleSpin.setSingleStep(.5);self.angleSpin.setDecimals(1);self.angleSpin.setSuffix('°');self.angleSpin.setFixedWidth(78)
        self.angleSpin.setToolTip('微调倾斜文字角度（顺时针为正）')
        self.blendCheck=QCheckBox('融入质感')
        self.blendCheck.setToolTip('按原图清晰度与纸纹做柔边与正片叠底融合，保留隐藏可选文字层')
        tune.addWidget(self.angleLabel);tune.addWidget(self.angleSpin);tune.addStretch();tune.addWidget(self.blendCheck)
        s.addWidget(self.ocrTuneRow);self.ocrTuneRow.hide()
        self.inkBar=QWidget()
        ink=QVBoxLayout(self.inkBar);ink.setContentsMargins(0,0,0,0);ink.setSpacing(2)
        self.autoInk=btn('恢复自动',lambda:self.setInkTuning((0,0,0)),'border')
        self.autoInk.setFocusPolicy(Qt.NoFocus)
        self.autoInk.setStyleSheet('padding:2px 6px;font-size:12px;color:#23753d')
        self.autoInk.setToolTip('回到本次打开文档时的字迹，补字恢复为自动匹配。')
        head=label('字迹微调');head.setStyleSheet('font-size:13px;font-weight:bold;color:#28573b')
        ink.addLayout(row(head,None,self.autoInk))
        self.inkSliders=[];self.inkValues=[]
        for name,limit,tip in [('模糊度',180,'向左更清晰，向右更柔和'),
                               ('粗细',180,'向左减细笔画，向右加粗'),
                               ('大小',25,'调整字面大小，保持字距。放大范围受原行和字格限制。')]:
            caption=label(name);caption.setFixedWidth(42)
            val=label();val.setFixedWidth(42);val.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
            for item in (caption,val):item.setStyleSheet('font-size:13px;color:#365841')
            knob=QSlider(Qt.Horizontal);knob.setRange(-limit,limit);knob.setFixedHeight(21)
            knob.setPageStep(max(1,limit//10));knob.setAccessibleName('补字'+name)
            knob.setFocusPolicy(Qt.NoFocus);knob.setToolTip(tip)
            knob.setStyleSheet('QSlider::groove:horizontal{height:4px;background:#d6ddd5;border-radius:2px}'
                               'QSlider::handle:horizontal{width:14px;margin:-5px 0;background:#277442;border-radius:7px}'
                               'QSlider::handle:horizontal:hover{background:#399854}')
            knob.valueChanged.connect(self.inkChanged)
            knob.sliderReleased.connect(self.captureDraft)
            self.inkSliders.append(knob);self.inkValues.append(val)
            ink.addLayout(row(caption,knob,val,space=3))
        self.blurSlider,self.weightSlider,self.scaleSlider=self.inkSliders
        s.addWidget(self.inkBar);self.inkBar.hide()
        self.info=label('','info');self.info.setWordWrap(True);self.info.setMinimumHeight(50);s.addWidget(self.info)
        self.original=btn('按住看原稿',name='border',tip='也可在非输入状态下按住 \\ 键对比原稿')
        self.original.pressed.connect(lambda:self.showOriginal(True));self.original.released.connect(lambda:self.showOriginal(False))
        self.copyBtn=decorate(btn('',lambda:self.copyText(self.box.toPlainText()),'border','复制当前文字到剪贴板'),'copy')
        self.copyBtn.setFixedWidth(34)
        s.addLayout(row(self.original,None,self.copyBtn,btn('清空文字',self.box.clear,'danger')))
        self.applyBtn=btn('应用修改    Ctrl + Enter',self.apply,'primary');s.addWidget(self.applyBtn)
        self.sideStack.setCurrentIndex(0)
        self.side.show()
        for sig in (self.alignment.currentIndexChanged,self.family.currentTextChanged,self.fontSize.valueChanged,self.flow.currentTextChanged,self.bg.currentTextChanged,self.angleSpin.valueChanged,self.blendCheck.toggled):
            sig.connect(self.queue)
        bottom=bar(46,'footer')
        self.pageNo=QSpinBox();self.pageNo.setButtonSymbols(QAbstractSpinBox.NoButtons);self.pageNo.setAlignment(Qt.AlignCenter)
        self.pageNo.setFixedSize(54,34);self.pageNo.editingFinished.connect(lambda:self.navigate(self.pageNo.value()-1))
        self.total=label();self.status=label('','message');self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.prevPage=decorate(btn('',lambda:self.turn(-1),tip='上一页'),'left')
        self.nextPage=decorate(btn('',lambda:self.turn(1),tip='下一页'),'right')
        for w in [self.prevPage,self.pageNo,self.total,self.nextPage]:bottom.addWidget(w)
        bottom.addSpacing(6);bottom.addWidget(self.status,1)
        for key,fn in [('Ctrl+PgDown',lambda:self.turn(1)),('Ctrl+PgUp',lambda:self.turn(-1)),('Ctrl+B',lambda:self.applyStyle('bold')),('Ctrl+I',lambda:self.applyStyle('italic')),('Ctrl+U',lambda:self.applyStyle('underline')),('Ctrl+Shift+X',lambda:self.applyStyle('strike')),('Ctrl+O',self.openAnother),('Ctrl+S',self.saveAs),('Ctrl+Return',self.apply),('Esc',self.escapeAction),('Ctrl+F',lambda:self.findOpen(False)),('Ctrl+H',lambda:self.findOpen(True)),('F3',lambda:self.findStep(1)),('Shift+F3',lambda:self.findStep(-1)),
                       ('Ctrl+=',lambda:self.scale(1.25)),('Ctrl+-',lambda:self.scale(.8)),('F1',self.help),('Ctrl+/',self.help)]:
            a=QShortcut(QKeySequence(key),self);a.activated.connect(fn)
        self._syncMarkupSwatches()
        self.setRedactMode('visual')
        self.setMode(0)
        QApplication.instance().installEventFilter(self)
    def dataDir(self):
        return Path(sys.executable).resolve().parents[2] if getattr(sys,'frozen',False) else ROOT
    def fontLibrary(self,paths=()):
        if self.busy or self.job or self.visualJob:
            self.toastMsg('请等当前识别或修复完成后再导入字体。')
            return
        from font_dialog import FontDialog
        dialog=FontDialog(self)
        if paths:dialog.add(paths)
        dialog.exec()
        dialog.deleteLater()
        if self.active:self.selectionEditor().setFocus()
    def importFonts(self,paths):
        result=local_fonts.import_files(paths)
        if result[0]:self.fontsChanged()
        return result
    def fontsChanged(self):
        current=self.family.currentText()
        with QSignalBlocker(self.family):
            ui_polish.style_font_combo(self.family,FONTS,font)
            if current in FONTS:self.family.setCurrentText(current)
        if not self.doc:return
        b=self.active
        if not b:
            if self.lines:
                pos=self.scroll.verticalScrollBar().value()
                self.go(self.index)
                self.scroll.verticalScrollBar().setValue(pos)
            self.visualCache.clear()
            return
        # A manual selection or tuning stays locked. Refit unmodified controls
        # against the original pixels without replacing either text document.
        if (b.kind!='ocr' or b.cell is not None or current!=b.family or self._boxResized
                or abs(b.size-self.fontSize.value())>.051 or self.scanMatch.choice
                or any(self.scanMatch.tuning) or self.currentInk()):return
        model=scan_match.Collection()
        model.records=self.inkRecords
        matched=model.fit(self.page,b)
        if not model.primary:return
        self.glyphFinder.stop()
        scan_preview.reset(self)
        self.active=matched
        self.scanMatch=model
        self.originalRows=paper_text.positions(self.page,matched)
        with QSignalBlocker(self.family),QSignalBlocker(self.fontSize):
            self.family.setCurrentText(matched.family)
            self.fontSize.setValue(matched.size)
        self.hint.setText('自动匹配  '+matched.family+'  ·  请校对识别结果。')
        self.matchButton.show()
        self.canTune=True;self.blurBtn.show()
        def rebase(state):
            if state[5]!=current or abs(state[6]-b.size)>.051:return state
            return state[:5]+(matched.family,self.fontSize.value())+state[7:]
        self.draftBack=list(map(rebase,self.draftBack))
        self.draftForward=list(map(rebase,self.draftForward))
        self.draftNow=self.draftState()
        self.queue()
    def toastMsg(self,text,ms=2200):
        if hasattr(self,'toast') and self.isVisible():
            self.toast.popup(text,ms)
    def copyText(self,text):
        t=(text or '').strip()
        if not t:
            self.toastMsg('当前没有可复制的文字');return
        QApplication.clipboard().setText(t)
        self.toastMsg('已复制文字到剪贴板')
    def startColorPick(self):
        if not self.active or self.busy:return
        self.pickingColor=True
        self.inline.hide()
        self.paper.setCursor(Qt.CrossCursor)
        self.status.setText('在纸面上移动并点击吸取颜色，右键或 Esc 取消。')
        self.toastMsg('点击页面任意位置吸取颜色')
    def stopColorPick(self):
        if not self.pickingColor:return
        self.pickingColor=False
        self.paper.dropperPos=None;self.paper.dropperColor=None
        self.paper.unsetCursor();self.paper.update()
    def applyPickedColor(self,col):
        self.stopColorPick()
        if self.active and self.selectionEditor().textCursor().hasSelection():
            self.applyStyle('color',col)
        else:
            self.setColor(col);self.queue()
        self.toastMsg(f'已吸取颜色 #{col:06X}')
    def recentMenu(self):
        items=stamps.load_recent(self.dataDir())
        menu=QMenu(self)
        menu.setStyleSheet('QMenu{background:#faf9f5;border:1px solid #ccd2cc;padding:5px} QMenu::item{padding:7px 16px;border-radius:4px} QMenu::item:selected{background:#e2eee4;color:#165a33}')
        menu.addSection('最近打开的文件')
        if not items:
            empty=menu.addAction('暂无最近记录'); empty.setEnabled(False)
        else:
            for path in items:
                p=Path(path)
                act=menu.addAction(f'{p.name}   ({p.parent.name})')
                act.setToolTip(path)
                act.triggered.connect(lambda _,fp=path:self.finishThen(lambda:self.start(fp)))
        menu.exec(self.recentBtn.mapToGlobal(QPoint(0,self.recentBtn.height())))
        menu.deleteLater()
    def zoomMenu(self):
        if not self.doc:return
        menu=QMenu(self)
        menu.setStyleSheet('QMenu{background:#faf9f5;border:1px solid #ccd2cc;padding:5px} QMenu::item{padding:7px 16px;border-radius:4px} QMenu::item:selected{background:#e2eee4;color:#165a33}')
        a_fit=menu.addAction('适应宽度'); a_fit.triggered.connect(self.fit)
        a_page=menu.addAction('适应整页'); a_page.triggered.connect(self.fitPage)
        menu.addSeparator()
        for pct in (50,75,100,125,150,200):
            act=menu.addAction(f'{pct}%')
            act.triggered.connect(lambda _,v=pct/100.0:self.scale(v/self.z))
        menu.exec(self.zoom.mapToGlobal(QPoint(0,self.zoom.height())))
        menu.deleteLater()
    def fitPage(self):
        if not self.doc:return
        vw=max(100,self.scroll.viewport().width()-62)
        vh=max(100,self.scroll.viewport().height()-62)
        target=min(vw/self.page.rect.width,vh/self.page.rect.height)
        self.scale(target/self.z)
    def setRedactMode(self,mode):
        self.redactMode=mode if mode in ('visual','black','white') else 'visual'
        for k,b in getattr(self,'redactButtons',{}).items():
            b.setChecked(k==self.redactMode)
        if hasattr(self,'redactNote'):
            notes={
                'visual':'AI 无痕擦除：保留纸面底纹与背景图像，适合抹除水印、日期或污点。',
                'black':'安全涂黑脱敏：物理销毁选区内的 PDF 文字流与底层位图像素，另存后无法反选复制或恢复。',
                'white':'安全涂白脱敏：物理销毁选区内的 PDF 文字流与底层位图像素并以纯白覆盖，不可复制恢复。',
            }
            self.redactNote.setText(notes[self.redactMode])
        if self.mode==7:
            self.status.setText('在纸面上拖框选定区域：AI 无痕修复背景纹理。' if self.redactMode=='visual' else '在纸面上拖框脱敏：物理销毁底层文字与位图像素，松手即生效，Ctrl+Z 可撤销。')
    def _syncMarkupSwatches(self):
        for chex,sw in getattr(self,'markupSwatches',{}).items():
            sel=(chex==self.markupColor)
            border='2.5px solid #165a33' if sel else '1px solid #b8c2b7'
            sw.setStyleSheet(f'QPushButton#border{{background:#{chex:06x};border:{border};border-radius:13px;padding:0}}')
        if hasattr(self,'markupCustomCol'):
            self.markupCustomCol.setStyleSheet(f'padding:3px 6px;font-size:12px;border-bottom:3px solid #{self.markupColor:06x}')
    def setMarkupTool(self,tool):
        self.markupTool=tool
        for k,b in getattr(self,'markupButtons',{}).items():
            b.setChecked(k==tool)
        if not getattr(self,'_customMarkupColor',False):
            defaults={'highlight':0xf7d83b,'check':0x266b3b,'rect':0xd93829,'arrow':0xd93829,'cross':0xd93829,'circle':0xd93829}
            self.markupColor=defaults.get(tool,0xd93829)
            self._syncMarkupSwatches()
        if self.mode==8:
            tip=next((desc for k,_,desc in annotations.MARKUP_TOOLS if k==tool),'在纸面上拖动或单击添加标注。')
            self.status.setText(tip+' · Ctrl+Z 可撤销。')
    def setMarkupColor(self,col,user=True):
        self.markupColor=int(col)&0xffffff
        if user:self._customMarkupColor=True
        self._syncMarkupSwatches()
    def pickMarkupColor(self):
        c=QColorDialog.getColor(QColor(f'#{self.markupColor:06x}'),self,'选择标注颜色')
        if c.isValid():
            self.setMarkupColor(c.rgb()&0xffffff,user=True)
    def applyMarkup(self,start,end):
        if self.busy or self.active or not self.doc:return
        try:
            raw=annotations.apply_annotation(self.raw,self.index,self.markupTool,start,end,self.markupColor,self.markupWidth)
            self.commit(raw)
            title=next((t for k,t,_ in annotations.MARKUP_TOOLS if k==self.markupTool),'标注')
            self.status.setText(f'已添加{title}。Ctrl+Z 可撤销。')
            self.toastMsg(f'已添加{title} · Ctrl+Z 可撤销',1600)
        except ValueError as e:
            self.status.setText(str(e))
        except Exception as e:
            self.warn(e)
    def redactBox(self,r):
        if self.busy or self.active or not r or r.width<4 or r.height<4:return
        fill=(0.08,0.08,0.08) if self.redactMode=='black' else (1.0,1.0,1.0)
        try:
            raw,before_n,after_n=annotations.apply_secure_redaction(self.raw,self.index,r,fill_color=fill)
            self.commit(raw)
            tag='涂黑' if self.redactMode=='black' else '涂白'
            detail=f'已移除 {before_n} 字并清除底层像素' if before_n else '已物理清除选区底层像素与内容'
            self.status.setText(f'已完成安全{tag}脱敏（{detail}）。Ctrl+Z 可撤销。')
            self.toastMsg(f'安全{tag}脱敏完成 · 底层内容已彻底销毁',2400)
        except Exception as e:
            self.warn(e)
    def pasteClipboardImage(self,as_picture=False):
        if self.busy or self.active:return
        import uuid
        cb=QApplication.clipboard()
        img=cb.image()
        src_path=None
        if img is not None and not img.isNull():
            out=ROOT/'tmp'/f'clip_{uuid.uuid4().hex[:8]}.png'
            if img.save(str(out),'PNG'):src_path=str(out)
        if not src_path:
            md=cb.mimeData()
            if md and md.hasUrls():
                for u in md.urls():
                    if u.isLocalFile():
                        p=Path(u.toLocalFile())
                        if p.is_file() and p.suffix.lower() in ('.png','.jpg','.jpeg','.bmp','.webp','.tif','.tiff'):
                            src_path=str(p);break
        if not src_path:
            self.toastMsg('剪贴板里没有截图或图片，请先截图或复制图片',2200)
            self.status.setText('剪贴板中未检测到图片。截图后按 Ctrl+V 可直接改字。')
            return
        if as_picture and self.doc:
            self.armPicture(src_path)
            self.toastMsg('剪贴板图片已就绪，点击或拖框贴到当前页',2000)
            return
        fresh_demo=bool(self.doc and self.src.name=='练习册.pdf' and self.raw is self.saved and not self.back)
        if not self.doc or fresh_demo:
            self.start(src_path)
            self.toastMsg('已载入剪贴板截图，点文字或拖框直接改字',2400)
            return
        dlg=QDialog(self)
        dlg.setWindowTitle('粘贴剪贴板截图')
        dlg.setMinimumWidth(410)
        lay=QVBoxLayout(dlg);lay.setContentsMargins(20,18,20,16);lay.setSpacing(16)
        msg=QLabel('检测到剪贴板中有图片，要如何处理？')
        msg.setStyleSheet('font-size:14px;color:#19231c')
        lay.addWidget(msg)
        choice=[None]
        def pick(val):
            choice[0]=val;dlg.accept()
        b_doc=btn('新建图片改字',lambda:pick('doc'),'primary')
        b_ins=btn('作为插图贴到当前页',lambda:pick('ins'),'border')
        b_can=btn('取消',dlg.reject,'border')
        b_doc.setDefault(True)
        lay.addLayout(row(None,b_doc,b_ins,b_can,space=8))
        dlg.exec()
        dlg.deleteLater()
        if choice[0]=='doc':
            self.start(src_path)
            self.toastMsg('已载入剪贴板截图，点文字或拖框直接改字',2400)
        elif choice[0]=='ins':
            self.armPicture(src_path)
            self.toastMsg('剪贴板图片已就绪，点击或拖框贴到当前页',2000)
    def eraseBox(self,r):
        if self.busy or self.active or not r or r.width<4 or r.height<4:return
        if getattr(self,'redactMode','visual')!='visual':
            self.redactBox(r);return
        b=Block(r,'',min(16,r.height*.8),kind='ocr',score=0)
        self._eraseMode=True
        self.begin(b)
        self.kind.setText('擦除区域')
        self.hint.setText('拖选区域将用本地修复无痕抹除，保留底层纹理。按 Ctrl+Enter 应用。')
        self.inline.hide()
        self.bg.setCurrentText('AI 整框')
        self.preview()
    def _tickShimmer(self):
        if not self.job and not self.busy:
            self.shimmerTimer.stop();return
        self.shimmerPhase=(self.shimmerPhase+4)%100
        self.paper.update()
    def _prefetchAdjacent(self):
        if not self.doc or self.busy or self.active:return
        nxt=self.index+1
        if nxt<len(self.doc):
            dpr=max(1,self.devicePixelRatioF())
            key=(id(self.raw),nxt,round(self.z*dpr,3))
            if self.pageCache.get(key) is None:
                try:self.pageCache.put(key,pix(self.doc[nxt],self.z*dpr))
                except Exception:pass
    def keyPressEvent(self,e):
        if e.key()==Qt.Key_Escape and self.cancelRead():
            e.accept();return
        focus=QApplication.focusWidget()
        typing=isinstance(focus,(QPlainTextEdit,QLineEdit,QSpinBox,QDoubleSpinBox))
        if not typing and not e.isAutoRepeat():
            if e.key()==Qt.Key_Space:
                self.spacePan=True;self.paper.setCursor(Qt.OpenHandCursor);return
            if e.key()==Qt.Key_Backslash and self.active:
                self.showOriginal(True);return
            no_mod=(e.modifiers()&~(Qt.KeypadModifier|Qt.GroupSwitchModifier))==Qt.NoModifier
            if not self.active and not self.busy and no_mod and Qt.Key_1<=e.key()<=Qt.Key_8:
                idx=e.key()-Qt.Key_1
                if idx<len(VISIBLE_MODES):self.changeMode(VISIBLE_MODES[idx]);return
            if not self.active and not self.busy and e.key()==Qt.Key_V and bool(e.modifiers()&Qt.ControlModifier):
                self.pasteClipboardImage(bool(e.modifiers()&Qt.ShiftModifier));return
        if self.active and not typing and (e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo)):
            self.undoEdit(-1 if e.matches(QKeySequence.Undo) else 1);return
        if not self.active:
            if e.matches(QKeySequence.Undo):self.history(-1);return
            if e.matches(QKeySequence.Redo):self.history(1);return
            if e.key()==Qt.Key_PageDown:self.turn(1);return
            if e.key()==Qt.Key_PageUp:self.turn(-1);return
        super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if not e.isAutoRepeat():
            if e.key()==Qt.Key_Space and self.spacePan:
                self.spacePan=False
                if self.paper.panStart is None:self.paper.unsetCursor()
                return
            if e.key()==Qt.Key_Backslash and self.compare:
                self.showOriginal(False);return
        super().keyReleaseEvent(e)
    def help(self):
        dlg=ui_polish.HelpDialog(self)
        dlg.exec()
        dlg.deleteLater()
    def warn(self,err): QMessageBox.warning(self,'纸上',str(err)[:450])
    def allowed(self):
        if self.busy:return False
        if (self.active and not self.unchanged()) or self.saved is not self.raw:
            return QMessageBox.question(self,'有未保存的修改','继续将丢弃未保存的修改。确定继续吗？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
        return True
    def closeEvent(self,e):
        if self.visualJob:
            self.closeFind()
            self.visualClosing=True
            self.status.setText('正在结束当前页识别…')
            e.ignore();return
        if self.job:
            self.status.setText('正在完成本地修复，结束后将关闭窗口。')
            self.closeAfterJob=True;e.ignore();return
        if not self.allowed():e.ignore()
        else:
            if QApplication.instance():QApplication.instance().removeEventFilter(self)
            self.glyphFinder.reset()
            self.shimmerTimer.stop();self.prefetchTimer.stop()
            if hasattr(self,'toast'):self.toast.stop()
            if self.journal:self.journal.close()
    def choose(self,images=False):
        if self.active or self.busy:return
        types='*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff'
        directory=getattr(self,'lastDirectory',self.dataDir())
        path,_=QFileDialog.getOpenFileName(self,'打开图片改字' if images else '打开 PDF 或图片',str(directory),
            f'图片 ({types})' if images else f'文档 (*.pdf {types});;图片 ({types});;PDF (*.pdf)')
        if path:self.start(path)
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and not self.busy:
            e.acceptProposedAction()
            self.dropOverlay.activate(bool(e.modifiers()&Qt.ShiftModifier))
    def dragMoveEvent(self,e):
        if e.mimeData().hasUrls() and not self.busy:
            e.acceptProposedAction()
            self.dropOverlay.activate(bool(e.modifiers()&Qt.ShiftModifier))
    def dragLeaveEvent(self,e):
        self.dropOverlay.hide()
    def dropEvent(self,e):
        self.dropOverlay.hide()
        path=e.mimeData().urls()[0].toLocalFile()
        if not path:return
        if Path(path).suffix.lower() in local_fonts.FORMATS:
            self.fontLibrary([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
            return
        if (e.modifiers()&Qt.ShiftModifier) and self.doc and path.lower().endswith('.pdf'):
            self.pageAction('import',self.index,target=path)
            self.toastMsg('已将 PDF 页面插入到当前页后')
        else:
            self.finishThen(lambda:self.start(path))
    def start(self,path):
        if self.active or not self.allowed():return
        try:
            raw=load(path)
            with pdf.open(stream=raw,filetype='pdf') as d:
                pix(d[0],.3)
            self.closeFind()
            self.pageCache.clear()
            faces.GLYPH_IMAGES.clear()
            self.inkStates.clear()
            self.pages.clear();self.src=Path(path);self.openedRaw=self.saved=raw;self.back=[];self.forward=[]
            self.lastDirectory=self.src.resolve().parent
            if getattr(sys,'frozen',False) and self.lastDirectory==ROOT:self.lastDirectory=self.dataDir()
            if Path(path).resolve().parent!=ROOT.resolve():
                stamps.record_recent(self.dataDir(),path)
            self.setMode(0);self.reset(raw,0)
            if self.imageSize and self.paper.width()>max(200,self.scroll.viewport().width()-62):
                self.fit()
            if self.journal:self.journal.clean()
            self.status.setText('点击图片上的文字，或拖框识别。Ctrl+S 按原尺寸另存图片。' if self.imageSize else '点文字直接修改，或拖入 PDF / 照片。Space 拖动画布 · 1–8 切工具 · F1 看快捷键。')
        except Exception as e:self.warn('打开失败，请检查文件。\n'+str(e))
    def reset(self,raw,i):
        self.glyphFinder.reset()
        self.clearTransient()
        self.raw=raw
        if self.doc:self.doc.close()
        self.doc=pdf.open(stream=raw,filetype='pdf')
        self.pages.stopDrag();self.pages.blockSignals(True)
        if self.pages.count()!=len(self.doc):
            self.pages.clear()
            for n in range(len(self.doc)):
                item=QListWidgetItem(str(n+1));item.setSizeHint(QSize(82,120));item.setTextAlignment(Qt.AlignCenter);self.pages.addItem(item)
        else:
            for n in range(len(self.doc)):self.pages.item(n).setIcon(QIcon())
        self.pages.setCurrentRow(i);self.pages.blockSignals(False)
        self.pageNo.setRange(1,len(self.doc));self.total.setText('/  '+str(len(self.doc)));self.pageTotal.setText(f'{len(self.doc)} 页  ')
        self.go(i);self.nextThumb=0;self.thumbTimer.start(40)
        if self.journal:self.journal.schedule()
    def thumb(self):
        if not self.doc:return
        while self.nextThumb<len(self.doc):
            i=self.nextThumb;self.nextThumb+=1
            if self.pages.item(i).icon().isNull():
                try:self.thumbnail(i)
                except Exception:pass
                return
        self.thumbTimer.stop()
    def thumbnail(self,i):
        p=self.doc[i];image=pix(p,min(96/p.rect.width,126/p.rect.height)*1.6)
        ico=QIcon()
        for state in (QIcon.Normal,QIcon.Selected,QIcon.Disabled,QIcon.Active):ico.addPixmap(image,state)
        self.pages.item(i).setIcon(ico)
    def go(self,i):
        if i<0 or self.busy or self.active:return
        self.index=i;self.page=self.doc[i];self.cellRects=None;self.syncPage()
        self.imageSize=image_size(self.page) if len(self.doc)==1 and self.src.suffix.lower()!='.pdf' else None
        self.heading.setText('编辑图片' if self.imageSize else '编辑文档')
        self.save.setText(' 另存图片' if self.imageSize else ' 另存 PDF')
        self.idleSave.setText(' 另存图片副本' if self.imageSize else ' 另存 PDF 副本')
        self.lines=native(self.page);self.groups=paragraphs(self.lines,self.page);self.scanGroups=[]
        self.images=[Block(pdf.Rect(a['bbox'])&self.page.rect,kind='image') for a in self.page.get_image_info()]
        self.ocr=ink_session.source_rows(self.page,self.inkStates.get(id(self.raw),()),self.lines)
        self.scanGroups=list(self.ocr)
        self.paper.hover=None;self.thumbnail(i)
        # A filled table should not look like one long paragraph at low line spacing.
        if any(g.members for g in self.groups) and any(k in ('stroke-path','fill-path') for k,_ in self.page.get_bboxlog()):
            self.cellRects=cells.locate(self.page)
            if self.cellRects:
                self.groups=[part for g in self.groups for part in (
                    [b for b in self.lines if b.box in g.areas]
                    if g.members and any(c.intersects(g.box) for c in self.cellRects) else [g])]
        self.redraw();self.controls();self.scroll.verticalScrollBar().setValue(0)
        self.setMode(self.mode)
    def syncPage(self):
        # Page numbers are one-based everywhere outside the engine.
        if not self.doc:return
        with QSignalBlocker(self.pageNo),QSignalBlocker(self.pages):
            self.pageNo.setValue(self.index+1)
            self.pages.setCurrentRow(self.index)
        self.prevPage.setEnabled(not self.busy and self.index>0)
        self.nextPage.setEnabled(not self.busy and self.index+1<len(self.doc))
    def navigate(self,i):
        if not self.doc or i<0:return
        i=min(len(self.doc)-1,i)
        self.syncPage()
        if self.busy:return
        if self.index==i:
            if self.pending=='switch':
                self.pending='';self.nextAction=None
                self.status.setText('留在本页，修复结束后可查看排版。')
            return
        count=len(self.doc);start=self.index
        def jump():
            # A continued paragraph can insert pages before the thumbnail clicked.
            self.go(i+(len(self.doc)-count if i>start else 0))
        self.finishThen(jump)
    def finishThen(self,fn):
        if self.busy:return
        if not self.active:
            fn();return
        self.nextAction=None
        if self.apply('switch'):
            fn()
        elif self.pending=='switch':
            self.nextAction=fn
            self.status.setText('背景修复完成后将应用修改并切换。按 Esc 取消。')
    def changeMode(self,i):
        for j,b in enumerate(self.modes):b.setChecked(j==self.mode or (self.mode==1 and j==0))
        self.finishThen(lambda:self.setMode(i))
    def openAnother(self):
        self.finishThen(self.choose)
    def scanHere(self):
        self.closeFind();self.finishThen(self.read)
    def tableCommand(self,vertical,op):
        if self.mode!=5 or self.busy:return
        cell=self.active.cell if self.active else None
        if cell is None:
            self.status.setText('先点击一个单元格，再选择行列操作。');return
        if op=='delete':
            axis='行' if vertical else '列'
            choice=QMessageBox.question(self,'删除当前'+axis,'将删除整'+axis+'内容，并在原表范围内重新分配空间。可用 Ctrl+Z 撤销。继续吗？',
                                        QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if choice!=QMessageBox.Yes:return
        def run():
            try:
                with pdf.open(stream=self.raw,filetype='pdf') as d:
                    nr,nc,focus=grid_edit.revise(d,self.index,self.cellRects,cell,vertical,op)
                    raw=d.tobytes()
                self.commit(raw)
                if focus:
                    target=self.hit(*focus)
                    if target:self.openCell(target.box)
                self.status.setText(f'表格已调整为 {nr} 行 {nc} 列。Ctrl+Z 可撤销。')
            except Exception as e:self.warn(e)
        self.finishThen(run)

    def toggleAuto(self):
        requested=self.autoBtn.isChecked()
        self.autoBtn.setChecked(self.autoParagraph)
        def change():
            self.autoParagraph=requested
            self.autoBtn.setChecked(requested)
            self.autoBtn.setText('自动分段' if requested else '单行编辑')
            self.setMode(self.mode)
        self.finishThen(change)

    def togglePanel(self):
        hidden=self.focusBtn.isChecked()
        self.side.setVisible(not hidden)
        self.focusBtn.setText('显示右侧栏' if hidden else '只看纸面')
        self.focusBtn.setToolTip('恢复常驻右侧编辑栏' if hidden else '隐藏右侧栏，专注看纸面')
        if self.active:
            self.startTyping()
            QTimer.singleShot(0,self.reveal)
    def updateIdlePanel(self):
        if not hasattr(self,'idleTitle'):return
        names=['改文字','改文字','框选改字','加文字','换图','改表格','移动对象','擦除 / 脱敏','标注 / 打勾']
        guides=[
            '点文字直接编辑，从空白处拖框选多段；上方可切换自动分段与单行编辑。\n\n拖动虚线框上 8 个白色方块可调大小，拖左侧绿色手柄可微调位置。\n\nShift+Enter 强制换行；Ctrl+V 可直接粘贴截图改字。',
            '拖框选择多个段落，保留各段的位置和样式。按 1 恢复常规选字。',
            '在图片、扫描件、手写体或倾斜文字上按住左键拖出选区，本地 OCR 识别后即可替换。',
            '在纸面任意位置拖出一个文本框，直接输入新文字。',
            '点击已有图片直接替换，或在任意区域拖框覆盖新图片。',
            '单击单元格直接改字，Tab 切换下一格；拖动内部分隔线可调整行高和列宽。',
            '拖动文字块或独立图片调整位置，拖动图片四角等比缩放。',
            '拖框选中水印、敏感字或隐私信息：可在下方切换「AI 无痕擦除」或「物理涂黑/涂白脱敏」。',
            '选择下方荧光高亮、矩形框注、箭头或表单打勾 ✓ / 叉号 ✗ / 圆圈 ○，在纸面拖动或单击即可添加矢量标注。',
        ]
        idx=min(self.mode,len(names)-1)
        self.idleTitle.setText(names[idx])
        if hasattr(self,'redactCard'):self.redactCard.setVisible(self.mode==7)
        if hasattr(self,'markupCard'):self.markupCard.setVisible(self.mode==8)
        if self.doc and hasattr(self,'page'):
            r=self.page.rect
            ocr_part=f' · {len(self.ocr)} 处图中文字' if self.ocr else ''
            self.idleDoc.setText(f'第 {self.index+1} / {len(self.doc)} 页  ·  {r.width:.0f} × {r.height:.0f} pt\n本页含 {len(self.lines)} 行原文 · {len(self.images)} 张图片{ocr_part}')
        else:
            self.idleDoc.setText('打开 PDF 或照片即可开始编辑。')
        if self.imageSize:
            w,h=self.imageSize
            self.idleDoc.setText(f'{w} × {h} 像素  ·  原尺寸另存')
            guides[0]='点击图中文字直接修改，也可拖框识别多行。按 Esc 取消识别。\n\n按 Ctrl+S 另存为 PNG、JPG、WebP 或 PDF。建议用 PNG 保留清晰笔画。'
        self.idleGuide.setText(guides[idx])

    def textHit(self):
        if self.mode==1 or (self.mode==0 and self.autoParagraph):
            return self.groups+self.scanGroups
        return self.lines+self.ocr

    def growEditor(self,*args):
        if not self.active or self.active.cell is not None or not self.inline.isVisible() or self.paper.boxDrag or self.layoutBlocked:return
        if self.inline.mapped():
            if self.inline.hasFocus():
                p=self.inline.mapTo(self.mat,self.inline.cursorRect().center())
                self.scroll.ensureVisible(p.x(),p.y(),26,42)
            return
        count=max(1,self.inline.document().lineCount())
        h=self.inline.fontMetrics().lineSpacing()*count+8
        y=self.inline.y()
        minimum=round(self.active.box.height*self.z)+4
        if self.active.kind=='add':minimum=self.inline.fontMetrics().height()+8
        height=min(self.paper.height()-y,max(minimum,min(h,max(145,self.scroll.viewport().height()-45))))
        if self.inline.height()!=height:
            self.inline.resize(self.inline.width(),height)
            self.paper.update()
        if self.inline.hasFocus():
            p=self.inline.mapTo(self.mat,self.inline.cursorRect().center())
            self.scroll.ensureVisible(p.x(),p.y(),26,42)

    def emptyAt(self,x,y):
        if self.mode!=0 or self.busy or self.active:return
        r=reading.blank_box(self.page,x,y)
        if not r:
            self.status.setText('这里没有足够的空白，请用「加文字」拖框指定范围。');return
        b=Block(r,'',14,'微软雅黑',0x253832,'add',baseline=11)
        self.begin(b)
        self.status.setText('直接输入，回车换行，Ctrl+Enter 应用。Esc 取消。')

    def dragText(self,start,end):
        a=self.hit(*start)
        if not a or a.kind not in ('text','ocr') or not a.members and '\n' in a.text:return False
        if end not in a.box+(-5,-5,5,5):return False
        self.begin(a,start)
        cur=self.inline.textCursor()
        pt=QPoint(round(end[0]*self.z),round(end[1]*self.z))
        pos=self.inline.cursorForPosition(self.inline.viewport().mapFrom(self.paper,pt)).position() if self.inline.mapped() else reading.offset(a,*end)
        cur.setPosition(pos,QTextCursor.KeepAnchor)
        self.inline.setTextCursor(cur)
        return True

    def showCells(self):
        if self.cellRects is None:
            self.cellRects=cells.locate(self.page)
        n=len(self.cellRects)
        self.status.setText(f'找到 {n} 个单元格。单击编辑，Tab 换格，拖动内部分隔线调整行高和列宽。' if n else '未找到清晰的表格线。请改用「改文字」或「框选改字」。')
        self.paper.update()
    def stepCell(self,direction):
        cell=self.active.cell
        current=min(range(len(self.cellRects)),key=lambda j:abs(self.cellRects[j].x0-cell.x0)+abs(self.cellRects[j].y0-cell.y0))
        j=current+direction
        if j<0 or j>=len(self.cellRects):
            self.finishThen(lambda:self.status.setText('已到表格边界。'));return
        def reopen():
            if self.cellRects is None:self.cellRects=cells.locate(self.page)
            if self.cellRects and j<len(self.cellRects):self.openCell(self.cellRects[j])
        self.finishThen(reopen)
    def openCell(self,r,point=None):
        try:
            b=cells.block_at(r,self.lines)
            if b.kind=='add' and self.ocr:b=cells.block_at(r,self.ocr)
            if b.kind=='add':
                # Only request OCR when the inside of a cell has visible detail.
                arr=render(self.page,2,r)[0]
                if min(arr.shape[:2])>6:
                    core=arr[2:-2,2:-2].astype('float32')
                    if np.percentile(np.abs(core-np.median(core,axis=(0,1))),99.5)>40:
                        self.read(area=r,cell=r,click=point);return
            self.begin(b,point)
            if point is None:self.inline.selectAll()
        except Exception as e:self.warn(e)
    def turn(self,d):
        if not self.busy:self.navigate(min(len(self.doc)-1,max(0,self.index+d)))
    def syncHistoryButtons(self):
        if self.busy:
            self.undo.setEnabled(False);self.redo.setEnabled(False);return
        if self.active:
            can_undo=bool(getattr(self,'draftBack',())) or not self.unchanged() or bool(self.back)
            can_redo=bool(getattr(self,'draftForward',())) or (bool(getattr(self,'restoreRedo',False)) and bool(self.forward)) or (self.unchanged() and bool(self.forward))
        else:
            can_undo=bool(self.back);can_redo=bool(self.forward)
        self.undo.setEnabled(can_undo);self.redo.setEnabled(can_redo)
    def controls(self):
        for w in [self.op,self.recentBtn,self.pages,self.pageNo,self.scan,self.findButton,self.pictureButton,self.manageButton,self.searchFrame,*self.modes]:w.setEnabled(not self.busy)
        self.syncPage()
        self.restoreBtn.setEnabled(not self.busy and self.openedRaw is not None and
                                   (self.raw is not self.openedRaw or bool(self.active)))
        self.syncHistoryButtons()
        self.save.setEnabled(not self.busy)
        self.autoBtn.setEnabled(not self.busy)
        self.updateTools()
        name=self.src.name+('  *' if self.raw is not self.saved else '')
        if self.busy:
            st,tip,dot='识别中…','正在本地识别文字，按 Esc 取消','#7bc4fa'
        elif self.active:
            st,tip,dot='编辑中','当前正在编辑文字，Ctrl+Enter 应用，Esc 取消','#79d37c'
        elif self.raw is not self.saved:
            st,tip,dot='未保存','有未保存的修改，按 Ctrl+S 另存副本','#f5be4f'
        else:
            st,tip,dot='就绪','文档已就绪，原件始终保留','#79d37c'
        self.state.setText(st);self.state.setToolTip(tip)
        if hasattr(self,'lamp'):self.lamp.setStyleSheet(f'color:{dot};font-size:16px')
        self.title.setText(self.title.fontMetrics().elidedText(name,Qt.ElideMiddle,320))
        self.setWindowTitle(name+'    —    纸上 PDF 编辑器 '+VERSION)
    def redraw(self):
        self.z=min(self.z,12000/max(self.page.rect.height,self.page.rect.width))
        dpr=max(1,self.devicePixelRatioF())
        key=(id(self.raw),self.index,round(self.z*dpr,3))
        cached=self.pageCache.get(key)
        if cached is None:
            cached=pix(self.page,self.z*dpr)
            self.pageCache.put(key,cached)
        self.base=cached
        self.pic=self.base
        self.paper.setFixedSize(max(1,round(self.page.rect.width*self.z)),max(1,round(self.page.rect.height*self.z)))
        self.mat.setFixedSize(self.paper.width()+48,self.paper.height()+48)
        self.zoom.setText(f'{self.z:.0%}');self.paper.update()
        self.prefetchTimer.start(180)
        if self.active:
            self.makeEditBackdrop()
            self.queue();QTimer.singleShot(0,self.reveal)
    def scale(self,k,anchor=None):
        if not self.doc:return
        old_z=self.z
        new_z=max(.05,min(4,self.z*k))
        if abs(new_z-old_z)<1e-6:return
        hbar=self.scroll.horizontalScrollBar(); vbar=self.scroll.verticalScrollBar()
        if anchor is not None:
            # Keep the exact document point under the mouse cursor fixed in the viewport.
            vp=self.scroll.viewport()
            ax,ay=anchor.x(),anchor.y()
            px=(hbar.value()+ax-24)/old_z
            py=(vbar.value()+ay-22)/old_z
            self.z=new_z;self.redraw()
            hbar.setValue(round(px*self.z+24-ax))
            vbar.setValue(round(py*self.z+22-ay))
        else:
            self.z=new_z;self.redraw()
    def fit(self):
        self.scale((self.scroll.viewport().width()-62)/self.page.rect.width/self.z)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'toolsOnSecondRow'):self.fitTools()
        if hasattr(self,'inkBar'):self.fitInspector()
    def fitInspector(self):
        compact=self.height()<760
        short=compact and self.blurBtn.isChecked()
        for w in (self.typing,self.proof,self.alignment):w.setVisible(not short)
        self.box.setMinimumHeight(46 if compact else 65)
        v=8 if compact else 18
        self.editPanel.layout().setContentsMargins(18,v,18,v)
        self.editPanel.layout().setSpacing(5 if compact else 11)
        tuning_open=self.blurBtn.isChecked()
        if self.height()<760 and not tuning_open:self.sample.hide()
        elif self.active and (self.inline.isVisible() or tuning_open) and hasattr(self,'liveCrop') and not self.layoutBlocked:
            self.sample.show()
    def fitTools(self):
        compact=self.width()<1220
        if compact!=self.toolsOnSecondRow:
            self.toolsOnSecondRow=compact
            for widget in (self.formatBar,self.tableBar):
                if compact:
                    self.moreTools.addWidget(widget,0,Qt.AlignLeft)
                else:
                    self.toolsLayout.insertWidget(5,widget)
        self.moreTools.parentWidget().setVisible(compact and (self.active is not None or self.mode==5))
        self.formatBar.setVisible(self.active is not None and self.mode!=5)
        self.tableBar.setVisible(self.mode==5)
    def updateTools(self):
        self.autoBtn.setVisible(self.mode==0)
        self.focusBtn.setVisible(self.mode!=5)
        self.fitTools()
        self.tableBar.setEnabled(bool(self.active and self.active.cell is not None and not self.busy))
        self.updateIdlePanel()
    def setMode(self,i):
        self.stopColorPick()
        self.picture=None;self.picturePixmap=None;self.paper.unsetCursor();self.gesture.clear();self.mode=i;self.updateTools()
        for j,b in enumerate(self.modes):b.setChecked(i==j or (i==1 and j==0))
        self.status.setText([
            '单击一行文字修改。点击图片中的字可自动识别。',
            '单击段落编辑，或拖框选择连续的多行文字。',
            '拖框圈住图片里的字、手写体或倾斜字，四周留少量空白。',
            '在页面上拖出新文字的位置。',
            '点击原图或拖框换图。新图将居中裁切并覆盖选区。',
            '单击单元格修改。',
            '拖动文字块或独立图片，拖图片四角等比缩放。Esc 取消。',
            '在纸面上拖框选定区域：AI 无痕修复纹理，或在右侧切换物理安全脱敏。' if self.redactMode=='visual' else '在纸面上拖框脱敏：物理销毁底层文字与位图像素，松手即生效，Ctrl+Z 可撤销。',
            next((desc for k,_,desc in annotations.MARKUP_TOOLS if k==self.markupTool),'在纸面拖动或单击添加矢量标注。')+' · Ctrl+Z 可撤销。',
        ][i])
        if i==0 and self.autoParagraph:self.status.setText('点正文编辑，拖选文字，从空白处拖框选多段。Shift+Enter 换行。')
        if i==5 and self.doc:self.showCells()
        self.paper.hover=None;self.paper.update()
    def hit(self,x,y):
        if self.mode==5:return next((Block(r) for r in self.cellRects or [] if (x,y) in r),None)
        if self.mode in (2,3,7,8):return None
        data=self.images if self.mode==4 else self.textHit()
        return min((b for b in data if (x,y) in b.box+(-1,-1,1,1)),key=lambda b:b.box.get_area(),default=None)
    def textCell(self,x,y):
        if self.mode not in (0,1):return None
        if self.cellRects is None:
            if not any(k in ('stroke-path','fill-path') for k,_ in self.page.get_bboxlog()):return None
            self.cellRects=cells.locate(self.page)
        return next((r for r in self.cellRects if (x,y) in r),None)
    def select(self,x,y,r=None):
        b=self.hit(x,y)
        if self.mode==7:
            if r is not None:self.eraseBox(r)
            else:self.status.setText('按住鼠标左键，拖出要无痕擦除的区域。')
            return
        if self.mode==5:
            if b:self.openCell(b.box)
            else:self.status.setText('请点击绿色边框内的单元格。')
            return
        if self.mode==4:
            if r is None and b:r=b.box
            if not r:self.status.setText('这里没有独立的图片。可以拖出一个区域覆盖原图。');return
            path,_=QFileDialog.getOpenFileName(self,'选择新图片','','图片 (*.png *.jpg *.jpeg *.webp *.bmp)')
            if path:
                try:
                    with pdf.open(stream=self.raw,filetype='pdf') as d:
                        replace_picture(d[self.index],r,path)
                        self.commit(d.tobytes())
                    self.status.setText('已覆盖选区。可按 Ctrl + Z 撤销。')
                except Exception as e:self.warn(e)
            return
        if self.mode==3:
            if not r:r=pdf.Rect(x,y,min(x+172,self.page.rect.width),min(y+25,self.page.rect.height))
            if r.width>4 and r.height>4:self.begin(Block(r,'',min(15,r.height*.9),kind='add'))
            return
        if r is not None and self.mode==2:
            from region_edit import native_region
            region=native_region(self.lines,r,self.images)
            if region:
                self.begin(region);return
        if r is not None and self.mode in (0,1):
            lines=[l for l in self.lines if (l.box&r).get_area()>.45*l.box.get_area()]
            if lines:
                from paragraph_flow import selection
                self.begin(selection(lines,self.groups));return
        if r is not None:self.read(area=r);return
        if b:self.begin(b,(x,y));return
        cell=self.textCell(x,y)
        if cell is not None:
            self.openCell(cell,(x,y));return
        if self.mode==2:
            self.status.setText('按住鼠标左键，拖出矩形选中要修改的字。');return
        if self.mode==0 and not any((x,y) in a.box for a in self.images):
            if reading.blank_box(self.page,x,y) is not None:
                self.emptyAt(x,y);return
        self.read(click=(x,y))
    def read(self,area=None,click=None,cell=None):
        if self.busy or self.active:return
        self.closeFind();self.busy=True;self.controls()
        self.status.setText('正在本地识别文字，按 Esc 取消')
        self.area=area;self.clickpoint=click;self.readCell=cell
        if area:
            self.ocrTarget=area
            s_min=min(area.width,area.height)
            sc=3.6 if s_min<28 else (2.8 if s_min<85 else 2.2)
        elif click:
            self.ocrTarget=pdf.Rect(click[0]-48,click[1]-20,click[0]+48,click[1]+20)&self.page.rect
            sc=2.0
        else:
            self.ocrTarget=self.page.rect
            sc=2.0
        self.shimmerPhase=0;self.shimmerTimer.start()
        self.paper.setCursor(Qt.BusyCursor);self.paper.update()
        self.toastMsg('首次加载识别模型 · Esc 取消' if model.cache_info().currsize==0 else '正在本地识别文字 · Esc 取消',2400)
        try:
            data=(*render(self.page,sc,area),area or self.page.rect,bool(area))
            self.worker=Reader(data);self.worker.ready.connect(self.recognized);self.worker.start()
        except Exception as e:
            self.busy=False;self.ocrTarget=None;self.shimmerTimer.stop();self.paper.unsetCursor();self.controls();self.paper.update();self.warn(e)
    def waitReaders(self):
        for reader in list(self.retiredReaders):reader.wait()
    def readerEnded(self):
        self.retiredReaders.discard(self.sender())
    def cancelRead(self):
        reader=getattr(self,'worker',None)
        if not self.busy or not isinstance(reader,Reader):return False
        self.worker=None
        self.retiredReaders.add(reader)
        reader.finished.connect(self.readerEnded,Qt.QueuedConnection)
        reader.requestInterruption()
        if reader.isFinished():self.retiredReaders.discard(reader)
        self.busy=False;self.area=self.clickpoint=self.readCell=self.ocrTarget=None
        if not self.job:self.shimmerTimer.stop()
        self.paper.unsetCursor();self.controls();self.paper.update()
        self.status.setText('已取消识别。');self.toastMsg('已取消识别',1000)
        return True
    def recognized(self,blocks,error):
        if self.sender() is not None and self.sender() is not self.worker:return
        if self.worker is None:return
        self.worker.wait();self.worker=None;self.busy=False;self.ocrTarget=None
        if not self.job:self.shimmerTimer.stop()
        self.paper.unsetCursor();self.controls()
        if error:self.warn('识别失败，可重试或使用加文字。\n'+error);self.status.setText('未完成识别');self.paper.update();return
        if self.area and blocks:
            from ocr_spacing import restore_spaces
            blocks=[restore_spaces(self.page,line) for line in blocks]
        if self.readCell is not None:
            if not blocks:
                self.warn('格内有图像，但未识别到文字。请用「框选改字」指定更小的范围。');return
            try:b=cells.block_at(self.readCell,blocks)
            except ValueError as e:self.warn(e);return
            self.begin(b,self.clickpoint)
            if self.clickpoint is None:self.inline.selectAll()
            return
        if self.area:
            r=self.area
            b=Block(r,'',min(16,r.height*.8),kind='ocr',score=0)
            if len(blocks)>1 and all(abs(l.angle)<1.8 and '\n' not in l.text for l in blocks):
                from region_edit import group
                self.begin(group(blocks));return
            if blocks:
                from dataclasses import replace
                b=replace(blocks[0],text='\n'.join(l.text for l in blocks))
                if len(blocks)>1 or abs(getattr(b,'angle',0.))<1.8:
                    offset=0;members=[]
                    for l in blocks:
                        members.append((offset,l.text,pdf.Rect(l.box)))
                        offset+=len(l.text)+1
                    if len(blocks)>1:b.members=tuple(members)
                    else:b.region_lines=(blocks[0],)
                    b.ink_offset+=max(0,b.box.x0-r.x0)
                    if b.baseline:b.baseline+=max(0,b.box.y0-r.y0)
                    b.box=r;b.angle=0.;b.quad=()
                else:
                    b.box=b.box|r
            self.begin(b);return
        self.glyphFinder.remember(self.index,blocks)
        self.ocr=[b for b in blocks if not any((b.box&n.box).get_area()>.45*min(n.box.get_area(),b.box.get_area()) for n in self.lines)]
        # Keep OCR groups separate from native text so the background mask
        # never erases a neighbouring PDF paragraph.
        self.scanGroups=[]
        if self.cellRects is None:self.cellRects=cells.locate(self.page)
        for g in paragraphs(self.ocr,self.page):
            if g.members and (any(a.box.intersects(g.box) for a in self.lines) or any(c.intersects(g.box) for c in self.cellRects)):
                self.scanGroups.extend(b for b in self.ocr if b.box in g.areas)
            else:self.scanGroups.append(g)
        self.paper.update();self.setMode(0)
        if self.clickpoint:
            b=self.hit(*self.clickpoint)
            if b:self.begin(b,self.clickpoint);return
        self.status.setText(f'识别到 {len(self.ocr)} 处图中文字。点击虚线框修改，漏识别时可手动框选。')
    def trackSelection(self):
        widget=self.sender()
        if self.syncing or not widget.textCursor().hasSelection():return
        self.lastSurface=widget
        if (not self.active or not self.draftReady or not self.inkRecords
                or self.active.text!=widget.toPlainText() or not self.unchanged()):return
        cur=widget.textCursor()
        span,old=ink_session.recall(self.inkRecords,self.originalRows,(cur.selectionStart(),cur.selectionEnd()))
        self.scanMatch.selection=span if old and any(old.settings) else None
        self.setInkTuning(old.settings if old else ink_session.ZERO,refresh=False)
        # Loading existing values is navigation, not an edit.
        self.draftNow=self.draftState()
        if self.inkBar.isVisible():self.info.setText(self.inkHint())
    def inlineChanged(self):
        if not self.active or self.syncing:return
        if self.inline.composing and self.inline.toPlainText()==self.box.toPlainText():return
        self.syncing=True
        try:text_format.sync(self.inline,self.box);self.lastSurface=self.inline
        finally:self.syncing=False
        self._autoExpandSingleLine()
        self.queue()
    def _autoExpandSingleLine(self):
        """Allow single-line typing to continue horizontally instead of forcing premature wrap."""
        if not self.active or self.active.members or self.active.cell is not None or self.active.kind=='add':return
        if self._boxResized and not self.autoExpanded:return
        txt=self.inline.toPlainText()
        if '\n' in txt or not txt:return
        if self.active.kind!='text':return
        if self.active.source.startswith(('Type3 (','PaperOutline')):return
        if any(faces.glyph_image(c) for c in self.active.text):return
        if txt==self.active.text and getattr(self,'autoExpanded',False):
            self.active.box=pdf.Rect(self._origBox)
            self._boxResized=self.autoExpanded=False
        if txt==self.active.text:return
        metric=faces.measure_face(font(self.family.currentText()),self.activeResource)
        needed_pt=metric.text_length(txt,fontsize=self.fontSize.value())
        if needed_pt<=self.active.box.width+.25:return
        if needed_pt<=metric.text_length(self.active.text,fontsize=self.fontSize.value())+.25:return
        cur_w=self.active.box.width
        max_x1=max(self.active.box.x1,min(self.page.rect.width-8.,getattr(self,'_freeRight',self.page.rect.width-12.)))
        if needed_pt>cur_w-2. and self.active.box.x1<max_x1:
            new_x1=min(max_x1,self.active.box.x0+needed_pt)
            if new_x1>self.active.box.x1+0.5:
                self.active.box=pdf.Rect(self.active.box.x0,self.active.box.y0,new_x1,self.active.box.y1)
                self.autoExpanded=not self._boxResized or self.autoExpanded
                self._boxResized=True
                self.styleInline()
                self.paper.update()
    def expandedScan(self,rect=None):
        # A larger envelope is spare room, not a new text origin.
        b=self.active
        if (not b or b.kind!='ocr' or not b.region_lines or b.cell is not None
                or not self._origBox or self.alignment.currentIndex() or self.flow.currentIndex()
                or abs(self.angleSpin.value())>=1.8):return False
        if rect is None:
            if not self._boxResized:return False
            rect=b.box
        return (rect+(-.01,-.01,.01,.01)).contains(self._origBox)
    def resizeActiveBox(self,new_rect):
        if not self.active:return
        if self.expandedScan(new_rect) and self.inline.mapped():
            self.liveFrame=pdf.Rect(new_rect)
        elif not (self.paper.boxDrag and self.paper.boxDrag[0]=='move' and self.paper.dragPic is not None):
            self.inline.setRows([])
        self.autoExpanded=False
        self.active.box=pdf.Rect(new_rect)
        self._boxResized=True
        self._freeRight=max(self._freeRight,new_rect.x1)
        if self.paper.boxDrag:
            self.inline.setGeometry(qr(self.active.box,self.z).toAlignedRect())
            self.paper.update()
        else:
            self.styleInline();self.growEditor();self.paper.update()
        self.status.setText(f'文本框尺寸  宽 {new_rect.width:.1f} × 高 {new_rect.height:.1f} pt　松开应用。')
    def makeEditBackdrop(self):
        """Render a clean page backdrop with ONLY the active text erased for transparent WYSIWYG editing."""
        if not self.active or not self.doc:
            self.editBackdrop=None;return
        source=self.sourceBlock()
        if self.active.kind=='add' or len(self.active.region_lines)>1:
            self.editBackdrop=self.base;return
        try:
            dpr=max(1,self.devicePixelRatioF())
            with pdf.open() as d:
                d.insert_pdf(self.doc,from_page=self.index,to_page=self.index)
                p=d[0]
                if self.active.kind=='text':
                    erase_text_clean(p,source)
                elif self.active.kind=='ocr':
                    if any((source.box & pdf.Rect(w[:4])).get_area()>0 for w in p.get_text('words')):
                        erase_text(p,source)
                    patch=self.patches.get(self.patchKey())
                    if patch is not None:
                        p.insert_image(source.box,stream=patch[0],keep_proportion=False)
                    else:
                        repair(p,source.box,'快速修补')
                self.editBackdrop=pix(p,self.z*dpr)
        except Exception:
            self.editBackdrop=self.base
    def sideChanged(self):
        if self.syncing or not self.active:return
        self.syncing=True
        try:text_format.sync(self.box,self.inline);self.lastSurface=self.box
        finally:self.syncing=False
        self._autoExpandSingleLine()
        self.queue()
    def styleInline(self):
        if not self.active:return
        family=self.family.currentText()
        base_qt=font(family).name.removesuffix(' Regular').removesuffix(' Bold').removesuffix(' Italic').removesuffix(' Bold')
        is_bold=('Bold' in font(family).name) or (self.active.kind=='text' and family==self.active.family and any(k in self.active.source.lower() for k in ('bold','semibold','demi','heavy','black')))
        is_italic=('Italic' in font(family).name) or (self.active.kind=='text' and family==self.active.family and ('italic' in self.active.source.lower() or 'oblique' in self.active.source.lower()))
        if family in local_fonts.entries:
            private=local_fonts.entries[family]
            private.ensure_qt()
            base_qt=private.family.replace('"','')
            is_bold=private.bold
            is_italic=private.italic
        use_pdf_font=(self.active.kind=='text' and family==self.active.family and getattr(self,'activeQtFont',None))
        if use_pdf_font:
            qfont=QFont()
            qfont.setFamilies([self.activeQtFont,base_qt])
            css_fam=f'"{self.activeQtFont}","{base_qt}"'
        else:
            qfont=QFont(base_qt)
            css_fam=f'"{base_qt}"'
        qfont.setBold(is_bold)
        qfont.setItalic(is_italic)
        exact_px=max(6.0,min(200.0,self.fontSize.value()*self.z))
        px=max(6,round(exact_px))
        qfont.setPixelSize(px)
        if self.inline.font()!=qfont:self.inline.setFont(qfont)
        self.inline.document().setDefaultFont(qfont)
        self.inline.setAttribute(Qt.WA_TranslucentBackground,True)
        self.inline.viewport().setAutoFillBackground(False)
        self.inline.setFrameShape(QFrame.NoFrame)
        self.inline.setStyleSheet(
            f'QPlainTextEdit#inline{{border:none;background:transparent;padding:0;color:#{self.color:06x};'
            f'font-size:{px}px;font-family:{css_fam};font-weight:{700 if is_bold else 400};'
            f'font-style:{"italic" if is_italic else "normal"};}}'
            f'QPlainTextEdit#inline > QWidget#qt_scrollarea_viewport{{background:transparent;}}'
        )
        if self.inline.mapped():
            self.placeOnSheet();return
        if self.active.members and px>=10:
            delta=exact_px-px
            if abs(delta)<1:
                qfont.setLetterSpacing(QFont.AbsoluteSpacing,delta)
                self.inline.document().setDefaultFont(qfont)
        r=qr(self.active.box,self.z)
        x=max(0,round(r.x())-2)
        metrics=QFontMetrics(qfont)
        line=metrics.height()
        baseline=self.active.baseline or self.active.size*.84
        y=max(0,round(r.top()+baseline*self.z)-metrics.ascent()-2)
        width=max(32,round(r.width())+10)
        if not self.active.members and len(self.active.areas)<=1 and '\n' not in self.inline.toPlainText():
            width=max(24,round(r.width())+4)
        width=min(width,self.paper.width()-x)
        count=min(6,max(1,len(self.active.areas),self.box.document().blockCount()))
        if not self.active.members and len(self.active.areas)<=1 and '\n' not in self.inline.toPlainText() and not self._boxResized:
            height=min(self.paper.height()-y,max(round(r.height())+4,line+4))
        else:
            height=min(self.paper.height()-y,max(round(r.height())+6,min(320,line*count+6)))
        if self.active.cell is not None:
            cell=qr(self.active.cell,self.z).toAlignedRect().adjusted(3,3,-3,-3).intersected(self.paper.rect())
            x,y,width,height=cell.getRect()
        if self.active.kind=='add' and self.active.cell is None:
            height=min(self.paper.height()-y,max(round(r.height())+4,line+10))
        self.inline.setGeometry(x,y,width,height)
        self.inline.ensureCursorVisible()
    def placeOnSheet(self):
        q=qr(self.liveFrame,self.z).toAlignedRect().intersected(self.paper.rect())
        self.inline.setGeometry(q)
        self.inline.viewport().update()
        self.paper.update()
    def chooseLayout(self):
        if not self.active:return
        import layout_choices
        if self.timer.isActive():
            self.timer.stop();self.preview()
        layout_choices.choose(self)
    def proofreading(self):
        if not self.active:return
        self.inline.hide();self.sample.hide()
        if self.side.isVisible():self.box.setFocus()
        else:self.setFocus()
        if self.timer.isActive():
            self.timer.stop()
            self.preview()
    def startTyping(self,point=None):
        if not self.active:return
        self.styleInline()
        self.inline.show();self.inline.raise_();self.inline.setFocus(Qt.MouseFocusReason)
        self.showSample()
        self.growEditor()
        if point:
            pt=QPoint(round(point[0]*self.z),round(point[1]*self.z))
            cur=self.inline.cursorForPosition(self.inline.viewport().mapFrom(self.paper,pt))
            if not self.inline.mapped() and self.active.members and self.inline.toPlainText()==self.active.text:
                cur.setPosition(reading.offset(self.active,*point))
            self.inline.setTextCursor(cur)
        elif not self.active.text:
            self.inline.moveCursor(QTextCursor.End)
        self.paper.update()
    def eventFilter(self,obj,e):
        if e.type()==QEvent.KeyPress and not e.isAutoRepeat() and QApplication.activeWindow() is self:
            if not self.active and not self.busy:
                focus=QApplication.focusWidget()
                typing=isinstance(focus,(QPlainTextEdit,QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox))
                if not typing:
                    no_mod=(e.modifiers()&~(Qt.KeypadModifier|Qt.GroupSwitchModifier))==Qt.NoModifier
                    if no_mod and Qt.Key_1<=e.key()<=Qt.Key_8:
                        idx=e.key()-Qt.Key_1
                        if idx<len(VISIBLE_MODES):
                            self.changeMode(VISIBLE_MODES[idx]);return True
                    if e.key()==Qt.Key_V and bool(e.modifiers()&Qt.ControlModifier) and not bool(e.modifiers()&Qt.AltModifier):
                        self.pasteClipboardImage(bool(e.modifiers()&Qt.ShiftModifier));return True
        if obj is getattr(self,'scroll',None) and e.type()==QEvent.Resize:
            if hasattr(self,'toast') and self.toast.isVisible():self.toast.reposition()
            if hasattr(self,'dropOverlay') and self.dropOverlay.isVisible():self.dropOverlay.setGeometry(self.scroll.rect())
        if obj is getattr(self,'sample',None):
            if e.type()==QEvent.Enter:self.expandSample()
            if e.type()==QEvent.MouseMove and self.largeSample.isVisible() and hasattr(self.sample,'splitRatio'):
                self.largeSample.setSplit(self.sample.splitRatio())
            if e.type() in (QEvent.Leave,QEvent.Hide):self.largeSample.hide()
        if e.type()==QEvent.FocusIn and obj in (getattr(self,'inline',None),getattr(self,'box',None)):self.lastSurface=obj
        if e.type()==QEvent.KeyPress and self.active and obj in (self.box,self.inline):
            if e.modifiers()==Qt.ControlModifier and e.key() in (Qt.Key_B,Qt.Key_I,Qt.Key_U):
                self.applyStyle({Qt.Key_B:'bold',Qt.Key_I:'italic',Qt.Key_U:'underline'}[e.key()]);return True
            if e.modifiers()==(Qt.ControlModifier|Qt.ShiftModifier) and e.key()==Qt.Key_X:
                self.applyStyle('strike');return True
        if self.active and obj in (self.inline,self.box) and e.type()==QEvent.KeyPress:
            if e.matches(QKeySequence.Undo) or e.matches(QKeySequence.Redo):
                self.undoEdit(-1 if e.matches(QKeySequence.Undo) else 1)
                return True
            self.captureDraft()
            if e.key() in (Qt.Key_Return,Qt.Key_Enter) and e.modifiers() in (Qt.ShiftModifier,Qt.ShiftModifier|Qt.KeypadModifier):
                obj.insertPlainText('\n');return True
        if obj in (getattr(self,'inline',None),getattr(self,'box',None)) and self.active and e.type()==QEvent.KeyPress:
            if self.active.cell is not None and e.key() in (Qt.Key_Tab,Qt.Key_Backtab):
                self.stepCell(-1 if (e.key()==Qt.Key_Backtab or e.modifiers()&Qt.ShiftModifier) else 1);return True
            if e.key() in (Qt.Key_PageDown,Qt.Key_PageUp) and e.modifiers()&Qt.ControlModifier:
                self.turn(1 if e.key()==Qt.Key_PageDown else -1);return True
        if obj is getattr(self,'inline',None) and self.active:
            if e.type()==QEvent.FocusOut:
                QTimer.singleShot(0,self.hideTyping)
            if e.type()==QEvent.KeyPress and e.key() in (Qt.Key_Enter,Qt.Key_Return) and (e.modifiers()&Qt.ControlModifier or ((self.mode==5 or (self.mode==0 and not self.active.members and self.active.kind!='add')) and not (e.modifiers()&Qt.ShiftModifier))):
                self.apply();return True
        return super().eventFilter(obj,e)
    def hideTyping(self):
        if self.paper.boxDrag is not None or getattr(self,"choosingInk",False):return
        if self.sideStack.currentWidget() is self.matchPanel:return
        if self.active and self.side.isVisible() and not self.inline.hasFocus() and not QApplication.activePopupWidget():
            self.inline.hide()
            if not self.blurBtn.isChecked():self.sample.hide()
    def paperClick(self,x,y):
        if self.active and self.active.cell is not None:
            current=self.active.cell
            cell=self.hit(x,y)
            if self.mode!=5:
                if (x,y) in self.report.get('cell',current):self.startTyping((x,y))
                elif cell or self.textCell(x,y) is not None:self.finishThen(lambda:self.select(x,y))
                else:self.finishThen(lambda:None)
                return
            if (x,y) in current:self.startTyping((x,y))
            elif cell:self.finishThen(lambda:self.openCell(self.hit(x,y).box) if self.hit(x,y) else None)
            else:self.finishThen(lambda:None)
            return
        if self.active and (x,y) in (self.liveFrame if self.inline.mapped() else self.active.box):
            self.startTyping((x,y));return
        switch=self.hit(x,y) if self.mode in (0,1) else None
        def reopen():
            if switch:
                b=self.hit(x,y)
                if b:self.begin(b,(x,y))
        self.finishThen(reopen)
    def begin(self,b,point=None):
        scan_preview.reset(self)
        from dataclasses import replace as dc_replace
        import typeset
        if b.kind=='text' and b.members and not b.region_lines and not b.sections and self.images:
            # A scan with an invisible, searchable prefix must never be erased
            # as ordinary PDF text. Preserve each unchanged visual line.
            hidden=[pdf.Rect(s['bbox']) for g in self.page.get_text('dict',flags=0,clip=b.box+(-2,-2,2,2))['blocks']
                    for line in g.get('lines',[]) for s in line['spans'] if not s.get('alpha',255)]
            if any(a.intersects(b.box) for a in hidden):
                parts=[next((l for l in self.lines if l.box==r),None) for _,_,r in b.members]
                if all(parts):
                    parts=[dc_replace(l,kind='ocr') if any(a.intersects(l.box) for a in hidden) else l for l in parts]
                    b=dc_replace(region_edit.group(parts),kind='ocr')
        if b.kind=='text' and not b.members and b.source.startswith('PaperScan:'):
            b=dc_replace(b,kind='ocr')
        if b.kind=='ocr' and b.members and not b.region_lines and b.cell is None and self.ocr:
            lines=[next((l for l in self.ocr if l.box==r),None) for _,_,r in b.members]
            if all(lines):b=region_edit.group(lines)
        if b.kind=='ocr' and b.cell is None and self.mode in (0,1,2) and abs(b.angle)<1.8:
            if self.cellRects is None:self.cellRects=cells.locate(self.page)
            hit=next((c for c in self.cellRects if c.contains(b.box)),None)
            if hit is not None and not any(cells.inside(hit,l) for l in self.lines):
                source=self.ocr if point is not None and self.ocr else b.region_lines or (b,)
                if any(cells.inside(hit,l) for l in source):
                    try:b=cells.block_at(hit,source)
                    except ValueError:pass
        if point is not None and b.kind=='text' and b.cell is None:
            cell=self.textCell(*point)
            if cell is not None and cells.inside(cell,b):
                try:b=cells.block_at(cell,self.lines)
                except ValueError:pass  # crossing a border is not a reliable cell hit
        self.restoreRedo=False
        self.draftReady=False
        self.closeFind()
        self.paper.unsetCursor()
        self.gesture.edge=None
        self.request+=1;self.patches={};self.report={};self.pending=''
        if (b.kind=='ocr' and not b.region_lines and not b.members and b.cell is None
                and b.text.strip() and abs(b.angle)<1.8):
            b=dc_replace(b,region_lines=(b,))
        self.layoutBlocked=False
        self.scanMatch=scan_match.Collection()
        self._origBox=pdf.Rect(b.box);self._boxResized=self.autoExpanded=False
        self.liveFrame=pdf.Rect(b.cell or b.box);self.inline.setRows([])
        self.inline.composing=False;self.inline.preedit='';self.inline.dragging=False
        self.inkRecords=ink_session.active_records(self.page,self.inkStates.get(id(self.raw),())) if b.kind=='ocr' else ()
        source=self.page
        copy=None
        try:
            overlays=[r for r in self.inkRecords if r.original and any(b.box.intersects(line.box) for line in r.original)]
            if overlays:
                copy=pdf.open(stream=self.raw,filetype='pdf')
                source=copy[self.index]
                for r in overlays:r.remove(source)
            self.scanMatch.records=self.inkRecords
            b=self.scanMatch.fit(source,b)
            self.originalRows=paper_text.positions(source,b) if b.text and b.cell is None and abs(b.angle)<1.8 else []
        finally:
            if copy:copy.close()
        if b.kind=='ocr' and b.cell is not None and b.text.strip():
            self.originalRows=paper_text.positions(self.page,b)
        if b.kind=='text' and b.cell is not None:
            self.originalRows=paper_text.preview_rows(self.page,b.cell,b.text,len(b.areas))
        try:self.activeResource=faces.original_codes(self.page,b) if b.kind=='text' else None
        except Exception:self.activeResource=None
        self.active=dc_replace(b,box=pdf.Rect(b.box))
        try:
            safe,_=typeset.space(self.page,self.active)
            self._freeRight=max(self.active.box.x1,safe.x1)
        except Exception:
            self._freeRight=self.active.box.x1
        self.activeQtFont=faces.extract_qt_font(self.page,self.active) if self.active.kind=='text' else None
        self.previewPic=self.base
        self.makeEditBackdrop()
        self.sideStack.setCurrentIndex(1)
        self.side.setVisible(self.mode==5 or not self.focusBtn.isChecked());self.controls()
        self.kind.setText('编辑单元格' if b.cell is not None else {'add':'添加文字','text':'编辑原文','ocr':'图中文字'}[b.kind])
        if b.kind=='ocr':
            tilt_note=f'倾斜 {b.angle:+.1f}°  ·  ' if abs(getattr(b,'angle',0.))>=1.8 else ''
            self.hint.setText(f'{tilt_note}字形估计  {b.family}  ·  请校对识别结果。' if b.score else '未读到文字。可手动输入并检查背景。')
        else:
            self.hint.setText(match_note(b))
        if b.members:
            self.kind.setText('扫描段落' if b.kind=='ocr' else '编辑段落')
            self.hint.setText(f'识别到 {len(b.members)} 行 · {b.family}　回车换行，Ctrl+Enter 应用。')
            if b.region_lines:self.hint.setText('规则扫描段落可自动换行，优先保留原字迹。Shift+Enter 手动换行。' if b.kind=='ocr' else '保留换行，只更新改过的行。增删换行将重新排版。')
        self.syncing=True;self.sample.hide()
        try:
            for editor in (self.box,self.inline):text_format.initialize(editor,b)
        finally:self.syncing=False
        self.color=b.color
        self.initialStyles=text_format.styles(self.box)
        self.lastSurface=self.inline
        self.family.setCurrentText(b.family)
        self.fontSize.setValue(b.size);self.setColor(b.color)
        self.alignment.setCurrentIndex(0);self.flow.setCurrentIndex(0);self.bg.setCurrentIndex(0)
        with QSignalBlocker(self.angleSpin),QSignalBlocker(self.blendCheck):
            self.angleSpin.setValue(float(getattr(b,'angle',0.)))
            self.blendCheck.setChecked(False)
        self.flow.setVisible(b.cell is None);self.flowTitle.setVisible(b.cell is None)
        self.cellFit.setText('格内自动排版');self.cellFit.setVisible(b.cell is not None)
        self.flow.view().setRowHidden(5,True)
        self.flow.view().setRowHidden(4,b.kind!='text' or bool(b.region_lines))
        self.proof.setText('查看排版' if b.kind=='ocr' or b.region_lines else '排版方案')
        if b.cell is not None:
            if b.kind=='ocr':
                self.kind.setText('扫描单元格')
                self.hint.setText('保留原表格线，格内自动换行，放不下时缩小字号。Tab 换格。')
            else:self.hint.setText('格内自动换行，Tab 换格。空间不足时可在「排版方案」借用相邻行高。')
        self.bg.setVisible(b.kind=='ocr');self.bgLabel.setVisible(b.kind=='ocr')
        self.ocrTuneRow.setVisible(b.kind=='ocr' and b.cell is None)
        self.status.setText('Tab 换格，回车应用，Esc 取消。' if b.cell else '直接输入，切换工具或页面时自动应用。Esc 取消。')
        if b.members or (b.kind=='add' and b.cell is None) or self.mode==1:
            self.status.setText('可跨行选择和输入。回车换行，Ctrl+Enter 应用，Esc 取消。')
        if b.cell is None and abs(b.angle)<1.8:
            self.status.setText('拖绿色手柄或虚线移动，拖白色方块调大小。Ctrl+Enter 应用，Esc 取消。')
        self.inline.setRows(self.originalRows)
        self.updateFormatButtons()
        self.matchButton.setVisible(bool(self.scanMatch.primary))
        span,record=ink_session.recall(self.inkRecords,self.originalRows)
        self.priorInk=span or self.scanMatch.prior_range(self.page,b,self.originalRows)
        self.canTune=bool(self.scanMatch.primary or self.priorInk or
                          (b.kind=='ocr' and self.originalRows and b.cell is None and abs(b.angle)<1.8))
        self.blurBtn.setVisible(self.canTune)
        self.blurBtn.setChecked(False)
        self.scanMatch.selection=span if record and any(record.settings) else None
        self.setInkTuning(record.settings if record else ink_session.ZERO,refresh=False)
        self.queue();self.paper.update()
        self.startTyping(point)
        if point is None and b.text:self.inline.moveCursor(QTextCursor.End)
        self.draftReady=True
        self.draftBack=[];self.draftForward=[]
        self.draftNow=self.draftState()
        self.syncHistoryButtons()
        QTimer.singleShot(0,self.reveal)
    def wheelEvent(self,e):
        if e.modifiers() & Qt.ControlModifier:
            vp_pos=self.scroll.viewport().mapFrom(self,e.position().toPoint())
            anchor=vp_pos if self.scroll.viewport().rect().contains(vp_pos) else None
            self.scale(1.125 if e.angleDelta().y()>0 else 1/1.125,anchor=anchor)
            e.accept()
        else:super().wheelEvent(e)
    def reveal(self):
        if self.active:
            if self.inline.isVisible() and self.active.members:
                self.growEditor();return
            r=self.active.cell or self.active.box
            self.scroll.ensureVisible(int((r.x0+r.width*.5)*self.z)+24,int(r.y0*self.z)+22,
                                      min(int(r.width*self.z*.51)+20,self.scroll.viewport().width()//2-8),70)
    def setColor(self,c):
        self.color=int(c);self.col.setText(f'#{self.color:06X}')
        self.col.setStyleSheet(f'border-bottom:4px solid #{self.color:06x}')
        if self.active and self.inline.isVisible():self.styleInline()
    def patchKey(self):
        return self.request,self.bg.currentText()
    def keepLines(self):
        return region_edit.keeps_lines(self.active,self.box.toPlainText(),self.flow.currentText(),
                                       self._boxResized and not self.expandedScan(),self.alignment.currentIndex(),self.angleSpin.value())
    def getPatch(self,nextAction):
        if self.scanLayout is not None:return True
        if self.retuning():return True
        if self.active.kind!='ocr' or self.bg.currentText() not in ('智能修复','AI 笔画','AI 整框','AI 精细'):return True
        key=self.patchKey()
        target=self.sourceBlock()
        if self.keepLines():
            # Reuse a clean background per original line. Never run LaMa on the GUI thread.
            changes=region_edit.changes(self.active,self.box.toPlainText(),self.family.currentText(),
                    self.fontSize.value(),*(self.inkPreview or (self.color,text_format.styles(self.box))),self.blendCheck.isChecked())
            for i,old,new,style,face,pt,ink,original in changes:
                if old.source.startswith("PaperScan:") and region_edit.scan_suffix.eligible(old,new,style,face,pt,ink,self.flow.currentText(),
                                                   self.blendCheck.isChecked()):continue
                if region_edit.line_tail.eligible(old,new,style,face,pt,ink,self.flow.currentText(),
                                                  self.blendCheck.isChecked()) is not None:continue
                if old.kind!='ocr' or key+(i,) in self.patches:continue
                if original and key[1]=='智能修复' and region_edit.dot_box(self.page,old,new) is not None:continue
                key=key+(i,);target=old
                break
            else:return True
        if key in self.patches:return True
        if nextAction:self.pending=nextAction
        if not self.job:
            self.job=Inpaint(key,restore.prepare(self.page,target,self.bg.currentText()))
            self.job.ready.connect(self.gotPatch);self.job.start()
            self.shimmerPhase=0;self.shimmerTimer.start()
        self.info.setText('本地修复中，可继续输入…' if not self.pending else '正在修复背景，完成后应用…')
        self.status.setText('本地修复中，首次使用可能需十几秒。Esc 取消。')
        self.applyBtn.setEnabled(not self.pending)
        return False
    def gotPatch(self,key,patch,error):
        self.job.wait();self.job=None;self.shimmerTimer.stop()
        if getattr(self,'closeAfterJob',False):
            self.closeAfterJob=False
            self.pending=''
            QTimer.singleShot(0,self.close)
        if not self.active:return
        if key[:2]!=self.patchKey():
            self.preview();return
        if error:
            self.pending=''
            self.bg.setCurrentText('快速修补')
            self.status.setText('AI 修复失败，已切换快速修补。请确认预览后再应用。')
            self.status.setToolTip(error)
            return
        self.patches[key]=patch
        if self.active.region_lines and not self.getPatch(self.pending):return
        self.makeEditBackdrop()
        action=self.pending;self.pending=''
        self.status.setText(patch[1]+'已完成。按住右侧按钮可对比原稿。')
        self.timer.stop()
        if action=='switch':
            fn=self.nextAction;self.nextAction=None
            if self.apply() and fn:fn()
        elif action=='save':self.saveAs()
        elif action=='apply':self.apply()
        else:self.preview()
    def inkHint(self):
        if self.currentInk() and any(self.scanMatch.tuning):return '已载入上次微调，可继续调整或恢复自动。'
        if self.priorInk:return '选字后拖动，未选时调整上次补字。'
        if self.active.cell is not None:return '输入或替换文字后拖动滑块。'
        return '选中文字后拖动滑块，或先输入新字。'

    def showInkControls(self,opened):
        self.inkBar.setVisible(opened)
        if opened and self.unchanged():self.info.setText(self.inkHint())
        self.info.setMaximumHeight(50 if opened else 16777215)
        self.hint.setVisible(not opened)
        self.fitInspector()
        if self.active and hasattr(self,'liveCrop'):self.showSample()
        self.ocrTuneRow.setVisible(bool(not opened and self.active and
                                      self.active.kind=='ocr' and self.active.cell is None))

    def setInkTuning(self,values,refresh=True):
        if not self.active or not self.scanMatch:return
        if not isinstance(values,(list,tuple)) or len(values)!=3 or not all(type(v)==int for v in values):
            values=(0,0,0)
        for knob,v in zip(self.inkSliders,values):
            with QSignalBlocker(knob):knob.setValue(v)
        self.inkChanged(refresh=refresh)

    def inkChanged(self,*_,refresh=True):
        if not self.active or not self.scanMatch:return
        values=tuple(k.value() for k in self.inkSliders)
        for i,(v,out) in enumerate(zip(values,self.inkValues)):
            out.setText(f'{v:+d}' if i!=2 and v else (f'{100+v}%' if i==2 else '0'))
        self.autoInk.setEnabled(any(values))
        self.blurBtn.setText('模糊度 / 粗细' if not any(values) else '模糊度 / 粗细 ✓')
        self.scanMatch.tuning=values
        if not any(values) and not self.currentInk():self.scanMatch.selection=None
        if refresh:
            if (any(values) or self.currentInk()) and self.active.text==self.box.toPlainText() and self.active.cell is None:
                cursor=self.selectionEditor().textCursor()
                if cursor.hasSelection():
                    self.scanMatch.selection=(cursor.selectionStart(),cursor.selectionEnd())
                elif not self.scanMatch.selection:self.scanMatch.selection=self.priorInk
            self.pending=''
            self.queue()
            if self.timer.remainingTime()>38:self.timer.start(38)

    def queue(self,*_):
        if self.active:
            if getattr(self,"canTune",False):
                enabled=(self.family.currentText()==self.active.family and self.color==self.active.color
                         and not self.alignment.currentIndex() and abs(self.angleSpin.value())<1.8
                         and abs(self.fontSize.value()-self.active.size)<.051
                         and not self.blendCheck.isChecked() and (not self._boxResized or self.expandedScan()))
                self.matchButton.setEnabled(bool(enabled))
                self.matchButton.setToolTip('点击比较新增字的字体' if enabled else '请先恢复原字号、字体、颜色、角度和对齐，关闭整行质感融合。')
                self.blurBtn.setEnabled(bool(enabled))
                self.blurBtn.setToolTip('选中文字微调清晰度、笔画粗细和字面大小' if enabled else self.matchButton.toolTip())
                if not enabled:self.blurBtn.setChecked(False)
                if self.sideStack.currentWidget() is self.matchPanel:
                    if enabled:self.matchPanel.refresh()
                    else:self.sideStack.setCurrentWidget(self.editPanel)
            if self.scanMatch.selection and self.active.text!=self.box.toPlainText():
                if self.currentInk():self.setInkTuning(ink_session.ZERO,refresh=False)
                self.scanMatch.selection=None
            self.captureDraft()
            self.scanDraft=None
            self.scanLayout=None
            self.layoutBlocked=False
            if self.journal:self.journal.schedule()
            if self.sender() in (self.alignment,self.bg,self.inline,self.box,self.fontSize,self.family,self.flow,self.angleSpin,self.blendCheck):
                self.pending=''
            if self.unchanged():
                self.liveFrame=pdf.Rect(self.active.cell or self.active.box)
                self.inline.setRows(self.originalRows);self.pic=self.previewPic=self.base
            elif (layout:=scan_paragraph.prepare(self)) is not None:
                self.scanLayout=layout
                if not layout.error:layout.draft(self)
            elif scan_preview.prepare(self):pass
            elif paper_text.trailing_line(self):pass
            elif (self.active.region_lines or self.active.cell is not None) and (not self._boxResized or self.expandedScan()) and self.inline.mapped():
                # Hold the last exact preview until the updated PDF is rendered.
                pass
            elif not (self.inline.mapped() and (self.active.kind=='text' or
                      (self.active.kind=='ocr' and self.patchKey() in self.patches))
                      and self.box.document().characterCount()<1600 and self.pic is self.previewPic):
                self.inline.setRows([])
            if self.inline.isVisible():
                self.styleInline()
                self.growEditor()
            self.report={}
            delay=40 if self.active.region_lines or self.active.kind=='text' or self.patchKey() in self.patches else 180
            if self.box.document().characterCount()>=1600:delay=450
            if self.active.region_lines and self.box.toPlainText().endswith(' '):delay=0
            # Under continuous typing do not postpone the preview indefinitely.
            if self.scanDraft:self.timer.start(135)
            elif not self.timer.isActive() or self.timer.remainingTime()>delay or delay>=450:self.timer.start(delay)
            self.applyBtn.setEnabled(True)
            if not self.inkBar.isVisible():self.info.setText('正在计算排版…')
            self.glyphFinder.update()
    def sourceBlock(self):
        if self._boxResized and self.active.kind!='add':
            from dataclasses import replace
            return replace(self.active,box=pdf.Rect(self._origBox))
        return self.active
    def args(self):
        key=self.patchKey()
        patch=self.patches.get(key)
        if self.active.kind=='ocr' and self.keepLines():
            patch={k[2]:v for k,v in self.patches.items() if len(k)==3 and k[:2]==key}
        return (self.sourceBlock(),self.box.toPlainText(),self.family.currentText(),self.fontSize.value(),self.color,self.flow.currentText(),self.bg.currentText(),patch)
    def editExtras(self):
        extra={'custom_box':bool(self._boxResized and not self.autoExpanded and not self.expandedScan())}
        if self.scanLayout is not None:extra['scan_layout']=self.scanLayout
        extra['allow_continuation']=self.flow.currentText()=='自动续页'
        if extra['custom_box']:extra['target_box']=pdf.Rect(self.active.box)
        if (self.active.kind=='ocr' and self.scanMatch.samples and not extra['custom_box']
                and self.inkPreview is None
                and not self.alignment.currentIndex() and not self.blendCheck.isChecked()
                and self.family.currentText()==self.active.family and self.color==self.active.color
                and abs(self.angleSpin.value())<1.8):
            extra['scan_match']=self.scanMatch
        if self.active and self.active.kind=='ocr' and self.active.cell is None:
            extra.update({'angle':self.angleSpin.value(),'blend':self.blendCheck.isChecked()})
        return extra
    def preview(self):
        if not self.active:return
        self.layoutBlocked=False
        if self.unchanged() and self.inkPreview is None:
            self.pic=self.previewPic=self.base
            self.showSample()
            self.info.setText(self.inkHint() if self.blurBtn.isChecked() or any(self.scanMatch.tuning) else '尚未修改。可在纸面或右侧输入。')
            self.applyBtn.setEnabled(True);self.paper.update()
            return
        try:
            if not self.getPatch(''):return
            self.report={}
            self.scanDraft=None
            if self.retuning():
                with pdf.open(stream=self.raw,filetype='pdf') as d:
                    ink_session.tune(d[self.index],self.scanMatch,self.originalRows,self.currentInk(),self.active)
                    self.previewPic=pix(d[self.index],self.z*max(1,self.devicePixelRatioF()))
                self.inline.setRows(self.originalRows)
                self.pic=self.base if self.compare else self.previewPic
                self.showSample()
                self.info.setText('正在微调所选字迹，保持原有字距。')
                self.applyBtn.setEnabled(True);self.paper.update()
                return
            # The session tracks original PDF stream IDs. insert_pdf renumbers them.
            full=bool(self.inkRecords and self.active.kind=='ocr' and any(
                r.source.startswith('PaperScan:') for r in self.active.region_lines or (self.active,)))
            page_index=self.index if full else 0
            with (pdf.open(stream=self.raw,filetype='pdf') if full else scan_preview.sheet(self)) as d:
                self.inline.setRows([])
                args=list(self.args())
                ink_styles=text_format.styles(self.box)
                if self.inkPreview is not None:args[4],ink_styles=self.inkPreview
                sz,n=edit(d,page_index,*args,report=self.report,styles=ink_styles,alignment=(None,'left','center','right')[self.alignment.currentIndex()],**self.editExtras())
                p=d[page_index]
                self.previewPic=pix(p,self.z*max(1,self.devicePixelRatioF()))
                if not n and abs(self.active.angle)<1.8:
                    frame=self.report.get('box',self.active.box)
                    if self.report.get('visual_rows'):
                        rows=self.report['visual_rows']
                    elif self.report.get('preserved_members'):
                        from dataclasses import replace
                        b=replace(self.active,box=frame,text=self.box.toPlainText(),members=self.report['preserved_members'])
                        rows=paper_text.positions(p,b,self.report.get('tail_rows'))
                    else:
                        rows=paper_text.preview_rows(p,frame,self.box.toPlainText(),self.report.get('rows'))
                        if not rows and self.active.kind=='ocr' and self.report.get('rows')==1:
                            row=paper_text.scan_row(p,self.active,self.box.toPlainText(),frame)
                            if row:rows=[row]
                    if rows:
                        self.liveFrame=pdf.Rect(self.report.get("cell",self.active.cell or frame))
                        if self.expandedScan():self.liveFrame|=self.active.box
                        self.inline.setRows(rows)
                        if self.inline.isVisible() and self.active.kind=='ocr':self.styleInline()
                        else:self.placeOnSheet()
                        self.growEditor()
            if not self.inline.mapped() and self.inline.isVisible():
                self.styleInline();self.growEditor()
            self.showSample(self.report.get('box'))
            note=self.report.get('repair') or self.report.get('reason','原框')
            if self.report.get('reused') or self.report.get('synthesized'):
                note=f"原字形 {self.report.get('reused',0)} 字 · 融合补字 {self.report.get('synthesized',0)} 字"
            if self.report.get('shifted'):note+=f" · 已下移 {len(self.report['shifted'])} 段"
            show=f'{note}  ·  {sz:.1f} pt'
            if self.active.cell is not None and sz<self.fontSize.value()-.1 and self.active.kind!='ocr':
                show=f'已缩至 {sz:.1f} pt · 点「排版方案」试借相邻行高'
            if self.active.cell is not None:
                if self.active.kind=='ocr':
                    show=f'格内 {self.report.get("rows",1)} 行 · {sz:.1f} pt' + (' · 已缩小字号' if sz<self.fontSize.value()-.1 else '')
                self.cellFit.setText('格内自动排版' if self.flow.currentIndex()==0 else self.flow.currentText())
            if self.active.kind=='text' and self.active.cell is None and self.report.get('font'):show+='  ·  '+self.report['font']
            if n:show=f'增加 {n} 页续文  ·  {sz:.1f} pt'
            if (any(self.scanMatch.tuning) and self.blurBtn.isEnabled() and
                    not (self.report.get('reused') or self.report.get('synthesized'))):
                show='未匹配到补字。应用后可重新选字微调。'
            self.info.setText(show if self.box.toPlainText().strip() else f'{note}  ·  清除选区文字')
            self.pic=self.base if self.compare else self.previewPic
            self.applyBtn.setEnabled(True)
        except Exception as e:
            self.scanDraft=None
            self.layoutBlocked=True
            if self.active.kind!='ocr' and not self.active.region_lines:
                self.status.setText('空间不足时可点右侧「排版方案」，比较可行的排版方式。')
            # A failed layout leaves the draft intact and the handles accessible.
            if self.active.kind=='ocr' and self.active.cell is not None:
                self.status.setText('请缩短内容或调小字号，扫描表格的边框保持不变。')
            elif self.active.kind=='ocr' and self.active.cell is None:
                self.status.setText('草稿仍可编辑。可改选「适应原框」或「自动续页」，不会覆盖下方原文。')
            self.inline.setRows([])
            if self.inline.isVisible():
                self.styleInline()
                if not self.inline.mapped():
                    self.inline.setGeometry(qr(self.active.cell or self.active.box,self.z).toAlignedRect())
                    self.inline.ensureCursorVisible()
            self.sample.hide();self.pic=self.base;self.previewPic=self.base
            self.info.setText(('草稿未应用 · ' if self.active.kind=='ocr' else '')+str(e)[:95])
            self.applyBtn.setEnabled(False)
        self.paper.update()
    def showOriginal(self,show):
        if show:self.inline.hide()
        self.compare=show
        self.pic=self.base if show else getattr(self,'previewPic',self.base);self.paper.update()
    def cancel(self):
        if self.pickingColor:
            self.stopColorPick();self.status.setText('已取消吸色。');return
        if self.gesture.start:
            self.gesture.abort();self.status.setText('已取消拖动。');return
        self.gesture.abort()
        if not self.active:return
        self.closeFind()
        self._eraseMode=False;self.shimmerTimer.stop()
        self.blurBtn.setChecked(False)
        self.glyphFinder.stop()
        self.scanMatch=None
        scan_preview.reset(self)
        self.inline.setRows([]);self.originalRows=[];self.activeResource=None
        self.editBackdrop=None;self.activeQtFont=None;self._boxResized=False;self._origBox=None
        self.paper.boxDrag=None;self.paper.boxHover=None;self.paper.dragPic=None
        self.request+=1;self.patches={};self.report={};self.pending='';self.closeAfterJob=False
        self.nextAction=None;self.inline.hide();self.timer.stop();self.active=None
        self.sideStack.setCurrentIndex(0)
        self.compare=False;self.pic=self.previewPic=self.base
        self.controls();self.setMode(self.mode);self.paper.update();self.setFocus()
        if self.journal:self.journal.schedule()
    def currentInk(self):
        if not self.scanMatch or not self.scanMatch.selection:return None
        return ink_session.recall(self.inkRecords,self.originalRows,self.scanMatch.selection)[1]
    def retuning(self):
        old=self.currentInk()
        return (self.active.kind=='ocr' and self.scanMatch.selection
                and self.scanMatch.tuning!=(old.settings if old else ink_session.ZERO)
                and self.blurBtn.isEnabled() and self.active.text==self.box.toPlainText()
                and self.bg.currentIndex()==0 and self.inkPreview is None
                and text_format.styles(self.box)==self.initialStyles)
    def unchanged(self):
        if self.retuning():return False
        if getattr(self,'_eraseMode',False):return False
        ocr_changed=(self.active.kind=='ocr' and self.active.cell is None and (abs(self.angleSpin.value()-getattr(self.active,'angle',0.))>=0.05 or self.blendCheck.isChecked()))
        return (not ocr_changed and (not getattr(self,'_boxResized',False) or self.expandedScan()) and ((self.active.kind=='add' and not self.box.toPlainText().strip()) or (self.active.kind!='add' and self.box.toPlainText()==self.active.text and self.family.currentText()==self.active.family and abs(self.fontSize.value()-self.active.size)<.051 and self.color==self.active.color and self.bg.currentIndex()==0 and self.alignment.currentIndex()==0 and text_format.styles(self.box)==self.initialStyles)))
    def switchOnError(self,err):
        """Prompt user cleanly when switching away from an edit that cannot be applied."""
        box=QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle('当前修改尚未保存')
        box.setText(f'当前修改暂无法自动应用：\n{str(err)[:260]}\n\n你可以放弃当前修改并切换，或留在当前文本框继续修改。')
        discard=box.addButton('放弃修改并切换',QMessageBox.DestructiveRole)
        stay=box.addButton('继续编辑',QMessageBox.AcceptRole)
        box.setDefaultButton(stay)
        box.exec()
        if box.clickedButton() is discard:
            self.cancel()
            return True
        return False
    def apply(self,action='apply'):
        if not self.active:return False
        if self.unchanged():
            self.cancel();return True
        try:
            if not self.getPatch(action):return False
            records=self.inkStates.get(id(self.raw),())
            with pdf.open(stream=self.raw,filetype='pdf') as d:
                if hasattr(self.doc,'_paper_glyphs'):
                    d._paper_glyphs=self.doc._paper_glyphs.copy()
                if self.retuning():
                    old=self.currentInk()
                    entry=ink_session.tune(d[self.index],self.scanMatch,self.originalRows,old,self.active)
                    records=tuple(r for r in records if r is not old)+((entry,) if entry else ())
                    n=0
                else:
                    self.scanMatch.captures=[]
                    sz,n=edit(d,self.index,*self.args(),styles=text_format.styles(self.box),alignment=(None,'left','center','right')[self.alignment.currentIndex()],**self.editExtras())
                    if self.inkRecords:
                        changed_page=d[self.index]
                        contents=set(changed_page.get_contents())
                        invalid={id(r) for r in self.inkRecords if not r.valid(changed_page,contents)}
                        records=tuple(r for r in records if id(r) not in invalid)
                    records+=tuple(self.scanMatch.captures)
                raw=d.tobytes()
            self.cancel();self.commit(raw,ink=records)
            msg='已应用修改，按 Ctrl + S 另存。' if not n else f'已插入 {n} 页续文，请检查下一页。'
            self.status.setText(msg);self.toastMsg('已应用修改' if not n else f'已插入 {n} 页续文')
            return True
        except Exception as e:
            if action=='switch':return self.switchOnError(e)
            self.warn(e);return False
    def commit(self,raw,destination=None,ink=None):
        if ink is None:ink=() if raw is self.openedRaw else self.inkStates.get(id(self.raw),())
        self.inkStates[id(raw)]=ink
        self.pageCache.clear()
        pos=self.scroll.verticalScrollBar().value()
        self.back.append((self.raw,self.index));self.forward.clear()
        while len(self.back)>1 and (len(self.back)>25 or sum(len(a[0]) for a in self.back)>350000000):self.back.pop(0)
        live={id(a[0]) for a in self.back}|{id(raw)}
        self.inkStates={k:v for k,v in self.inkStates.items() if k in live}
        self.reset(raw,self.index if destination is None else destination);self.scroll.verticalScrollBar().setValue(pos if destination is None else 0)
    def restoreOriginal(self):
        if self.busy or self.openedRaw is None:return
        if self.pickingColor:self.stopColorPick()
        self.gesture.abort()
        draft=None
        if self.active:
            if not self.unchanged():
                draft=(self.sourceBlock(),self.draftState(),self.mode)
            self.cancel()
        if self.raw is self.openedRaw and draft is None:return
        with pdf.open(stream=self.openedRaw,filetype='pdf') as d:
            self.commit(self.openedRaw,min(self.index,len(d)-1))
        if draft:self.back[-1]=(*self.back[-1],draft)
        self.toastMsg('已恢复到打开时的版本，Ctrl+Z 可撤销')
    def draftState(self):
        cur=self.selectionEditor().textCursor()
        return (self.box.toPlainText(),text_format.styles(self.box),tuple(self.active.box),
                self._boxResized,self.autoExpanded,self.family.currentText(),self.fontSize.value(),
                self.color,self.flow.currentIndex(),self.alignment.currentIndex(),self.bg.currentIndex(),
                self.angleSpin.value(),self.blendCheck.isChecked(),self.scanMatch.choice,self.scanMatch.tuning,self.scanMatch.selection,cur.anchor(),cur.position())
    def captureDraft(self):
        if not getattr(self,'draftReady',False) or not self.active or self.syncing or self.paper.boxDrag:return
        if any(k.isSliderDown() for k in self.inkSliders):return
        new=self.draftState()
        if new[:-2]!=self.draftNow[:-2]:
            if self.restoreRedo:
                self.restoreRedo=False;self.forward.clear()
            self.draftBack.append(self.draftNow)
            del self.draftBack[:-100]
            self.draftForward.clear()
        self.draftNow=new
        self.syncHistoryButtons()
    def restoreDraft(self,state):
        from dataclasses import replace
        self.draftReady=False;self.syncing=True;self.timer.stop()
        text,styles,rect,resized,auto,family,pt,ink,flow,align,bg,angle,blend,choice,tuning,selection,anchor,pos=state
        self.scanMatch.choice=choice
        self.scanMatch.selection=selection
        self.setInkTuning(tuning,refresh=False)
        focus=self.selectionEditor()
        try:
            self.active.box=pdf.Rect(rect);self._boxResized=resized;self.autoExpanded=auto
            self.inline.setRows([]);self.liveFrame=pdf.Rect(rect)
            self.family.setCurrentText(family);self.fontSize.setValue(pt);self.setColor(ink)
            self.flow.setCurrentIndex(flow);self.alignment.setCurrentIndex(align);self.bg.setCurrentIndex(bg)
            self.angleSpin.setValue(angle);self.blendCheck.setChecked(blend)
            for widget in (self.inline,self.box):
                text_format.initialize(widget,replace(self.active,text=text,styles=styles))
                cur=widget.textCursor();cur.setPosition(anchor);cur.setPosition(pos,QTextCursor.KeepAnchor)
                widget.setTextCursor(cur)
        finally:
            self.syncing=False;self.draftReady=True
        self.draftNow=state;self.lastSurface=focus
        if focus is self.inline:focus.show()
        focus.setFocus();self.queue();self.timer.stop();self.preview();self.updateFormatButtons();self.syncHistoryButtons()
    def undoEdit(self,d):
        if self.active:
            self.captureDraft()
            src,dst=(self.draftBack,self.draftForward) if d<0 else (self.draftForward,self.draftBack)
            if src:
                dst.append(self.draftNow)
                self.restoreDraft(src.pop());return
            if d>0 and self.restoreRedo and self.forward:
                draft=(self.sourceBlock(),self.draftState(),self.mode)
                self.cancel();self.history(1)
                self.back[-1]=(*self.back[-1],draft)
                return
            if not self.unchanged() or not (self.back if d<0 else self.forward):return
            self.cancel()
        self.history(d)
    def history(self,d):
        source,target=(self.back,self.forward) if d<0 else (self.forward,self.back)
        if self.active or self.busy or not source:return
        self.pageCache.clear()
        raw,i,*draft=source.pop()
        target.append((self.raw,self.index))
        self.reset(raw,i)
        if draft:
            block,state,mode=draft[0]
            self.setMode(mode);self.begin(block)
            self.draftBack.append(self.draftNow)
            self.restoreDraft(state)
            self.restoreRedo=True
        self.status.setText('已撤销一次修改。' if d<0 else '已重做一次修改。')
        self.toastMsg('已撤销' if d<0 else '已重做',1400)
    def saveAs(self):
        if self.busy or (self.active and not self.apply('save')):return
        directory=getattr(self,'lastDirectory',self.src.parent)
        filters={'PNG 图片 (*.png)':'.png','JPEG 图片 (*.jpg *.jpeg)':'.jpg','WebP 图片 (*.webp)':'.webp','PDF 文件 (*.pdf)':'.pdf'}
        default=copy_name(self.src,directory,bool(self.imageSize))
        path,choice=QFileDialog.getSaveFileName(self,'另存图片副本' if self.imageSize else '另存 PDF 副本',
            str(directory/default),';;'.join(filters) if self.imageSize else 'PDF 文件 (*.pdf)')
        if not path:return
        ext=Path(path).suffix.lower()
        if ext not in (('.png','.jpg','.jpeg','.webp','.pdf') if self.imageSize else ('.pdf',)):
            path+=filters.get(choice,'.png') if self.imageSize else '.pdf'
            if Path(path).exists() and QMessageBox.question(self,'替换副本？','该文件已存在，确认替换？',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:
            self.status.setText('正在保存副本…')
            if self.imageSize and not path.lower().endswith('.pdf'):export_image(self.raw,self.src,path)
            else:export(self.raw,self.src,path)
            if self.journal:self.journal.clean()
            self.saved=self.raw;self.controls()
            self.lastDirectory=Path(path).resolve().parent
            name=Path(path).name[:42]
            self.status.setText('已保存副本　'+name)
            self.toastMsg('已保存副本：'+name)
        except Exception as e:self.status.setText('保存失败，修改仍在窗口中。');self.warn(e)

def installTranslations(app):
    from PySide6.QtCore import QTranslator,QLibraryInfo
    translator=QTranslator(app)
    if translator.load('qtbase_zh_CN',QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
        app.uiTranslator=translator

def run():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Northcedar.PaperEdit')
    app=QApplication(sys.argv);app.setStyle('Fusion');app.styleHints().setColorScheme(Qt.ColorScheme.Light);app.setStyleSheet(STYLE)
    app.setApplicationName('纸上 PDF 编辑器')
    installTranslations(app)
    win=Editor()
    screen=app.primaryScreen().availableGeometry()
    if screen.width()<1420 or screen.height()<950:win.showMaximized()
    else:win.show()
    try:
        base=Path(sys.executable).resolve().parents[2] if getattr(sys,'frozen',False) else ROOT
        win.journal=recovery.Journal(win,base/'recovery')
        if len(sys.argv)==1 and win.journal.offer():return app.exec()
    except Exception as e:
        win.draftLabel.setText('恢复副本不可用');win.draftLabel.setToolTip(str(e))
    win.start(sys.argv[1] if len(sys.argv)>1 else ROOT/'练习册.pdf')
    if not win.doc:win.start(ROOT/'练习册.pdf')
    QTimer.singleShot(350,local_fonts.ensure_qt_all)
    QTimer.singleShot(1200,prewarm_ocr)
    return app.exec()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        from pack_test import check
        sys.exit(check())
    sys.exit(run())



