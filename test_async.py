from app import *
import time
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
def fail(msg):raise AssertionError(msg)
w=Editor();w.warn=fail;w.setAttribute(Qt.WA_DontShowOnScreen);w.show();w.start('练习册.pdf')
def wait():
    for i in range(2000):
        app.processEvents()
        if not w.job:return
        time.sleep(.025)
    raise RuntimeError('timeout')
def selection():
    w.begin(Block(pdf.Rect(76,208,189,240),'湖畔漫步',27,'微软雅黑 粗体',0x133f41,'ocr'))
    w.box.setPlainText('开怀大笑')
selection();w.bg.setCurrentText('AI 笔画')
w.proofreading()
assert w.job
w.cancel()
selection()
w.proofreading()
assert w.job
wait()
assert w.patchKey() in w.patches
assert w.patches[w.patchKey()][1]=='底色拟合'
ref=w.patches[w.patchKey()][0]
w.box.setPlainText('开心快乐')
w.proofreading()
assert w.job is None and w.patches[w.patchKey()][0] is ref
assert w.apply()
selection();w.box.setPlainText('出发看海');w.apply()
wait()
assert not w.active
print('cancellation, stale data, reuse and queued apply OK')
