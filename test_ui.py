import os
import faulthandler,time; faulthandler.dump_traceback_later(180, exit=True)
from app import *
import widget_events
from PySide6.QtTest import QTest
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
win=Editor()
def fail(msg):raise ValueError(msg)
win.warn=fail
win.setAttribute(Qt.WA_DontShowOnScreen);win.show();win.start('练习册.pdf')
def snap(n):
    QTest.qWait(400)
    for _ in range(1700):
        app.processEvents();time.sleep(.02)
        if not win.job:break
    win.grab().save('tmp/'+n+'.png')
snap('start')
print(win.lines[2],win.hit(110,105))
widget_events.mouseClick(win.paper,Qt.LeftButton,pos=QPointF(135,135).toPoint())
assert win.active
win.box.setPlainText('周末去看一场晚霞')
snap('edit')
print(win.info.text())
print('applying');assert win.apply()
assert '晚霞' in win.page.get_text(sort=True) and '一场日落' not in win.page.get_text(sort=True)
win.history(-1)
assert '一场日落' in win.page.get_text(sort=True)
win.history(1)
print('starting ocr');win.select(100,218);print('queued')
for i in range(300):
    app.processEvents();time.sleep(.05)
    if not win.busy:break
print(win.status.text(),win.active)
assert win.active and '湖畔' in win.active.text
win.box.setPlainText('山水之间')
snap('image')
print('applying');assert win.apply()
win.setMode(2)
win.select(100,564,pdf.Rect(42,533,148,569))
for i in range(350):
    app.processEvents();time.sleep(.05)
    if not win.busy:break
print(win.active)
assert win.active and '出行清单' in win.active.text
win.box.setPlainText('活动安排');snap('outline')
assert win.apply()
win.setMode(1);win.select(140,453)
win.flow.setCurrentIndex(1);win.box.setPlainText('这是一段用于测试增加新页面与跨页换行的中文文字。'*100+'这是结束标记')
snap('long')
print('applying');assert win.apply()
assert len(win.doc)>2
assert '结束标记' in ''.join(p.get_text(sort=True) for p in win.doc).replace('\n','')
win.go(len(win.doc)-1)
win.read()
for i in range(300):
    app.processEvents();time.sleep(.05)
    if not win.busy:break
print([b.text for b in win.ocr])
assert win.ocr
win.begin(next(b for b in win.ocr if '湖边的信' in b.text));win.box.setPlainText('三月的湖边来信');snap('scan03')
print('applying');assert win.apply()
export(win.raw,win.src,'tmp/result.pdf')
print('UI checks passed')



