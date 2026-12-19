"""Compose the Windows icon using the shared Northcedar mark from AutoTyper."""
from PySide6.QtCore import Qt,QRectF,QPointF,QSize
from PySide6.QtGui import QColor,QPen,QPainter,QImage,QPainterPath,QGuiApplication
from pathlib import Path
from PIL import Image
app=QGuiApplication([])
root=Path(__file__).parent
src=root/'mark.png'
if not src.exists():
    QImage(r'E:\auto-typer\autotyper.ico').save('tmp/base.png')
    # use the 256px resource, retaining the original infinity and × / details
    Image.open(r'E:\auto-typer\autotyper.ico').convert('RGBA').crop((0,0,256,104)).save(src)
im=QImage(1024,1024,QImage.Format_ARGB32_Premultiplied);im.fill(Qt.transparent)
a=QPainter(im);a.setRenderHint(QPainter.Antialiasing);a.setRenderHint(QPainter.SmoothPixmapTransform)
a.scale(4,4)
dark=QColor('#0b100e');white=QColor('#fafaf7');green=QColor('#4caf50')
a.setPen(Qt.NoPen);a.setBrush(dark);a.drawRoundedRect(QRectF(0,0,256,256),52,52)
a.drawImage(QRectF(0,0,256,104),QImage(str(src)))
a.setBrush(white);a.drawRoundedRect(QRectF(53,111,142,117),15,15)
def stroke(c,width,x1,y1,x2,y2,cap=Qt.RoundCap):
    a.setPen(QPen(c,width,Qt.SolidLine,cap));a.drawLine(QPointF(x1,y1),QPointF(x2,y2))
for y,w in [(138,71),(165,52),(192,31)]:stroke(dark,10,78,y,78+w,y)
a.translate(139,220);a.rotate(41)
for color,ext in [(dark,7),(green,0)]:
    a.setPen(Qt.NoPen);a.setBrush(color)
    a.drawRoundedRect(QRectF(-12-ext,-109-ext,24+2*ext,94+2*ext),6,6)
    path=QPainterPath();path.moveTo(-12-ext,-18);path.lineTo(0,2+ext*1.8);path.lineTo(12+ext,-18);path.closeSubpath();a.drawPath(path)
stroke(dark,6,-13,-90,13,-90,Qt.FlatCap)
a.end()
im.save('tmp/art.png')
large=Image.open('tmp/art.png').resize((256,256),Image.Resampling.LANCZOS)
large.save('paper.png')
large.save('paper.ico',sizes=[(s,s) for s in [16,20,24,32,40,48,64,96,128,256]])
