from app import *
import time
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
warnings=[];w.warn=lambda e:warnings.append(str(e))
w.start('练习册.pdf')
w.go(1);w.read()
def idle():
    for i in range(1000):
        app.processEvents()
        if not w.busy and not w.job:break
        time.sleep(.03)
    assert not warnings and not w.busy and not w.job,warnings
idle()
print([(b.text[:6],len(b.members)) for b in w.scanGroups])
w.select(102,220)
assert w.active.members and '这是一张' in w.active.text
w.inline.selectAll()
w.inline.insertPlainText('这是扫描件上的新段落。\n仍然可以在纸上连续输入。')
w.proofreading();idle()
print(w.report)
assert w.report['rows']==2
assert w.apply()
export(w.raw,w.src,'tmp/scan5.pdf')
assert '连续输入' in w.page.get_text()
print('scan paragraph OK')
