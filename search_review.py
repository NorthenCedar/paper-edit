"""Render before/after crops from the proposed PDF. Never mutate the live document."""
from PySide6.QtCore import Qt,QTimer,QThread
from PySide6.QtWidgets import (QDialog,QLabel,QPushButton,QHBoxLayout,QVBoxLayout,QSizePolicy)
from PySide6.QtGui import QPixmap,QImage
import pymupdf as pdf
import document_ops as ops
import restore

class Repair(QThread):
    def __init__(self,payload):
        super().__init__()
        self.payload=payload
        self.error=None
    def run(self):
        try:self.patch=restore.repair_data(self.payload,'智能修复')
        except Exception as e:self.error=e

class Review(QDialog):
    def __init__(self,host,selected,repl):
        super().__init__(host)
        self.setWindowTitle('核对替换效果')
        self.setStyleSheet('QDialog{background:#f6f5f0} QLabel#sample{background:white;border:1px solid #d7dcd5;border-radius:7px}')
        self.resize(728,456)
        self.host=host;self.hits=selected;self.pos=0;self.candidate=None
        self.steps=ops.replace_steps(host.raw,selected,repl,host.visualCache)
        self.worker=None;self.stopping=False;self.error=None;self.doc=None
        self.visual=sum(h.block.kind=='ocr' for h in selected)
        self.completed=0
        layout=QVBoxLayout(self);layout.setContentsMargins(22,18,22,18);layout.setSpacing(9)
        heading=QHBoxLayout();layout.addLayout(heading)
        self.info=QLabel('正在准备替换预览…');self.info.setObjectName('message')
        heading.addWidget(self.info,1)
        self.prev=QPushButton('上一处');self.next=QPushButton('下一处')
        for button,delta in [(self.prev,-1),(self.next,1)]:
            button.setObjectName('border');button.setEnabled(False)
            button.clicked.connect(lambda _,d=delta:self.showHit(d));heading.addWidget(button)
        self.views=[]
        for text in ['原稿','替换后' if repl else '删除后']:
            layout.addWidget(QLabel(text))
            label=QLabel();label.setMinimumHeight(100);label.setAlignment(Qt.AlignCenter)
            label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored);label.setObjectName('sample')
            self.views.append(label);layout.addWidget(label,1)
        row=QHBoxLayout();layout.addLayout(row)
        self.note=QLabel(f'共 {len(selected)} 处，含 {self.visual} 处识别文字。请核对字形和背景。')
        self.note.setObjectName('muted');row.addWidget(self.note,1)
        self.back=QPushButton('取消');self.back.clicked.connect(self.reject)
        self.apply=QPushButton(('确认替换' if repl else '确认删除')+f' {len(selected)} 处')
        self.apply.setObjectName('primary');self.apply.setEnabled(False)
        self.apply.clicked.connect(self.accept);row.addWidget(self.back);row.addWidget(self.apply)
        for button in [self.prev,self.next,self.back,self.apply]:button.setAutoDefault(False)
        QTimer.singleShot(0,self.advance)

    def reject(self):
        self.stopping=True
        if self.worker:
            self.info.setText('正在取消，原稿保持不变…');self.back.setEnabled(False)
            return
        self.steps.close()
        super().reject()

    def advance(self,patch=None):
        if self.stopping:return
        try:
            try:page,data=self.steps.send(patch)
            except StopIteration as done:
                self.candidate=done.value
                self.doc=pdf.open(stream=self.candidate,filetype='pdf')
                self.showHit(0);self.apply.setEnabled(True)
                return
            self.info.setText(f'正在修复第 {page+1} 页的背景，已处理 {self.completed} 个区域…')
            self.worker=Repair(data)
            self.worker.finished.connect(self.repaired);self.worker.start()
        except Exception as e:
            self.error=e;self.reject()

    def repaired(self):
        task=self.worker;task.wait();self.worker=None
        if self.stopping:self.reject()
        elif task.error:self.error=task.error;self.reject()
        else:
            self.completed+=1;self.advance(task.patch)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,'doc',None):self.showHit(0)

    def showHit(self,direction):
        self.pos=(self.pos+direction)%len(self.hits)
        hit=self.hits[self.pos];b=hit.block
        origin=f'{b.source}  ·  识别置信度 {b.score:.0%}' if b.kind=='ocr' else '普通文字'
        self.info.setText(f'{self.pos+1} / {len(self.hits)}    第 {hit.page+1} 页    {origin}')
        self.info.setToolTip(b.text)
        for btn in [self.prev,self.next]:btn.setEnabled(len(self.hits)>1)
        rect=pdf.Rect(hit.boxes[0])
        for r in hit.boxes[1:]:rect|=r
        if not b.members:rect=pdf.Rect(b.box)
        else:
            rect.x0=b.box.x0;rect.x1=b.box.x1
        pad=max(5,b.size*.65)
        rect=(rect+(-pad,-pad,pad,pad))&self.host.doc[hit.page].rect
        for view,doc in zip(self.views,(self.host.doc,self.doc)):
            z=min(6,(view.width()-12)/rect.width,(view.height()-10)/rect.height)
            if z<=0:continue
            px=doc[hit.page].get_pixmap(matrix=pdf.Matrix(z*2,z*2),clip=rect,alpha=False)
            pm=QPixmap.fromImage(QImage(px.samples,px.width,px.height,px.stride,QImage.Format_RGB888))
            pm.setDevicePixelRatio(2);view.setPixmap(pm)

def review(host,hits,repl):
    dlg=Review(host,hits,repl)
    try:
        result=dlg.exec()
        if dlg.error:raise dlg.error
        if result==QDialog.Accepted:return dlg.candidate
    finally:
        if dlg.doc:dlg.doc.close()
        dlg.deleteLater()
