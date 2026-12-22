"""Local font comparison in the editor inspector."""
from PySide6.QtCore import Qt,QSize
from PySide6.QtGui import QImage,QPixmap,QIcon
from PySide6.QtWidgets import QWidget,QLabel,QPushButton,QVBoxLayout,QHBoxLayout
from PIL import Image,ImageDraw
from engine import specimen_font


def sample_icon(name,text):
    f=specimen_font(name)
    l,t,r,b=f.getbbox(text)
    a=Image.new('RGBA',(max(1,r-l+4),max(1,b-t+4)))
    ImageDraw.Draw(a).text((2-l,2-t),text,font=f,fill='#243b31')
    return QIcon(QPixmap.fromImage(QImage(a.tobytes(),a.width,a.height,QImage.Format_RGBA8888).copy()))


class MatchPanel(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        layout=QVBoxLayout(self);layout.setContentsMargins(16,18,16,18);layout.setSpacing(9)
        head=QHBoxLayout()
        title=QLabel('字体匹配');title.setObjectName('title');head.addWidget(title)
        head.addStretch()
        self.done=QPushButton('返回编辑');self.done.setObjectName('border')
        self.done.clicked.connect(self.back);head.addWidget(self.done)
        layout.addLayout(head)
        self.hint=QLabel('只调整补入的字。点击候选字体锁定本次选区，在纸面查看效果。')
        self.hint.setWordWrap(True);layout.addWidget(self.hint)
        self.ref=QLabel();self.ref.setFixedHeight(52)
        self.ref.setAlignment(Qt.AlignCenter)
        self.ref.setStyleSheet('border:1px solid #d7ddd6;border-radius:7px;background:#fff')
        layout.addWidget(QLabel('原稿局部'));layout.addWidget(self.ref)
        self.auto=QPushButton('自动匹配');self.auto.setCheckable(True)
        self.auto.clicked.connect(lambda:self.select(None))
        layout.addWidget(self.auto)
        self.options=[]
        for i in range(3):
            b=QPushButton();b.setIconSize(QSize(116,29))
            b.setCheckable(True);b.setFixedHeight(56)
            b.clicked.connect(lambda checked=False,item=b:self.select(item.property('face')))
            self.options.append(b);layout.addWidget(b)
        for b in (self.auto,*self.options):
            b.setStyleSheet('QPushButton{background:#fffdf9;border:1px solid #d5dbd5;font-size:13px;padding:5px 4px}'
                            'QPushButton:hover{border-color:#529762} QPushButton:checked{background:#e5f3e8;color:#176935;border:1px solid #29864a;font-weight:bold}')
        self.note=QLabel();self.note.setWordWrap(True)
        self.note.setStyleSheet('color:#4d6555;font-size:13px')
        layout.addWidget(self.note);layout.addStretch()

    def open(self):
        h=self.host
        if not h.active or not h.scanMatch.primary:return
        s=h.scanMatch.primary
        h.inline.show()
        b=max(h.active.region_lines or [h.active],key=lambda r:len(r.text.strip()))
        sample=''.join(c for c in b.text if c in s.glyphs)[:5]
        from engine import pdf
        box=pdf.Rect(b.box)
        # Clip at a measured character boundary, never through a glyph.
        from paper_text import positions
        stops=positions(h.page,b)[0].stops
        if len(stops)>6:box.x1=stops[5][1]
        else:box.x1=min(box.x1,box.x0+8*b.size)
        pic=h.page.get_pixmap(clip=box,matrix=pdf.Matrix(3,3),colorspace=pdf.csRGB,alpha=False)
        self.ref.setPixmap(QPixmap.fromImage(QImage(pic.samples,pic.width,pic.height,pic.stride,
                          QImage.Format_RGB888).copy()).scaled(236,46,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.auto.setText('自动匹配 · '+s.family)
        for i,button in enumerate(self.options):
            button.setVisible(i<len(s.choices))
            if i>=len(s.choices):continue
            name=s.choices[i];button.setProperty('face',name)
            button.setIcon(sample_icon(name,sample))
            button.setText('   '+name)
            button.setAccessibleName('锁定 '+name)
        self.refresh()
        h.sideStack.setCurrentWidget(self)

    def refresh(self):
        h=self.host
        choice=h.scanMatch.choice
        self.auto.setChecked(not choice)
        for b in self.options:b.setChecked(bool(choice) and b.property('face')==choice)
        text='已锁定 '+choice if choice else '优先复用原字形，缺字按原稿补齐。'
        if h.unchanged():text+=' 输入新字后可在纸面比较。'
        self.note.setText(text)

    def select(self,face):
        h=self.host
        if not h.active:return
        h.scanMatch.choice=face
        h.queue();h.timer.stop();h.preview()
        self.refresh()

    def back(self):
        h=self.host
        if not h.active:return
        h.sideStack.setCurrentWidget(h.editPanel)
        h.startTyping()
