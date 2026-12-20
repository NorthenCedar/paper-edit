import sys,os,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
(ROOT/'tmp').mkdir(exist_ok=True)
os.environ['TMP']=os.environ['TEMP']=str(ROOT/'tmp')
from PySide6.QtWidgets import *
from PySide6.QtCore import Qt,QRectF,QPointF,QSize,QThread,Signal,QTimer
from PySide6.QtGui import *
from engine import *
import restore
import paragraphs as reading
import grid_edit,gestures,text_format,document_ui,recovery,stamps,ui_polish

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
        try: self.ready.emit(recognize(*self.data),'')
        except Exception as e: self.ready.emit([],str(e))

class Inpaint(QThread):
    ready=Signal(object,object,str)
    def __init__(self,key,payload):
        super().__init__()
        self.key=key;self.payload=payload
    def run(self):
        try:self.ready.emit(self.key,restore.repair_data(self.payload,self.key[1]),'')
        except Exception as e:self.ready.emit(self.key,None,str(e))

class Paper(QWidget):
    def __init__(self,host):
        super().__init__();self.host=host;self.setMouseTracking(True)
        self.start=self.drag=self.hover=None
        self.dropperPos=None;self.dropperColor=None
        self.panStart=None;self.panScroll=None
    def paintEvent(self,event):
        a=QPainter(self);a.setRenderHint(QPainter.SmoothPixmapTransform)
        h=self.host
        if not hasattr(h,'pic'):return
        a.drawPixmap(self.rect(),h.pic)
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
        if h.active:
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
            elif h.inline.isVisible():mark_block(h.active,'#266b3b')
            elif h.report.get('reason') and h.report.get('reason')!='仅改动差异文字':
                a.setPen(QPen(QColor(38,107,59,135),1,Qt.DashLine))
                a.setBrush(Qt.NoBrush);a.drawRect(qr(h.report.get('box',h.active.box),h.z).adjusted(-2,-2,2,2))
        else:
            if h.mode==5:
                for cell in h.cellRects or []:mark(cell,'#46855e')
            else:
                for b in h.ocr:mark_block(b,'#237569',Qt.DashLine)
            if self.hover:mark_block(self.hover,'#078474')
            if self.drag:mark(self.drag,'#c2412c' if h.mode==7 else '#078474',Qt.DashLine)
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
        if h.picture:
            self.pictureMove(*self.point(e));return
        if h.gesture.move(*self.point(e)):return
        if h.active:return
        x,y=self.point(e)
        if self.start:
            a,b=self.start;self.drag=pdf.Rect(min(a,x),min(b,y),max(a,x),max(b,y))
        else:self.hover=h.hit(x,y)
        self.setCursor(Qt.CrossCursor if h.mode in (2,3,7) else Qt.IBeamCursor if self.hover and h.mode!=4 else Qt.PointingHandCursor)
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
        if not self.host.gesture.start:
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
        if e.button()==Qt.LeftButton and not h.busy and h.gesture.press(*self.point(e)):return
        if e.button()==Qt.LeftButton and h.active:
            h.paperClick(*self.point(e));return
        if e.button()==Qt.LeftButton and not h.active and not h.busy:
            self.start=self.point(e);self.drag=None
    def mouseReleaseEvent(self,e):
        if self.panStart is not None:
            self.panStart=self.panScroll=None
            self.setCursor(Qt.OpenHandCursor if getattr(self.host,'spacePan',False) else Qt.ArrowCursor)
            return
        if self.host.gesture.release(*self.point(e)):return
        if not self.start:return
        x,y=self.point(e);r=self.drag;start=self.start;self.start=self.drag=self.hover=None;self.update()
        if self.host.picture:
            self.host.placePicture(x,y,r if r and min(r.width,r.height)>6 else None);return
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
    def paintEvent(self,e):
        super().paintEvent(e)
        if 0<=self.destination<self.count():
            p=QPainter(self.viewport());p.setPen(QPen(QColor('#9aeba2'),2,Qt.DashLine))
            p.drawRoundedRect(self.visualItemRect(self.item(self.destination)).adjusted(1,1,-1,-1),6,6);p.end()

