"""Page-local reflow and UI regressions. All fixtures are generated."""
from pathlib import Path
from engine import pdf,edit,fontpath,native,paragraphs,render,np
import rich

def fixture(panel=False):
    doc=pdf.open()
    p=doc.new_page(width=520,height=500)
    if panel:p.draw_rect((30,30,335,182))
    for y,t in [(60,'A heading'),(90,'The first line of this paragraph stays here.'),
                (105,'Second line.'),(130,'Next paragraph.'),(155,'Last paragraph.')]:
        p.insert_text((46,y),t,fontsize=12 if y!=60 else 15,fontname='Reg' if y!=60 else 'Bld',
                      fontfile=fontpath('Arial' if y!=60 else 'Arial Bold'))
    p.insert_text((380,130),'Other column')
    return doc

def apply(d,b,t,styles=()):
    rep={}
    edit(d,0,b,t,b.family,b.size,b.color,'智能排版',report=rep,styles=styles,allow_continuation=False)
    return rep

def flow():
    with fixture() as d:
        p=d[0];g=paragraphs(native(p),p)
        a=g[1]
        assert len(a.members)==2
        rep=apply(d,a,a.text+' more words'*9)
        assert len(rep['shifted'])==2,rep.keys()
        rows=native(p)
        def baseline(t):
            b=next(b for b in rows if b.text.startswith(t))
            return b.box.y0+b.baseline
        assert baseline('Other')==130 and baseline('Next')>130 and baseline('Last')>155
        assert baseline('Next')>rep['preserved_members'][-1][2].y1+7
        assert len(d)==1
    with fixture(True) as d:
        p=d[0];a=paragraphs(native(p),p)[1]
        try:apply(d,a,a.text+' more words'*12)
        except OverflowError:pass
        else:raise AssertionError('overran panel')

def sections():
    import paragraph_flow as reading
    with fixture() as d:
        p=d[0];lines=[l for l in native(p) if l.box.y1<120]
        b=reading.selection(lines,paragraphs(lines,p))
        assert len(b.sections)==2 and b.text.count('\n')==1
        before=render(p,3)[0]
        rep=apply(d,b,b.text+'a',b.styles)
        assert len(rep['preserved_members'])==3
        assert np.array_equal(before[:94*3],render(p,3)[0][:94*3])

def link():
    with pdf.open() as d:
        p=d.new_page(width=380,height=400)
        url='https://example.org'
        p.insert_text((135,150),url,fontsize=12,fontname='Reg',fontfile=fontpath('Arial'))
        b=native(p)[0]
        p.draw_line((135,151.3),(b.box.x1,151.3),width=.65)
        p.insert_link(dict(kind=pdf.LINK_URI,uri=url,**{'from':b.box}))
        p=d.reload_page(p)
        b=native(p)[0]
        assert b.styles and b.styles[0][2]&rich.UNDERLINE
        t=b.text+'abcdef'
        rep=apply(d,b,t,((0,len(t),rich.UNDERLINE,None),))
        assert rep['rows']==1 and rep['box'].x1>b.box.x1+15
        p=d.reload_page(p)
        assert any(x['uri']==url and x['from'].x1>b.box.x1+15 for x in p.get_links())
        b=native(p)[0]
        assert b.styles[0][2]&rich.UNDERLINE
        t+='abcdefghijklmnopqrs'
        rep=apply(d,b,t,((0,len(t),rich.UNDERLINE,None),))
        assert rep['rows']>=2
        p=d.reload_page(p)
        assert len(p.get_links())==rep['rows']
        assert all(b.styles for b in native(p))
        b=paragraphs(native(p),p)[0]
        assert b.text==t and len(b.members)==2
        apply(d,b,t[:8],((0,8,rich.UNDERLINE,None),))
        p=d.reload_page(p)
        from decorations import rules
        assert len(p.get_links())==1
        assert len(list(rules(p)))==1
        assert list(rules(p))[0].x1<200


def interactions():
    import app as gui
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QColorDialog,QLabel
    import threading
    app=gui.QApplication.instance() or gui.QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(gui.STYLE)
    w=gui.Editor();w.setAttribute(gui.Qt.WA_DontShowOnScreen);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    with fixture() as d:w.openedRaw=w.saved=d.tobytes()
    w.src=Path('tmp/test20.pdf');w.reset(w.saved,0);w.setMode(0)
    app.processEvents()
    assert not w.modes[1].isVisible()
    w.select(42,49,pdf.Rect(35,40,335,119))
    assert len(w.active.sections)==2
    c=w.inline.textCursor();c.setPosition(0);c.setPosition(5,QTextCursor.KeepAnchor);w.inline.setTextCursor(c)
    checked=[]
    def inspect():
        dialog=app.activeModalWidget()
        checked.append((isinstance(dialog,QColorDialog),w.inline.isVisible(),w.inline.textCursor().selectedText(),
                        any('A hea' in label.text() for label in dialog.findChildren(QLabel))))
        dialog.reject()
    QTimer.singleShot(80,inspect)
    w.inkBtn.click()
    assert checked==[(True,True,'A hea',True)] and w.inline.textCursor().selectedText()=='A hea',checked
    w.inline.moveCursor(QTextCursor.End)
    QTest.keyClick(w.inline,gui.Qt.Key_Return,gui.Qt.ShiftModifier)
    w.inline.insertPlainText('manual')
    w.timer.stop();w.preview()
    assert w.inline.toPlainText().endswith('\nmanual') and len(w.inline.rows)==4,w.info.text()
    assert w.apply()
    w.history(-1);assert w.raw==w.saved
    event=threading.Event()
    original=gui.recognize
    def delayed(*args,**kwargs):
        event.wait(2)
        return []
    gui.recognize=delayed
    try:
        w.read(click=(12,10))
        task=w.worker
        assert w.busy
        QTest.keyClick(w,gui.Qt.Key_Escape);app.processEvents()
        assert not w.busy and not w.ocrTarget and w.modes[0].isEnabled()
        w.select(52,58)
        assert w.active
        event.set();QTest.qWait(100)
        assert w.active and not w.busy and task.isFinished()
        w.cancel()
    finally:
        event.set();w.waitReaders();gui.recognize=original
        w.saved=w.raw;w.close()

if __name__=='__main__':
    flow();sections();link();interactions()
    print('v20 OK')
