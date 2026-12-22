"""End-to-end editing and fixed-footprint table checks."""
import time,faulthandler
from app import *
import widget_events
from PySide6.QtTest import QTest
from unittest.mock import patch
faulthandler.dump_traceback_later(125,exit=True)
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
warnings=[]
w.warn=lambda e:warnings.append(str(e))
def idle():
    for _ in range(1700):
        app.processEvents()
        if not w.busy and not w.job:break
        time.sleep(.025)
    assert not w.busy and not w.job
    assert not warnings,warnings
def at(x,y):return QPoint(round(x*w.z),round(y*w.z))
def click(x,y):
    widget_events.mouseClick(w.paper,Qt.LeftButton,pos=at(x,y))
    idle()
def grab(name):
    app.processEvents()
    w.grab().scaledToWidth(1120,Qt.SmoothTransformation).save('tmp/'+name+'.png')
def key(k,mods=Qt.NoModifier):
    QTest.keyClick(w.inline,k,mods);idle()
def start(path):
    w.saved=w.raw;w.start(path);idle()
def command(name):
    assert w.tableButtons[name].isEnabled()
    with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
        w.tableButtons[name].click();idle()
start('练习册.pdf')
click(78,477)
print('cursor',w.inline.textCursor().position(),w.inline.document().lineCount())
assert w.active.members and w.inline.textCursor().position()==33
grab('para5')
w.focusBtn.click();idle();assert not w.side.isVisible() and w.inline.isVisible()
key(Qt.Key_Left);key(Qt.Key_Left);key(Qt.Key_Backspace)
assert '白色小桥' in w.box.toPlainText()
key(Qt.Key_Z,Qt.ControlModifier)
assert '白色的小桥' in w.box.toPlainText()
key(Qt.Key_Return)
assert '白色的\n小桥' in w.box.toPlainText()
w.focusBtn.click();idle();assert w.side.isVisible()
w.cancel()
widget_events.mousePress(w.paper,Qt.LeftButton,pos=at(442,452))
widget_events.mouseMove(w.paper,at(78,477))
widget_events.mouseRelease(w.paper,Qt.LeftButton,pos=at(78,477));idle()
print('selected',w.inline.textCursor().selectedText())
assert w.inline.textCursor().selectedText()=='白色的小桥'
ev=QInputMethodEvent();ev.setCommitString('木桥')
app.sendEvent(w.inline,ev)
assert '在木桥旁' in w.box.toPlainText()
key(Qt.Key_Return,Qt.ControlModifier);assert not w.active
assert '在木桥旁' in ''.join(w.page.get_text(sort=True).split())
w.history(-1)
w.autoBtn.click();click(78,477);assert not w.active.members and w.active.text.startswith('小桥')
w.cancel();w.autoBtn.click();click(100,651);assert w.active.kind=='add'
w.inline.insertPlainText('纸面自由输入');key(Qt.Key_Return,Qt.ControlModifier)
assert '纸面自由输入' in w.page.get_text()
w.history(-1)
click(88,454);w.inline.selectAll()
w.inline.insertPlainText('沿着湖边的小路一直往前走，到树下坐一会儿。')
key(Qt.Key_Return)
w.inline.insertPlainText('远处传来鸟鸣，湖面慢慢变成了金色。')
key(Qt.Key_Return,Qt.ControlModifier)
assert '远处传来鸟鸣' in w.page.get_text()
export(w.raw,w.src,'tmp/paragraph5.pdf')
print('paper editing OK')
start('表格练习.pdf')
w.modes[5].click();click(260,188)
assert w.active.text=='自由阅读'
command('下插行');assert len(w.cellRects)==18 and w.active.kind=='add'
w.inline.insertPlainText('午间交流')
command('右插列');assert len(w.cellRects)==24 and w.active.kind=='add'
w.inline.insertPlainText('带上绘本')
key(Qt.Key_Return);assert '带上绘本' in w.page.get_text()
w.resize(975,670);click(335,211);grab('small5')
assert w.active.text=='带上绘本'
assert w.width()<=990 and w.tableButtons['删列'].isVisible()
command('删列');assert len(w.cellRects)==18 and '带上绘本' not in w.page.get_text()
assert '午间交流' in w.page.get_text()
click(265,213);command('删行')
assert len(w.cellRects)==15 and '午间交流' not in w.page.get_text()
w.history(-1);assert len(w.cellRects)==18
w.history(1);assert len(w.cellRects)==15
click(260,188);command('上插行');assert w.active.kind=='add'
w.inline.insertPlainText('早读');command('左插列')
assert len(w.cellRects)==24
w.cancel();w.nextPage.click();idle()
click(255,186);command('下插行');assert w.active.kind=='add'
w.inline.insertPlainText('扫码签到');command('右插列');w.cancel()
assert len(w.cellRects)==24
export(w.raw,w.src,'tmp/structure5.pdf')
with pdf.open('tmp/structure5.pdf') as d,pdf.open('表格练习.pdf') as orig:
    for i in range(2):
        assert len(cells.locate(d[i]))==24
        before,after=[render(q[i],2)[0] for q in (orig,d)]
        assert np.array_equal(before[:230],after[:230])
        assert np.array_equal(before[690:],after[690:])
    assert '自由阅读' in d[0].get_text() and '早读' in d[0].get_text() and '扫码签到' in d[1].get_text()
print('grid changes OK')
with pdf.open() as d:
    p=d.new_page(width=500,height=500)
    for j in (0,1):
        for k,line in enumerate(['This is the first line','and here is another.','1. List item','2. Next item']):
            p.insert_text((15+230*j,32+k*16),line,fontsize=12)
    groups=paragraphs(native(p),p)
    print([a.text for a in groups])
    assert len(groups)==6 and sum(bool(g.members) for g in groups)==2
    p.draw_line((5,36),(480,36))
    assert len(paragraphs(native(p),p))==8
print('multi-column and rule isolation OK')
