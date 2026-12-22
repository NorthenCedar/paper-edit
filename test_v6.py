import faulthandler
from app import *
import widget_events
from PySide6.QtTest import QTest
faulthandler.dump_traceback_later(100,exit=True)
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
errors=[]
w.warn=lambda msg:errors.append(str(msg))
def start(name):
    w.saved=w.raw;w.start(name);app.processEvents();assert not errors,errors
def at(x,y):return QPoint(round(x*w.z),round(y*w.z))
def drag(a,b):
    widget_events.mouseMove(w.paper,at(*a),Qt.NoButton)
    widget_events.mousePress(w.paper,Qt.LeftButton,pos=at(*a))
    widget_events.mouseMove(w.paper,at(*b))
    widget_events.mouseRelease(w.paper,Qt.LeftButton,pos=at(*b))
    app.processEvents()
    assert not errors,errors
def snap(name):
    app.processEvents();w.grab().scaledToWidth(1130,Qt.SmoothTransformation).save('tmp/'+name+'.png')
def spans(page):
    return [s for b in page.get_text('dict',flags=0)['blocks'] for l in b.get('lines',[]) for s in l['spans']]
def check(page):
    ss=spans(page)
    selected=[s for s in ss if s['color']==0xc23a23]
    print('styled',[(s['text'],s['font']) for s in selected])
    assert ''.join(s['text'] for s in selected)=='白色的小桥'
    assert all(s['flags']&16 for s in selected)
def select(editor,l,r):
    cur=editor.textCursor();cur.setPosition(l);cur.setPosition(r,QTextCursor.KeepAnchor);editor.setTextCursor(cur)
start('练习册.pdf')
drag((442,452),(78,477))
assert w.inline.textCursor().selectedText()=='白色的小桥'
QTest.keyClick(w.inline,Qt.Key_B,Qt.ControlModifier)
print(text_format.styles(w.box))
assert text_format.styles(w.box)==((28,33,True,None),)
w.applyStyle('color',0xc23a23)
assert not w.unchanged()
QTest.qWait(350);app.processEvents()
print(w.report,w.info.text())
assert not w.timer.isActive() and w.report['rows']==2
assert w.sample.isVisible() and w.previewPic.cacheKey()!=w.base.cacheKey()
w.expandSample();assert w.largeSample.isVisible()
snap('style6')
w.largeSample.hide()
assert w.apply(),errors
check(w.page)
export(w.raw,w.src,'tmp/style6.pdf')
start('tmp/style6.pdf')
check(w.page)
w.select(120,456)
print('readback',w.active.styles)
assert w.unchanged()
w.box.setFocus();app.processEvents();select(w.box,0,2);print('active surface',w.selectionEditor() is w.box)
assert w.selectionEditor() is w.box;w.applyStyle('color',0x126435)
assert w.apply()
check(w.page)
assert any(s['color']==0x126435 for s in spans(w.page))
w.modes[6].click()
old=w.raw
drag((100,105),(146,105))
assert w.raw!=old,w.status.text()
title=next(a for a in w.lines if '日落' in a.text and '周末' in a.text)
print('moved title',title.box)
assert abs(title.box.x0-94)<1
orig=w.page.get_image_info(xrefs=True)[0]
drag((200,220),(200,220))
assert w.gesture.obj.kind=='image'
snap('image6')
drag((550,352),(450,318))
a=w.page.get_image_info(xrefs=True)[0];r=pdf.Rect(a['bbox'])
print('scaled image',r)
assert a['digest']==orig['digest'] and abs(r.width-400)<1
drag((200,220),(250,230))
new=pdf.Rect(w.page.get_image_info(xrefs=True)[0]['bbox'])
assert abs(new.x0-100)<1 and abs(new.y0-192)<1,w.status.text()
hold=w.raw
drag((200,220),(200,126))
assert w.raw is hold and '重叠' in w.status.text(),w.status.text()
w.history(-1);assert abs(w.page.get_image_info(xrefs=True)[0]['bbox'][0]-50)<1
w.history(1);assert w.raw==hold
check(w.page)
export(w.raw,w.src,'tmp/moved6.pdf')
start('表格练习.pdf');w.modes[5].click()
for i in [0,1]:
    w.go(i)
    drag((195,185),(218,185))
    print('column',w.cellRects[0],w.status.text())
    assert abs(w.cellRects[0].x1-217)<1.5
    drag((115,208),(115,217))
    print('row',w.cellRects[3])
    assert abs(w.cellRects[3].y1-216)<1.5
    assert len(w.cellRects)==15
    w.history(-1);assert abs(w.cellRects[3].y1-207)<1
    w.history(1)
    if not i:assert '自由阅读' in w.page.get_text()
export(w.raw,w.src,'tmp/grids6.pdf')
print('v6 GUI + PDF checks passed')


