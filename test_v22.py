"""Regression tests for direct table editing and Chinese IME on raster pages."""
from types import SimpleNamespace
from pathlib import Path
from PySide6.QtGui import QInputMethodEvent,QTextCursor
from PySide6.QtTest import QTest
from app import Editor,QApplication,Qt,STYLE
from engine import pdf,render,recognize,np,cells

def preview(w):
    w.timer.stop();w.preview()
    for i in range(1800):
        if not w.job:break
        QTest.qWait(20)
    assert not w.job and w.applyBtn.isEnabled() and not w.layoutBlocked,w.info.text()
    assert w.inline.mapped(),w.info.text()

def table(w):
    w.start('表格练习.pdf')
    w.select(120,186)
    assert w.mode==0 and w.active.cell is not None and w.active.text=='09:00'
    assert not w.inline.textCursor().hasSelection()
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertPlainText('a'*18)
    preview(w)
    assert w.report['rows']==2 and w.report['size']==14,w.report
    assert w.inline.rows[-1].stops[-1][0]==23
    assert w.apply()
    assert len(cells.locate(w.page))==15
    assert '09:00'+'a'*18 in ''.join(w.page.get_text(clip=cells.locate(w.page)[3],sort=True).split())
    w.select(115,179)
    assert w.active.cell and w.active.text.replace('\n','')=='09:00'+'a'*18
    w.paperClick(269,185)
    assert w.active.text=='自由阅读' and w.active.cell
    QTest.keyClick(w.inline,Qt.Key_Tab)
    assert w.active.text=='阅览室'
    w.cancel();w.history(-1)
    assert 'a'*10 not in w.page.get_text()

def scan(w,case):
    w.start('练习册.pdf');w.go(1)
    area=pdf.Rect(40,268,458,401)
    blocks=recognize(*render(w.page,2.2,area),area,True)
    assert len(blocks)==3,[b.text for b in blocks]
    w.area=area;w.clickpoint=w.readCell=None;w.worker=SimpleNamespace(wait=lambda:None)
    w.recognized(blocks,None)
    assert w.active.region_lines and w.inline.mapped()
    editor=w.inline
    start=editor.toPlainText()
    before=render(w.page,2)[0]
    if case=='ime':
        rect=editor.cursorRect()
        QApplication.sendEvent(editor,QInputMethodEvent('nihao',[]))
        assert editor.mapped() and editor.cursorRect().top()==rect.top()
        assert w.pic is w.base and editor.toPlainText()==start
        commit=QInputMethodEvent();commit.setCommitString('你好')
        QApplication.sendEvent(editor,commit)
        assert editor.toPlainText()==start+'你好'
        preview(w)
    if case=='blocked':
        editor.insertPlainText('测试'*130)
        w.timer.stop();w.preview()
        assert w.layoutBlocked and not w.applyBtn.isEnabled()
        assert not editor.mapped() and editor.toPlainText().endswith('测试'*130)
        capture=w.paper.grab().toImage()
        scale=capture.width()/w.page.rect.width
        pixels=[capture.pixelColor(round(x*scale),round(y*scale)).name()
                for x in range(55,385,4) for y in range(287,375,3)]
        assert pixels.count('#fff9eb')>len(pixels)*.45
        assert w.raw==w.saved
        w.flow.setCurrentText('适应原框');preview(w)
        assert w.apply() and len(w.doc)==2
        assert w.page.get_text().count('测')>=130
        w.history(-1)
    if case=='middle':
        cur=editor.textCursor()
        cur.movePosition(QTextCursor.Left,QTextCursor.MoveAnchor,3);editor.setTextCursor(cur)
        editor.insertPlainText('明'*23)
        preview(w)
        assert len(editor.rows)>=4 and editor.rows[-1].stops[-1][0]==len(start)+23
        assert w.apply()
        assert w.page.get_text().count('明')>=23
        after=render(w.page,2)[0]
        assert np.array_equal(before[:710],after[:710]) and np.array_equal(before[850:],after[850:])
        w.history(-1)
    if case=='wrap':
        editor.insertPlainText('明'*25)
        preview(w)
        assert editor.rows[0].stops[0][0]==0 and editor.rows[0].stops[-1][0]==len(start.splitlines()[0])
        assert len(editor.rows)>=4 and editor.rows[-1].stops[-1][0]==len(start)+25
        assert editor.rows[-1].top>editor.rows[-2].bottom
        assert w.apply()
        after=render(w.page,2)[0]
        assert np.array_equal(before[:710],after[:710])
        assert np.array_equal(before[850:],after[850:])
        assert w.page.get_text().count('明')>=25
        assert len(w.doc)==2
        from engine import export
        export(w.raw,w.src,'tmp/saved22.pdf')
        with pdf.open('tmp/saved22.pdf') as saved:
            w.reset(saved.tobytes(),1)
        w.select(75,391)
        assert w.active and w.active.text.replace('\n','')==start.splitlines()[-1]+'明'*25
        editor.moveCursor(QTextCursor.End)
        editor.insertPlainText('月');preview(w)
        assert w.apply() and w.page.get_text().count('明')==25 and '月' in w.page.get_text()
        assert np.array_equal(after[:750],render(w.page,2)[0][:750])
        w.history(-1)
        w.history(-1)
        assert np.array_equal(before,render(w.page,2)[0])
    w.cancel()

if __name__=='__main__':
    import sys
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    for name in sys.argv[1:] or ('table','ime','wrap','middle','blocked'):
        if name=='table':table(w)
        else:scan(w,name)
        print(name,'OK')
    w.saved=w.raw;w.close()
    print('v22 OK')
