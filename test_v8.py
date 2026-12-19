from app import *
from PySide6.QtTest import QTest
from unittest.mock import patch
import time,faulthandler
from search_review import Review
faulthandler.dump_traceback_later(155,exit=True)
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
errors=[];w.warn=lambda e:errors.append(str(e))
def wait():
    for _ in range(3000):
        app.processEvents()
        if not (w.visualJob or w.searching or w.searchTimer.isActive() or w.searchBatch.isActive()):break
        time.sleep(.01)
    assert not w.visualJob and not w.searching and not errors,(errors,w.searchNote.text())
    assert not w.failedPages,w.failedPages
def search(t):
    w.needle.setText(t);w.runSearch();wait()
    print(t,[(m.page,m.block.kind,m.block.text[:14]) for m in w.searchItems],w.searchNote.text())
def review(yes,name=None):
    saw=[]
    def inspect():
        dlg=app.activeModalWidget()
        if not isinstance(dlg,Review) or not dlg.apply.isEnabled():
            QTimer.singleShot(40,inspect);return
        saw.append(True)
        if name:dlg.grab().save('tmp/'+name+'.png')
        if len(dlg.hits)>1:
            dlg.next.click()
            assert dlg.pos==1
            if name:dlg.grab().save('tmp/'+name+'-2.png')
        (dlg.apply if yes else dlg.back).click()
    QTimer.singleShot(10,inspect)
    w.replaceAll.click();assert saw,(errors,w.searchNote.text())
w.start('练习册.pdf');w.findOpen(True)
assert w.visualOn.isChecked()
w.needle.setText('日落');w.runSearch()
assert w.searching and not w.replaceAll.isEnabled() and len(w.searchItems)==2
w.needle.setText('湖畔漫步');w.runSearch()
w.go(1);assert w.index==1;wait()
assert len(w.searchItems)==2 and len(w.visualCache)==2
search('出行清单');assert len(w.searchItems)==2
search('湖边');assert len(w.searchItems)==1
w.repl.setText('远方')
w.grab().scaledToWidth(1080,Qt.SmoothTransformation).save('tmp/search8.png')
before=w.raw
review(False,'before8');assert w.raw is before
review(True);wait()
assert '远方' in w.doc[1].get_text()
assert not w.searchItems
search('一封');assert len(w.searchItems)==1,[(b.text,tuple(b.box)) for b in w.visualCache[1]]
search('远方');assert len(w.searchItems)==1
search('出行清单');w.repl.setText('旅行攻略');review(True,'mixed8');wait()
assert not w.searchItems
search('旅行攻略');assert len(w.searchItems)==2
export(w.raw,w.src,'tmp/gui8.pdf')
w.history(-1);w.closeFind();wait();assert '旅行攻略' not in w.doc[0].get_text()
w.history(-1);assert w.raw is before
print('mixed, review, cancellation, re-search, undo OK')
w.saved=w.raw;w.start('表格练习.pdf');w.resize(975,666);w.findOpen(True);search('自由阅读')
assert len(w.searchItems)==2 and w.width()<995
w.repl.setText('独立阅读');w.grab().save('tmp/narrow8.png')
review(True,'grid8');wait()
assert all('独立阅读' in p.get_text() for p in w.doc)
export(w.raw,w.src,'tmp/grid8.pdf')
w.saved=w.raw;w.closeFind();w.start('练习册.pdf')
w.findOpen();w.needle.setText('木桥');w.runSearch()
assert w.visualJob
w.closeFind();w.start('表格练习.pdf');w.findOpen();search('湖边')
assert not w.searchItems
print('switched document while OCR running OK')
w.close()
