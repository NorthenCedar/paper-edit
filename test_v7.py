"""Run in the project environment. Isolated copies only."""
from app import *
import document_ops as ops
import widget_events
from PySide6.QtTest import QTest
from unittest.mock import patch
import time,faulthandler
faulthandler.dump_traceback_later(100,exit=True)
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
errors=[];w.warn=lambda e:errors.append(str(e))
def pump():
    app.processEvents()
    assert not errors,errors
def snap(name):
    pump();w.grab().scaledToWidth(1130,Qt.SmoothTransformation).save('tmp/'+name+'.png')
def start(name):
    w.saved=w.raw;w.start(name);pump()
def click(x,y):widget_events.mouseClick(w.paper,Qt.LeftButton,pos=QPoint(round(x*w.z),round(y*w.z)));pump()
def words():return [''.join(p.get_text(sort=True).split()) for p in w.doc]
def op(k,i,t=None):
    with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):w.pageAction(k,i,t)
    pump();assert w.pages.currentRow()==w.index==w.pageNo.value()-1
def key(k,mod=Qt.NoModifier):QTest.keyClick(w,k,mod);pump()
start('练习册.pdf');w.visualOn.setChecked(False)
op('copy',0);assert len(w.doc)==3 and w.index==1
w.go(0);app.setActiveWindow(w);pump();key(Qt.Key_H,Qt.ControlModifier)
assert w.searchFrame.isVisible() and w.repl.isVisible()
w.needle.setText('日落');w.repl.setText('黄昏')
QTest.qWait(320);pump();print('search',w.counter.text())
assert len(w.searchItems)==4
snap('search7')
w.findStep(-1);assert w.index==1 and w.searchPos==3
w.replaceOne.click();pump()
assert len(w.searchItems)==3
with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):w.replaceAll.click()
pump()
assert sum(t.count('黄昏') for t in words())==4 and all('日落' not in t for t in words())
w.history(-1);assert sum(t.count('黄昏') for t in words())==1
w.history(1);w.closeFind();assert sum(t.count('黄昏') for t in words())==4
print('find and replace OK')
op('before',1);assert len(w.doc)==4 and not words()[1]
op('move',1,3);assert len(w.doc)==4 and w.index==3
op('import',3,'表格练习.pdf');assert len(w.doc)==6 and '读书会' in words()[4]
op('prev',4);assert '读书会' in words()[3]
op('next',3);assert '读书会' in words()[4]
op('delete',2);assert len(w.doc)==5 and '读书会' in words()[3]
w.history(-1);assert len(w.doc)==6
w.history(1);assert len(w.doc)==5
w.go(2);assert not words()[2]
a=w.pages.visualItemRect(w.pages.item(0)).center();b=w.pages.visualItemRect(w.pages.item(1)).center()
assert not w.pages.item(0).isHidden()
prev=w.raw
widget_events.mousePress(w.pages.viewport(),Qt.LeftButton,pos=a)
widget_events.mouseMove(w.pages.viewport(),b)
widget_events.mouseRelease(w.pages.viewport(),Qt.LeftButton,pos=b)
pump();assert w.raw!=prev and w.index==1
w.history(-1);assert w.raw==prev;w.go(2);assert not words()[w.index]
print('page tools OK')
from PIL import Image,ImageDraw
im=Image.new('RGBA',(200,100),(0,0,0,0))
ImageDraw.Draw(im).rounded_rectangle((1,1,199,99),radius=30,fill='#287849')
im.save('tmp/insert7.png')
w.armPicture('tmp/insert7.png')
widget_events.mousePress(w.paper,Qt.LeftButton,pos=QPoint(125,125))
widget_events.mouseMove(w.paper,QPoint(625,500))
snap('pic7')
widget_events.mouseRelease(w.paper,Qt.LeftButton,pos=QPoint(625,500));pump()
assert w.mode==6 and w.gesture.obj and len(w.images)==1
r=w.images[0].box
print('picture',r)
assert abs(r.width-400)<.2 and abs(r.y0-150)<.2 and w.page.get_image_info()[0]['has-mask']
w.history(-1);assert not w.images
w.history(1);assert len(w.images)==1
w.armPicture('tmp/insert7.png');w.escapeAction();assert w.picture is None
w.go(0);w.modes[0].click();click(110,110)
w.alignment.setCurrentIndex(2);w.proofreading();snap('alignment7')
assert w.report['align']=='center'
assert w.apply()
b=next(b for b in w.lines if b.text.startswith('周末'))
assert abs((b.box.x0+b.box.x1)/2-300)<1
w.go(3);w.modes[5].click();click(270,186)
w.alignment.setCurrentIndex(3);assert w.apply()
b=next(b for b in w.lines if '自由阅读' in b.text)
assert 349<b.box.x1<354,b
export(w.raw,w.src,'tmp/demo7.pdf')
with pdf.open('tmp/demo7.pdf') as check:
    assert len(check)==5 and len(check[2].get_image_info())==1
    assert sum(p.get_text().count('黄昏') for p in check)==4
print('alignment, image and export OK')
w.resize(975,666);w.modes[0].click();w.findOpen(True);w.needle.setText('黄昏')
w.runSearch();pump();snap('small7');print('small',w.width(),w.height())
assert w.width()<995 and w.replaceAll.isVisible()
w.closeFind()
with pdf.open() as d:
    p=d.new_page()
    p.insert_text((48,97),'Blue blue BLUE',fontname='helv',fontsize=14)
    assert len(ops.locate(p,'blue',True))==1
    h=ops.locate(p,'blue')
    assert len(h)==3
    changed=ops.replace_hits(d.tobytes(),h,'red')
    with pdf.open(stream=changed,filetype='pdf') as other:assert native(other[0])[0].text=='red red red'
    try:ops.page_edit(changed,0,'delete')
    except ValueError:pass
    else:raise AssertionError
print('case + same-line multiple replace OK')



