"""Exercise the scanned table and IME inside a genuine PaperEdit window."""
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtGui import QInputMethodEvent,QTextCursor
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from app import Editor,QApplication,STYLE,pix
from engine import render,recognize,cells,np,pdf
from test_v22 import preview

def scan(w,items):
    w.start('表格练习.pdf');w.go(1)
    w.area=w.clickpoint=w.readCell=None;w.worker=SimpleNamespace(wait=lambda:None)
    w.recognized(items,None)
    QApplication.processEvents()

def grid(w):
    before=render(w.page,2)[0]
    w.select(123,186)
    assert w.active.kind=='ocr' and w.active.cell==w.cellRects[3],w.active
    assert w.inline.mapped() and not w.inline.textCursor().hasSelection()
    c=w.inline.textCursor();c.setPosition(4);w.inline.setTextCursor(c)
    w.inline.insertPlainText('   '+'q'*15)
    assert w.scanDraft and len(w.inline.rows)==2
    w.paper.grab()
    preview(w)
    QTest.keyClick(w.inline,Qt.Key_Backspace)
    preview(w)
    w.inline.insertPlainText('q')
    preview(w)
    expected=w.previewPic.toImage()
    assert w.report['rows']==2 and w.inline.mapped(),w.report
    assert all(w.active.cell.x0<=x<=w.active.cell.x1 for r in w.inline.rows for _,x in r.stops)
    assert w.apply()
    assert expected==pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()
    after=render(w.page,2)[0]
    assert len(cells.locate(w.page))==15
    assert np.array_equal(before[:330],after[:330]) and np.array_equal(before[414:],after[414:])
    assert np.array_equal(before[:,390:],after[:,390:])
    assert '09:0'+'q'*15+'0' in ''.join(w.page.get_text(sort=True).split())
    w.history(-1)
    assert np.array_equal(render(w.page,2)[0],before)

def ime(w):
    for pt in ((55,384),(115,186)):
        w.select(*pt)
        e=w.inline;e.moveCursor(QTextCursor.End)
        old=w.box.toPlainText()
        r=e.cursorRect()
        for s in ['w','w'*14,'w'*120]:
            QApplication.sendEvent(e,QInputMethodEvent(s,[]))
            QApplication.processEvents()
            assert w.paper._active_frame().contains(e.compositionRect())
            assert e.cursorRect()==r and w.box.toPlainText()==old
            if w.active.cell:
                assert e.compositionRect().width()<=w.active.cell.width*w.z
                if len(s)>1:
                    cursor=e.cursorRect().translated(e.viewport().mapTo(w.paper,QPoint()))
                    assert not e.compositionRect().intersects(cursor), (cursor,e.compositionRect())
            w.paper.grab()
        QApplication.sendEvent(e,QInputMethodEvent('',[]))
        assert e.cursorRect()==r and w.box.toPlainText()==old and not e.composing
        w.cancel()

def typing(w):
    w.select(55,384)
    editor=w.inline;editor.moveCursor(QTextCursor.End)
    for _ in range(3):
        for key in ('明','月','光',None,None,None):
            x=editor.cursorRect().left()
            if key:editor.insertPlainText(key)
            else:QTest.keyClick(editor,Qt.Key_Backspace)
            assert (editor.cursorRect().left()-x)*(1 if key else -1)>2
    assert w.unchanged()
    QTest.keyClick(editor,Qt.Key_Backspace)
    assert w.scanDraft and editor.cursorRect().left()<x
    w.paper.grab()
    preview(w)
    editor.insertPlainText(w.active.text[-1])
    assert w.unchanged()
    editor.insertPlainText('好好学习');preview(w)
    assert w._ocrScratch
    with pdf.open(stream=w._ocrScratch[1],filetype='pdf') as scratch:
        assert not scratch[0].get_text()
    editor.insertPlainText('天天向上');preview(w)
    QTest.keyClick(editor,Qt.Key_Backspace);preview(w)
    old=w.previewPic.toImage()
    assert w.apply() and w.page.get_text().count('好好学习')==1
    assert w._ocrScratch is None
    assert old==pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()
    w.history(-1)

if __name__=='__main__':
    import sys
    app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1330,840);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    with pdf.open('表格练习.pdf') as d:items=recognize(*render(d[1],2),d[1].rect)
    for name in sys.argv[1:] or ['grid','ime','typing']:
        scan(w,items);globals()[name](w)
        print(name,'OK')
    w.saved=w.raw;w.close()
    print('v23 OK')
