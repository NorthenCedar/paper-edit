"""Synthetic fixed-line typing tests: cursor advance and untouched prefix."""
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtTest import QTest
from app import Editor,QApplication,Qt,STYLE
from engine import pdf,native,render,export,edit,np,font
from test_v16 import sheet,AREA,TEXT
import region_edit

def preview(w):
    w.timer.stop()
    w.preview()
    for _ in range(800):
        if not w.job:break
        QTest.qWait(20)
    assert not w.job and w.inline.mapped() and w.applyBtn.isEnabled(),w.info.text()
    return w.inline.cursorRect().x()

def run():
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    errors=[];w.warn=lambda e:errors.append(str(e))
    for kind,single,drop in [('image',False,True),('image',False,False),('hidden',True,True),
                             ('vector',False,False),('image',True,False),('vector',False,True)]:
        d,blocks=sheet(kind)
        with d:Path('tmp/input17.pdf').write_bytes(d.tobytes())
        w.start('tmp/input17.pdf');app.processEvents();w.setMode(2)
        before=render(w.page,4)[0]
        if kind=='vector':w.select(20,25,AREA)
        else:
            w.area=blocks[-1].box if single else AREA
            w.readCell=w.clickpoint=None
            w.worker=SimpleNamespace(wait=lambda:None)
            w.recognized(blocks[-1:] if single else blocks,None)
        app.processEvents()
        assert w.inline.toPlainText().endswith(TEXT)
        if drop:
            QTest.keyClick(w.inline,Qt.Key_Backspace);preview(w)
        x0=w.inline.cursorRect().x()
        positions=[x0]
        for c in '  aaaaaaa':
            QTest.keyClick(w.inline,Qt.Key_Space if c==' ' else Qt.Key_A)
            x=preview(w)
            assert x>positions[-1]+1,(kind,single,drop,c,positions,x,w.info.text())
            positions.append(x)
        print(kind,single,drop,positions)
        assert w.inline.toPlainText().endswith('  aaaaaaa')
        assert not w.patches
        QTest.keyClick(w.inline,Qt.Key_Left)
        assert abs(w.inline.cursorRect().x()-positions[-2])<=1,(w.inline.cursorRect().x(),w.inline.textCursor().position(),w.inline.rows[-1].stops[-4:],w.inline.width())
        QTest.keyClick(w.inline,Qt.Key_Right)
        assert w.apply(),errors
        export(w.raw,w.src,'tmp/out17.pdf')
        with pdf.open('tmp/out17.pdf') as saved:
            after=render(saved[0],4)[0]
            assert np.array_equal(before[:,:4*(227 if drop else 232)],after[:,:4*(227 if drop else 232)])
            assert np.array_equal(before[:4*77],after[:4*77])
            assert after[4*80:4*94,4*237:4*270].min()<150
            assert 'aaaaaaa' in saved[0].get_text()
            expected=(TEXT[:-1] if drop else TEXT)+'  aaaaaaa'
            assert any(l.text==expected for l in native(saved[0])),[l.text for l in native(saved[0])]
        w.history(-1)
        assert np.array_equal(before,render(w.page,4)[0])
        w.saved=w.raw
    w.close()
    assert not errors,errors

if __name__=='__main__':
    run()
    print('v17 OK')