class Editor(document_ui.Tools,text_format.Formats,Frame,QMainWindow):
    visualReader=Reader
    def __init__(self):
        super().__init__()
        self.resize(1370,900);self.setMinimumSize(970,665);self.setWindowIcon(QIcon(brand()))
        self.setAcceptDrops(True);self.mode=0;self.z=1.25;self.active=None;self.ocr=[];self.busy=False
        self.gesture=gestures.Gestures(self);self.scanGroups=[];self.autoParagraph=True;self.cellRects=None;self.nextAction=None;self.job=None;self.request=0;self.patches={};self.pending='';self.report={}
        self.journal=None;self.pickingColor=False;self.spacePan=False;self.shimmerPhase=0;self._eraseMode=False
        self.pageCache=ui_polish.PageCache(8)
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
        lights.addStretch();lights.addWidget(label('v0.9','tag'));lights.addSpacing(4)
        rail.addWidget(controls)
        identity=Drag();ids=row(space=11);ids.setContentsMargins(4,8,0,12);identity.setLayout(ids)
        emblem=QLabel();emblem.setFixedSize(38,38)
        emblem.setPixmap(brand().scaled(76,76,Qt.KeepAspectRatio,Qt.SmoothTransformation));emblem.setScaledContents(True)
        ids.addWidget(emblem)
        names=QVBoxLayout();names.setSpacing(2);names.addWidget(label('纸上','brand'));names.addWidget(label('paper-edit · desk','subtitle'));ids.addLayout(names);ids.addStretch()
        rail.addWidget(identity)
        rail.addWidget(label('  编辑工具'))
        rail.addSpacing(4);self.modes=[]
        for i,(t,key,tip) in enumerate([('改文字','text','点击文字直接输入  ·  快捷键 1'),('改段落','paragraph','合并相邻的同格式文字行  ·  快捷键 2'),
                ('框选改字','box','拖框识别图中文字、手写体或倾斜字  ·  快捷键 3'),('加文字','add','拖出一个文本框  ·  快捷键 4'),('换图','image','点击原图或拖框替换  ·  快捷键 5'),('改表格','grid','拖动内部分隔线调整行高或列宽  ·  快捷键 6'),('移动对象','move','拖动文字块和图片，拖动图片四角等比缩放  ·  快捷键 7'),('擦除区域','eraser','拖框无痕擦除水印、污点、日期或文字  ·  快捷键 8')]):
            b=decorate(btn('  '+t,lambda j=i:self.changeMode(j),'mode',tip),key,'#e0e9e1')
            b.setCheckable(True);self.modes.append(b);rail.addWidget(b)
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
        lamp=label('●');lamp.setStyleSheet('color:#79d37c;font-size:17px')
        self.shortcutBtn=decorate(btn(' 快捷键',self.help,'mode','查看全部快捷键与使用技巧  ·  F1 / Ctrl+/'),'help','#d6dfd6')
        self.shortcutBtn.setStyleSheet('QPushButton#mode{padding:4px 8px;font-size:12px;color:#deebdf;border:1px solid rgba(255,255,255,32);border-radius:7px} QPushButton#mode:hover{background:rgba(236,244,236,36)}')
        rail.addLayout(row(lamp,self.state,None,self.shortcutBtn))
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
        top.addWidget(label('编辑文档','title'));top.addSpacing(5);top.addWidget(self.title,1)
        self.buildDocumentTools(top,v,btn,decorate)
        top.addWidget(self.op);top.addWidget(self.recentBtn);top.addWidget(self.save)
        tools=bar(48,'toolbar')
        self.undo=decorate(btn(' 撤销',lambda:self.undoEdit(-1),tip='Ctrl+Z'),'undo')
        self.redo=decorate(btn(' 重做',lambda:self.undoEdit(1),tip='Ctrl+Y'),'redo')
        self.zoom=btn('125%',self.zoomMenu,tip='点击选择缩放比例')
        self.zoom.setMinimumWidth(52);self.zoom.setStyleSheet('font:13px Consolas;color:#474b44;padding:4px 6px')
        tools.addWidget(self.undo);tools.addWidget(self.redo)
        self.autoBtn=btn('自动分段',self.toggleAuto,'border','点击切换自动识别段落或只改一行')
        self.autoBtn.setCheckable(True);self.autoBtn.setChecked(True)
        self.focusBtn=btn('只看纸面',self.togglePanel,'border','折叠右侧编辑栏，继续在纸面输入')
        self.focusBtn.setCheckable(True)
        tools.addWidget(self.autoBtn);tools.addWidget(self.focusBtn)
        self.formatBar=QWidget()
        fmt=row(space=3);self.formatBar.setLayout(fmt)
        self.boldBtn=btn('加粗',lambda:self.applyStyle('bold'),'border','选区加粗 · Ctrl+B，未选择时作用于整段')
        self.inkBtn=btn('字色',lambda:self.applyStyle('color'),'border','更改选中文字的颜色')
        self.clearBtn=btn('清除格式',lambda:self.applyStyle('clear'),'border','取消局部加粗和颜色')
        for button in (self.boldBtn,self.inkBtn,self.clearBtn):
            button.setFocusPolicy(Qt.NoFocus)
            button.setStyleSheet('padding:4px 6px;font-size:13px;'+('font-weight:bold' if button is self.boldBtn else ''))
            fmt.addWidget(button)
        tools.addWidget(self.formatBar)
        self.tableBar=QWidget()
        layout=row(space=3);self.tableBar.setLayout(layout);self.tableButtons={}
        for name,vertical,action in [('上插行',True,'before'),('下插行',True,'after'),('左插列',False,'before'),('右插列',False,'after'),('删行',True,'delete'),('删列',False,'delete')]:
            b=btn(name,lambda v=vertical,a=action:self.tableCommand(v,a),'danger' if action=='delete' else 'border',name+'，固定表格外框')
            b.setStyleSheet('padding:4px 5px;font-size:13px')
            self.tableButtons[name]=b;layout.addWidget(b)
        tools.addWidget(self.tableBar);tools.addStretch()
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
        s=QVBoxLayout(self.side);s.setContentsMargins(18,18,18,18);s.setSpacing(11)
        self.kind=label('','title');s.addLayout(row(self.kind,None,btn('取消',self.cancel,tip='Esc')))
        self.hint=label();self.hint.setTextFormat(Qt.PlainText);self.hint.setWordWrap(True);self.hint.setMaximumHeight(54);s.addWidget(self.hint)
        self.box=QPlainTextEdit();self.box.setPlaceholderText('这里和纸面同步，留空可删除原文');self.box.setMinimumHeight(65)
        self.syncing=False
        self.inline=QPlainTextEdit(self.paper);self.inline.setObjectName('inline')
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
        self.box.setTabChangesFocus(True)
        self.typing=btn('回到纸面',self.startTyping,'border','把光标放回页面上的文字')
        self.proof=btn('查看排版',self.proofreading,'border','退出输入框，检查实际的 PDF 排版')
        self.alignment=combo(['原对齐','左对齐','居中','右对齐'])
        self.alignment.setToolTip('在可用区域内对齐，单行文字优先使用同一行的留白')
        self.alignment.setFixedWidth(80)
        for button in (self.typing,self.proof):button.setStyleSheet('padding:5px 3px;font-size:13px')
        self.alignment.setStyleSheet('font-size:13px;padding:5px 2px')
        s.addLayout(row(self.typing,self.proof,self.alignment))
        s.addWidget(self.box,1)
        self.sample=QLabel();self.sample.setAlignment(Qt.AlignCenter)
        self.sample.setCursor(Qt.PointingHandCursor)
        self.sample.setAccessibleName('实时排版预览，悬停放大，点击查看整页')
        self.largeSample=QLabel(self);self.largeSample.hide();self.largeSample.setAlignment(Qt.AlignCenter)
        self.largeSample.setStyleSheet('background:white;border:1px solid #75a583;border-radius:6px')
        self.largeSample.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.sample.installEventFilter(self)
        self.sample.setStyleSheet('background:white;border:1px solid #d8ded5;border-radius:5px')
        s.addWidget(self.sample);self.sample.hide()
        self.box.installEventFilter(self)
        self.family=combo([]);ui_polish.style_font_combo(self.family,FONTS,font)
        self.family.view().setMinimumWidth(232);self.family.setMinimumWidth(121);self.family.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.family.setMaxVisibleItems(14)
        self.fontSize=QDoubleSpinBox();self.fontSize.setRange(2,500);self.fontSize.setSuffix(' pt');self.fontSize.setDecimals(1)
        s.addLayout(row(self.family,self.fontSize))
        self.col=btn('文字颜色',self.colorDialog,'border')
        self.dropperBtn=decorate(btn('',self.startColorPick,'border','从页面吸取颜色（Esc 取消）'),'dropper')
        self.dropperBtn.setFixedWidth(34)
        self.flow=combo(['智能排版','自动续页','适应原框','固定字号'])
        self.cellFit=label('格内自动排版')
        self.flowTitle=label('排版')
        s.addLayout(row(self.col,self.dropperBtn,None,self.flowTitle,self.flow,self.cellFit))
        self.bg=combo(['智能修复','AI 精细','AI 笔画','AI 整框','快速修补','纯色','白底']);self.bgLabel=label('背景')
        self.flow.setToolTip('智能排版优先保留原字号和原位，利用相邻留白。放不下时自动续页。')
        self.bg.setToolTip('智能修复优先拟合纸色，复杂底图用本地 LaMa。AI 精细适合长条纹理和细字，AI 笔画只修字迹，AI 整框会重绘框内全部内容。')
        s.addLayout(row(self.bgLabel,self.bg,None))
        self.ocrTuneRow=QWidget()
        tune=row(space=6);self.ocrTuneRow.setLayout(tune)
        self.angleLabel=label('角度')
        self.angleSpin=QDoubleSpinBox();self.angleSpin.setRange(-45,45);self.angleSpin.setSingleStep(.5);self.angleSpin.setDecimals(1);self.angleSpin.setSuffix('°');self.angleSpin.setFixedWidth(78)
        self.angleSpin.setToolTip('微调倾斜文字角度（顺时针为正）')
        self.blendCheck=QCheckBox('融入质感')
        self.blendCheck.setToolTip('按原图清晰度与纸纹做柔边与正片叠底融合，保留隐藏可选文字层')
        tune.addWidget(self.angleLabel);tune.addWidget(self.angleSpin);tune.addStretch();tune.addWidget(self.blendCheck)
        s.addWidget(self.ocrTuneRow);self.ocrTuneRow.hide()
        self.info=label('','info');self.info.setWordWrap(True);self.info.setMinimumHeight(47);s.addWidget(self.info)
        self.original=btn('按住看原稿',name='border',tip='也可在非输入状态下按住 \\ 键对比原稿')
        self.original.pressed.connect(lambda:self.showOriginal(True));self.original.released.connect(lambda:self.showOriginal(False))
        self.copyBtn=decorate(btn('',lambda:self.copyText(self.box.toPlainText()),'border','复制当前文字到剪贴板'),'copy')
        self.copyBtn.setFixedWidth(34)
        s.addLayout(row(self.original,None,self.copyBtn,btn('清空文字',self.box.clear,'danger')))
        self.applyBtn=btn('应用修改    Ctrl + Enter',self.apply,'primary');s.addWidget(self.applyBtn)
        self.side.hide()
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
        for key,fn in [('Ctrl+PgDown',lambda:self.turn(1)),('Ctrl+PgUp',lambda:self.turn(-1)),('Ctrl+B',lambda:self.applyStyle('bold')),('Ctrl+O',self.openAnother),('Ctrl+S',self.saveAs),('Ctrl+Return',self.apply),('Esc',self.escapeAction),('Ctrl+F',lambda:self.findOpen(False)),('Ctrl+H',lambda:self.findOpen(True)),('F3',lambda:self.findStep(1)),('Shift+F3',lambda:self.findStep(-1)),
                       ('Ctrl+=',lambda:self.scale(1.25)),('Ctrl+-',lambda:self.scale(.8)),('F1',self.help),('Ctrl+/',self.help)]:
            a=QShortcut(QKeySequence(key),self);a.activated.connect(fn)
        self.setMode(0)
    def dataDir(self):
        return Path(sys.executable).resolve().parents[2] if getattr(sys,'frozen',False) else ROOT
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
    def eraseBox(self,r):
        if self.busy or self.active or not r or r.width<4 or r.height<4:return
        b=Block(r,'',min(16,r.height*.8),kind='ocr',score=0)
        self._eraseMode=True
        self.begin(b)
        self.kind.setText('擦除区域')
        self.hint.setText('拖选区域将用本地修复无痕抹除，保留底层纹理。按 Ctrl+Enter 应用。')
        self.inline.hide()
        self.bg.setCurrentText('AI 整框')
        self.preview()
    def _tickShimmer(self):
        if not self.job:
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
        focus=QApplication.focusWidget()
        typing=isinstance(focus,(QPlainTextEdit,QLineEdit,QSpinBox,QDoubleSpinBox))
        if not typing and not e.isAutoRepeat():
            if e.key()==Qt.Key_Space:
                self.spacePan=True;self.paper.setCursor(Qt.OpenHandCursor);return
            if e.key()==Qt.Key_Backslash and self.active:
                self.showOriginal(True);return
            if not self.active and not self.busy and e.modifiers()==Qt.NoModifier and Qt.Key_1<=e.key()<=Qt.Key_8:
                idx=e.key()-Qt.Key_1
                if idx<len(self.modes):self.changeMode(idx);return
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
            self.shimmerTimer.stop();self.prefetchTimer.stop()
            if hasattr(self,'toast'):self.toast.stop()
            if self.journal:self.journal.close()
    def choose(self):
        if self.active or self.busy:return
        path,_=QFileDialog.getOpenFileName(self,'打开 PDF 或图片',str(ROOT),'文档 (*.pdf *.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)')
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
            self.pages.clear();self.src=Path(path);self.saved=raw;self.back=[];self.forward=[]
            if Path(path).resolve().parent!=ROOT.resolve():
                stamps.record_recent(self.dataDir(),path)
            self.setMode(0);self.reset(raw,0)
            if self.journal:self.journal.clean()
            self.status.setText('点文字直接修改，或拖入 PDF / 照片。Space 拖动画布 · 1–8 切工具 · F1 看快捷键。')
        except Exception as e:self.warn('打开失败，请检查文件。\n'+str(e))
    def reset(self,raw,i):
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
        self.lines=native(self.page);self.groups=paragraphs(self.lines,self.page);self.scanGroups=[]
        self.images=[Block(pdf.Rect(a['bbox'])&self.page.rect,kind='image') for a in self.page.get_image_info()]
        self.ocr=[];self.paper.hover=None;self.thumbnail(i)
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
        for j,b in enumerate(self.modes):b.setChecked(j==self.mode)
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
        if not self.active:return
        self.side.setVisible(not self.focusBtn.isChecked())
        self.startTyping()
        QTimer.singleShot(0,self.reveal)

    def textHit(self):
        if self.mode==1 or (self.mode==0 and self.autoParagraph):
            return self.groups+self.scanGroups
        return self.lines+self.ocr

    def growEditor(self,*args):
        if not self.active or self.active.cell is not None or not self.inline.isVisible():return
        count=max(1,self.inline.document().lineCount())
        h=self.inline.fontMetrics().lineSpacing()*count+11
        y=self.inline.y()
        minimum=round(self.active.box.height*self.z)+6
        if self.active.kind=='add':minimum=self.inline.fontMetrics().height()+9
        height=min(self.paper.height()-y,max(minimum,min(h,max(145,self.scroll.viewport().height()-45))))
        if self.inline.height()!=height:
            self.inline.resize(self.inline.width(),height)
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
        cur.setPosition(reading.offset(a,*end),QTextCursor.KeepAnchor)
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
        dest=self.cellRects[j]
        self.finishThen(lambda:self.openCell(dest))
    def openCell(self,r):
        try:
            b=cells.block_at(r,self.lines)
            if b.kind=='add':
                # Only request OCR when the inside of a cell has visible detail.
                arr=render(self.page,2,r)[0]
                if min(arr.shape[:2])>6:
                    core=arr[2:-2,2:-2].astype('float32')
                    if np.percentile(np.abs(core-np.median(core,axis=(0,1))),99.5)>40:
                        self.read(area=r,cell=r);return
            self.begin(b)
            self.inline.selectAll()
        except Exception as e:self.warn(e)
    def turn(self,d):
        if not self.busy:self.navigate(min(len(self.doc)-1,max(0,self.index+d)))
    def controls(self):
        for w in [self.op,self.recentBtn,self.pages,self.pageNo,self.scan,self.findButton,self.pictureButton,self.manageButton,self.searchFrame,*self.modes]:w.setEnabled(not self.busy)
        self.syncPage()
        self.undo.setEnabled(not self.busy and (bool(self.back) or bool(self.active)))
        self.redo.setEnabled(not self.busy and (bool(self.forward) or bool(self.active)))
        self.save.setEnabled(not self.busy)
        self.autoBtn.setEnabled(not self.busy)
        self.updateTools()
        name=self.src.name+('  *' if self.raw is not self.saved else '')
        self.state.setText('正在识别…' if self.busy else '编辑中' if self.active else '有未保存的修改' if self.raw is not self.saved else '就绪')
        self.title.setText(self.title.fontMetrics().elidedText(name,Qt.ElideMiddle,320))
        self.setWindowTitle(name+'    —    纸上 PDF 编辑器 0.9')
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
        if self.active:self.queue();QTimer.singleShot(0,self.reveal)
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
    def updateTools(self):
        self.autoBtn.setVisible(self.mode==0)
        self.focusBtn.setVisible(self.active is not None and self.mode!=5)
        self.formatBar.setVisible(self.active is not None and self.mode!=5)
        self.tableBar.setVisible(self.mode==5)
        self.tableBar.setEnabled(bool(self.active and self.active.cell is not None and not self.busy))
    def setMode(self,i):
        self.stopColorPick()
        self.picture=None;self.picturePixmap=None;self.paper.unsetCursor();self.gesture.clear();self.mode=i;self.updateTools()
        for j,b in enumerate(self.modes):b.setChecked(i==j)
        self.status.setText(['单击一行文字修改。点击图片中的字可自动识别。','单击段落编辑，或拖框选择连续的多行文字。','拖框圈住图片里的字、手写体或倾斜字，四周留少量空白。','在页面上拖出新文字的位置。','点击原图或拖框换图。新图将居中裁切并覆盖选区。','单击单元格修改。','拖动文字块或独立图片，拖图片四角等比缩放。Esc 取消。','在纸面上拖框选定水印、污点、日期或文字，自动无痕擦除。'][i])
        if i==0 and self.autoParagraph:self.status.setText('点正文连续编辑，拖选文字或点空白处输入。点击图片可识别文字。')
        if i==5 and self.doc:self.showCells()
        self.paper.hover=None;self.paper.update()
    def hit(self,x,y):
        if self.mode==5:return next((Block(r) for r in self.cellRects or [] if (x,y) in r),None)
        if self.mode in (2,3,7):return None
        data=self.images if self.mode==4 else self.textHit()
        return min((b for b in data if (x,y) in b.box+(-1,-1,1,1)),key=lambda b:b.box.get_area(),default=None)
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
        if r is not None and self.mode==1:
            ls=sorted([l for l in self.lines if (l.box&r).get_area()>.45*l.box.get_area()],key=lambda l:l.box.y0)
            if ls:
                from dataclasses import replace
                united=pdf.Rect(ls[0].box)
                for l in ls[1:]:united|=l.box
                t=''.join(l.text+(' ' if l.text[-1:].isascii() else '') for l in ls).rstrip()
                self.begin(replace(ls[0],box=united,areas=tuple(l.box for l in ls),text=t));return
        if r is not None:self.read(area=r);return
        if b:self.begin(b,(x,y));return
        if self.mode==2:
            self.status.setText('按住鼠标左键，拖出矩形选中要修改的字。');return
        if self.mode==0 and not any((x,y) in a.box for a in self.images):
            if reading.blank_box(self.page,x,y) is not None:
                self.emptyAt(x,y);return
        self.read(click=(x,y))
    def read(self,area=None,click=None,cell=None):
        if self.busy or self.active:return
        self.closeFind();self.busy=True;self.controls()
        self.status.setText('正在本地识别文字，请稍候…')
        self.area=area;self.clickpoint=click;self.readCell=cell
        try:
            data=(*render(self.page,4 if area else 2.5,area),area or self.page.rect,bool(area))
            self.worker=Reader(data);self.worker.ready.connect(self.recognized);self.worker.start()
        except Exception as e:
            self.busy=False;self.controls();self.warn(e)
    def recognized(self,blocks,error):
        self.worker.wait();self.busy=False;self.controls()
        if error:self.warn('识别失败，可重试或使用加文字。\n'+error);self.status.setText('未完成识别');return
        if self.readCell is not None:
            if not blocks:
                self.warn('格内有图像，但未识别到文字。请用「框选改字」指定更小的范围。');return
            try:b=cells.block_at(self.readCell,blocks)
            except ValueError as e:self.warn(e);return
            self.begin(b);self.inline.selectAll();return
        if self.area:
            r=self.area
            b=Block(r,'',min(16,r.height*.8),kind='ocr',score=0)
            if blocks:
                b=blocks[0];b.text='\n'.join(l.text for l in blocks)
                if len(blocks)>1 or abs(getattr(b,'angle',0.))<1.8:
                    b.box=r;b.angle=0.;b.quad=()
                else:
                    b.box=b.box|r
            self.begin(b);return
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
        if not self.syncing and self.sender().textCursor().hasSelection():self.lastSurface=self.sender()
    def inlineChanged(self):
        if not self.active or self.syncing:return
        self.syncing=True
        try:text_format.sync(self.inline,self.box);self.lastSurface=self.inline
        finally:self.syncing=False
        self.queue()
    def sideChanged(self):
        if self.syncing or not self.active:return
        self.syncing=True
        try:text_format.sync(self.box,self.inline);self.lastSurface=self.box
        finally:self.syncing=False
        self.queue()
    def styleInline(self):
        if not self.active:return
        family=self.family.currentText()
        qfont=QFont(font(family).name.removesuffix(' Regular').removesuffix(' Bold').removesuffix(' Italic').removesuffix(' Bold'))
        qfont.setBold('Bold' in font(family).name)
        qfont.setItalic('Italic' in font(family).name)
        px=max(12,min(200,round(self.fontSize.value()*self.z)))
        qfont.setPixelSize(px)
        if self.inline.font()!=qfont:self.inline.setFont(qfont)
        # Softly translucent inline box on OCR blocks so surrounding texture remains visible.
        dark=QColor(f'#{self.color:06x}').lightnessF()>.63
        if self.active.kind=='ocr':
            background='rgba(38,52,44,212)' if dark else 'rgba(255,254,249,212)'
        else:
            background='#26342c' if dark else '#fffef9'
        self.inline.setStyleSheet(f'QPlainTextEdit#inline{{border:1px solid #288646;border-radius:2px;background:{background};padding:0;color:#{self.color:06x};font-size:{px}px;font-family:"{qfont.family()}";font-weight:{700 if qfont.bold() else 400};font-style:{"italic" if qfont.italic() else "normal"};}}')
        if self.active.members and px>=12:
            delta=self.fontSize.value()*self.z-px
            if abs(delta)<1:
                qfont.setLetterSpacing(QFont.AbsoluteSpacing,delta)
                self.inline.document().setDefaultFont(qfont)
        r=qr(self.active.box,self.z)
        x=max(0,round(r.x())-3)
        metrics=QFontMetrics(qfont)
        line=metrics.height()
        baseline=self.active.baseline or self.active.size*.84
        y=max(0,round(r.top()+baseline*self.z)-metrics.ascent()-3)
        width=max(55,round(r.width())+10)
        if self.active.kind=='text' and len(self.active.areas)==1:
            width=max(width,metrics.horizontalAdvance(self.active.text)+11)
        width=min(width,self.paper.width()-x)
        count=min(6,max(1,len(self.active.areas),self.box.document().blockCount()))
        height=min(self.paper.height()-y,max(round(r.height())+8,min(320,line*count+8)))
        if self.active.cell is not None:
            cell=qr(self.active.cell,self.z).toAlignedRect().adjusted(3,3,-3,-3).intersected(self.paper.rect())
            x,y,width,height=cell.getRect()
        if self.active.kind=='add' and self.active.cell is None:
            height=min(self.paper.height()-y,line+12)
        self.inline.setGeometry(x,y,width,height)
        self.inline.ensureCursorVisible()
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
            if self.active.members and self.inline.toPlainText()==self.active.text:
                cur.setPosition(reading.offset(self.active,*point))
            self.inline.setTextCursor(cur)
        elif not self.active.text:
            self.inline.moveCursor(QTextCursor.End)
        self.paper.update()
    def eventFilter(self,obj,e):
        if obj is getattr(self,'scroll',None) and e.type()==QEvent.Resize:
            if hasattr(self,'toast') and self.toast.isVisible():self.toast.reposition()
            if hasattr(self,'dropOverlay') and self.dropOverlay.isVisible():self.dropOverlay.setGeometry(self.scroll.rect())
        if obj is getattr(self,'sample',None):
            if e.type()==QEvent.Enter:self.expandSample()
            if e.type() in (QEvent.Leave,QEvent.Hide):self.largeSample.hide()
            if e.type()==QEvent.MouseButtonPress:
                self.proofreading();return True
        if e.type()==QEvent.FocusIn and obj in (getattr(self,'inline',None),getattr(self,'box',None)):self.lastSurface=obj
        if e.type()==QEvent.KeyPress and self.active and e.key()==Qt.Key_B and e.modifiers()==Qt.ControlModifier:
            self.applyStyle('bold');return True
        if obj in (getattr(self,'inline',None),getattr(self,'box',None)) and self.active and e.type()==QEvent.KeyPress and e.matches(QKeySequence.Undo) and self.unchanged() and not obj.document().isUndoAvailable() and self.back:
            self.cancel();self.history(-1);return True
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
        if self.active and self.side.isVisible() and not self.inline.hasFocus() and not QApplication.activePopupWidget():
            self.inline.hide();self.sample.hide()
    def paperClick(self,x,y):
        if self.active and self.active.cell is not None:
            current=self.active.cell
            cell=self.hit(x,y)
            if (x,y) in current:self.startTyping((x,y))
            elif cell:self.finishThen(lambda:self.openCell(cell.box))
            else:self.finishThen(lambda:None)
            return
        if self.active and (x,y) in self.active.box:
            self.startTyping((x,y));return
        switch=self.hit(x,y) if self.mode in (0,1) else None
        def reopen():
            if switch:
                b=self.hit(x,y)
                if b:self.begin(b,(x,y))
        self.finishThen(reopen)
    def begin(self,b,point=None):
        self.closeFind()
        self.paper.unsetCursor()
        self.gesture.edge=None
        self.request+=1;self.patches={};self.report={};self.pending=''
        self.active=b;self.previewPic=self.base;self.side.setVisible(self.mode==5 or not self.focusBtn.isChecked());self.controls()
        self.kind.setText('编辑单元格' if b.cell is not None else {'add':'添加文字','text':'编辑原文','ocr':'图中文字'}[b.kind])
        if b.kind=='ocr':
            tilt_note=f'倾斜 {b.angle:+.1f}°  ·  ' if abs(getattr(b,'angle',0.))>=1.8 else ''
            self.hint.setText(f'{tilt_note}字形估计  {b.family}  ·  请校对识别结果。' if b.score else '未读到文字。可手动输入并检查背景。')
        else:
            self.hint.setText(match_note(b))
        if b.members:
            self.kind.setText('扫描段落' if b.kind=='ocr' else '编辑段落')
            self.hint.setText(f'识别到 {len(b.members)} 行 · {b.family}　回车换行，Ctrl+Enter 应用。')
        self.syncing=True;self.sample.hide()
        try:
            for editor in (self.box,self.inline):text_format.initialize(editor,b)
        finally:self.syncing=False
        self.initialStyles=text_format.styles(self.box)
        self.lastSurface=self.inline
        self.family.setCurrentText(b.family)
        self.fontSize.setValue(b.size);self.setColor(b.color)
        self.alignment.setCurrentIndex(0);self.flow.setCurrentIndex(0);self.bg.setCurrentIndex(0)
        with QSignalBlocker(self.angleSpin),QSignalBlocker(self.blendCheck):
            self.angleSpin.setValue(float(getattr(b,'angle',0.)))
            self.blendCheck.setChecked(False)
        self.flow.setVisible(b.cell is None);self.flowTitle.setVisible(b.cell is None)
        self.cellFit.setVisible(b.cell is not None)
        if b.cell is not None:
            self.hint.setText('Tab 换格，Shift+Tab 返回。上方可增删行列，表格外框保持不变。')
        self.bg.setVisible(b.kind=='ocr');self.bgLabel.setVisible(b.kind=='ocr')
        self.ocrTuneRow.setVisible(b.kind=='ocr' and b.cell is None)
        self.status.setText('Tab 换格，回车应用，Esc 取消。' if b.cell else '直接输入，切换工具或页面时自动应用。Esc 取消。')
        if b.members or (b.kind=='add' and b.cell is None) or self.mode==1:
            self.status.setText('可跨行选择和输入。回车换行，Ctrl+Enter 应用，Esc 取消。')
        self.queue();self.paper.update()
        self.startTyping(point)
        if point is None and b.text:self.inline.moveCursor(QTextCursor.End)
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
    def colorDialog(self):
        if self.selectionEditor().textCursor().hasSelection():
            self.applyStyle('color');return
        col=QColorDialog.getColor(QColor(f'#{self.color:06X}'),self,'文字颜色')
        if col.isValid():self.setColor(col.rgb()&0xffffff);self.queue()
    def patchKey(self):
        return self.request,self.bg.currentText()
    def getPatch(self,nextAction):
        if self.active.kind!='ocr' or self.bg.currentText() not in ('智能修复','AI 笔画','AI 整框','AI 精细'):return True
        key=self.patchKey()
        if key in self.patches:return True
        if nextAction:self.pending=nextAction
        if not self.job:
            self.job=Inpaint(key,restore.prepare(self.page,self.active,self.bg.currentText()))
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
        if key!=self.patchKey():
            self.preview();return
        if error:
            self.pending=''
            self.bg.setCurrentText('快速修补')
            self.status.setText('AI 修复失败，已切换快速修补。请确认预览后再应用。')
            self.status.setToolTip(error)
            return
        self.patches[key]=patch
        action=self.pending;self.pending=''
        self.status.setText(patch[1]+'已完成。按住右侧按钮可对比原稿。')
        self.timer.stop()
        if action=='switch':
            fn=self.nextAction;self.nextAction=None
            if self.apply() and fn:fn()
        elif action=='save':self.saveAs()
        elif action=='apply':self.apply()
        else:self.preview()
    def queue(self,*_):
        if self.active:
            if self.journal:self.journal.schedule()
            if self.sender() in (self.alignment,self.bg,self.inline,self.box,self.fontSize,self.family,self.flow,self.angleSpin,self.blendCheck):
                self.pending=''
            if self.inline.isVisible() and self.sender() is not self.inline:
                self.styleInline()
                self.growEditor()
            self.report={}
            self.timer.start(180 if self.box.document().characterCount()<1600 else 450);self.applyBtn.setEnabled(True);self.info.setText('正在计算排版…')
    def args(self):
        return (self.active,self.box.toPlainText(),self.family.currentText(),self.fontSize.value(),self.color,self.flow.currentText(),self.bg.currentText(),self.patches.get(self.patchKey()))
    def editExtras(self):
        if self.active and self.active.kind=='ocr' and self.active.cell is None:
            return {'angle':self.angleSpin.value(),'blend':self.blendCheck.isChecked()}
        return {}
    def preview(self):
        if not self.active:return
        if self.unchanged():
            self.pic=self.previewPic=self.base
            self.showSample()
            self.info.setText('尚未修改。可在纸面或右侧输入。')
            self.applyBtn.setEnabled(True);self.paper.update()
            return
        try:
            if not self.getPatch(''):return
            self.report={}
            with pdf.open() as d:
                d.insert_pdf(self.doc,from_page=self.index,to_page=self.index)
                sz,n=edit(d,0,*self.args(),report=self.report,styles=text_format.styles(self.box),alignment=(None,'left','center','right')[self.alignment.currentIndex()],**self.editExtras())
                self.previewPic=pix(d[0],self.z*max(1,self.devicePixelRatioF()))
            self.showSample(self.report.get('box'))
            note=self.report.get('repair') or self.report.get('reason','原框')
            show=f'{note}  ·  {sz:.1f} pt'
            if self.active.kind=='text' and self.report.get('font'):show+='  ·  '+self.report['font']
            if n:show=f'增加 {n} 页续文  ·  {sz:.1f} pt'
            self.info.setText(show if self.box.toPlainText().strip() else f'{note}  ·  清除选区文字')
            self.pic=self.base if self.compare else self.previewPic
            self.applyBtn.setEnabled(True)
        except Exception as e:
            self.sample.hide();self.pic=self.base;self.previewPic=self.base;self.info.setText(str(e)[:95]);self.applyBtn.setEnabled(False)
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
        self.request+=1;self.patches={};self.report={};self.pending='';self.closeAfterJob=False
        self.nextAction=None;self.inline.hide();self.timer.stop();self.active=None;self.side.hide();self.compare=False;self.pic=self.previewPic=self.base
        self.controls();self.setMode(self.mode);self.paper.update();self.setFocus()
        if self.journal:self.journal.schedule()
    def unchanged(self):
        if getattr(self,'_eraseMode',False):return False
        ocr_changed=(self.active.kind=='ocr' and self.active.cell is None and (abs(self.angleSpin.value()-getattr(self.active,'angle',0.))>=0.05 or self.blendCheck.isChecked()))
        return (not ocr_changed and ((self.active.kind=='add' and not self.box.toPlainText().strip()) or (self.active.kind!='add' and self.box.toPlainText()==self.active.text and self.family.currentText()==self.active.family and abs(self.fontSize.value()-self.active.size)<.051 and self.color==self.active.color and self.bg.currentIndex()==0 and self.alignment.currentIndex()==0 and text_format.styles(self.box)==self.initialStyles)))
    def apply(self,action='apply'):
        if not self.active:return False
        if self.unchanged():
            self.cancel();return True
        try:
            if not self.getPatch(action):return False
            with pdf.open(stream=self.raw,filetype='pdf') as d:
                sz,n=edit(d,self.index,*self.args(),styles=text_format.styles(self.box),alignment=(None,'left','center','right')[self.alignment.currentIndex()],**self.editExtras())
                if n and self.flow.currentText()=='智能排版':
                    answer=QMessageBox.question(self,'文字超出可用空间',f'继续会在当前页后插入 {n} 页，原来的后续页面将顺延。是否继续？\n\n选择“否”可以回去精简文字或改用「适应原框」。',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                    if answer!=QMessageBox.Yes:return False
                raw=d.tobytes()
            self.cancel();self.commit(raw)
            msg='已应用修改，按 Ctrl + S 另存。' if not n else f'已插入 {n} 页续文，请检查下一页。'
            self.status.setText(msg);self.toastMsg('已应用修改' if not n else f'已插入 {n} 页续文')
            return True
        except Exception as e:self.warn(e);return False
    def commit(self,raw,destination=None):
        self.pageCache.clear()
        pos=self.scroll.verticalScrollBar().value()
        self.back.append((self.raw,self.index));self.forward.clear()
        while len(self.back)>1 and (len(self.back)>25 or sum(len(a[0]) for a in self.back)>350000000):self.back.pop(0)
        self.reset(raw,self.index if destination is None else destination);self.scroll.verticalScrollBar().setValue(pos if destination is None else 0)
    def undoEdit(self,d):
        if self.active:
            for w in (self.inline,self.box):
                if d<0 and w.document().isUndoAvailable():w.undo();return
                if d>0 and w.document().isRedoAvailable():w.redo();return
            if not self.unchanged():
                if d<0:self.cancel()
                return
            self.cancel()
        self.history(d)
    def history(self,d):
        source,target=(self.back,self.forward) if d<0 else (self.forward,self.back)
        if self.active or self.busy or not source:return
        self.pageCache.clear()
        raw,i=source.pop();target.append((self.raw,i));self.reset(raw,i)
        self.status.setText('已撤销一次修改。' if d<0 else '已重做一次修改。')
        self.toastMsg('已撤销' if d<0 else '已重做',1400)
    def saveAs(self):
        if self.busy or (self.active and not self.apply('save')):return
        directory=Path(sys.executable).resolve().parents[2] if getattr(sys,'frozen',False) and self.src.parent==ROOT else self.src.parent
        path,_=QFileDialog.getSaveFileName(self,'另存 PDF 副本',str(directory/(self.src.stem+' - 已编辑.pdf')),'PDF 文件 (*.pdf)')
        if not path:return
        if not path.lower().endswith('.pdf'):path+='.pdf'
        try:
            self.status.setText('正在保存副本…')
            export(self.raw,self.src,path)
            if self.journal:self.journal.clean()
            self.saved=self.raw;self.controls()
            name=Path(path).name[:42]
            self.status.setText('已保存副本　'+name)
            self.toastMsg('已保存副本：'+name)
        except Exception as e:self.status.setText('保存失败，修改仍在窗口中。');self.warn(e)

def run():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Northcedar.PaperEdit')
    app=QApplication(sys.argv);app.setStyle('Fusion');app.styleHints().setColorScheme(Qt.ColorScheme.Light);app.setStyleSheet(STYLE)
    app.setApplicationName('纸上 PDF 编辑器')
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
    return app.exec()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        from pack_test import check
        sys.exit(check())
    sys.exit(run())



