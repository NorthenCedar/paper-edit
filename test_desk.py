from app import *
import widget_events
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint
import time
app=QApplication([])
app.setStyle('Fusion')
app.styleHints().setColorScheme(Qt.ColorScheme.Light)
app.setStyleSheet(STYLE)
def fail(t):raise AssertionError(str(t))
w=Editor();w.warn=fail
w.setAttribute(Qt.WA_DontShowOnScreen)
w.start('练习册.pdf')
w.show()
app.processEvents()
print('DWM',w.glass,'fonts',len(FONTS),'width',w.width(),w.rail.width())
assert w.glass
assert guess_font(dict(font='ABCDEF+TimesNewRomanPS-BoldItalicMT',flags=18,text='ABC'))=='Times New Roman Bold Italic'
assert guess_font(dict(font='FangSong_GB2312',flags=0,text='标准'))=='仿宋'
assert guess_font(dict(font='SimSun',flags=0,text='标准'))=='宋体'
assert guess_font(dict(font='MicrosoftYaHei-Bold',flags=16,text='标题'))=='微软雅黑 粗体'
def click(x,y):
    widget_events.mouseClick(w.paper,Qt.LeftButton,pos=QPoint(round(x*w.z),round(y*w.z)))
    app.processEvents()
click(113,108)
assert w.active and w.inline.isVisible()
print('caret',w.inline.textCursor().position())
assert w.inline.textCursor().position()==2
cur=w.inline.textCursor();cur.insertText('一起');w.inline.setTextCursor(cur)
assert w.box.toPlainText()=='周末一起去看一场日落'
QTest.keyClick(w.inline,Qt.Key_Z,Qt.ControlModifier)
assert w.box.toPlainText()=='周末去看一场日落'
w.inline.selectAll();ev=QInputMethodEvent();ev.setCommitString('傍晚去看一场日落')
app.sendEvent(w.inline,ev)
assert w.box.toPlainText()=='傍晚去看一场日落'
QTest.keyClick(w.inline,Qt.Key_Return)
assert not w.active and '傍晚去看一场日落' in w.page.get_text(sort=True)
click(180,110)
w.inline.selectAll()
w.inline.insertPlainText('今天去看一场日落')
click(410,125)
assert '今天去看一场日落' in w.page.get_text(sort=True) and not w.active
click(100,110)
w.inline.selectAll();w.inline.insertPlainText('不保存')
w.cancel()
assert '不保存' not in w.page.get_text(sort=True)
w.resize(990,680);app.processEvents();click(130,110);app.processEvents()
w.grab().save('tmp/narrow.png')
print('narrow',w.width(),w.side.width(),w.side.height(),w.inline.geometry(),w.applyBtn.geometry())
w.cancel()
w.lights[2].click();app.processEvents()
assert w.isMaximized()
w.lights[2].click();app.processEvents()
assert not w.isMaximized()
w.lights[1].click();app.processEvents()
assert w.isMinimized()
w.showNormal()
w.saved=w.raw
w.lights[0].click();app.processEvents()
assert not w.isVisible()
print('desk checks passed')
