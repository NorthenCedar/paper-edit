"""Synthetic regressions for rule geometry, reversible ink previews and fit choices."""
from pathlib import Path
import pymupdf as pdf
import decorations,rich,cells
from engine import native,edit,fontpath,paragraphs,render,np
from test_v20 import fixture,apply


def rules():
    for rectangle in (True,False):
        with pdf.open() as d:
            p=d.new_page(width=345,height=280)
            p.insert_text((53,110),'example.test',fontname='R',fontfile=fontpath('Arial'),fontsize=12)
            b=native(p)[0]
            if rectangle:
                p.draw_rect((53,111.71,b.box.x1,112.59),color=None,fill=(0,0,0))
            else:p.draw_line((53,112.15),(b.box.x1,112.15),width=.88)
            for t in ('example.atest','example.test','example.test'+'ab'*22,'example'):
                p=d.reload_page(p)
                b=paragraphs(native(p),p)[0]
                assert b.styles and b.styles[0][2]&4
                rep=apply(d,b,t,[(0,len(t),4,None)])
                h=list(decorations.rules(p))
                assert len(h)==rep['rows'],(h,rep)
                for r,(_,_,box) in zip(h,rep['preserved_members']):
                    offset=(r.y0+r.y1)/2-box.y0-b.baseline
                    assert abs(offset-2.15)<.01 and abs(r.height-.88)<.01,(offset,r.height)
                assert len(d)==1


def inks():
    import app as gui
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QColor,QTextCursor
    from PySide6.QtWidgets import QLabel
    from PySide6.QtTest import QTest
    app=gui.QApplication.instance() or gui.QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(gui.STYLE)
    w=gui.Editor();w.setAttribute(gui.Qt.WA_DontShowOnScreen);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    with fixture() as d:w.openedRaw=w.saved=d.tobytes()
    w.src=Path('tmp/test21.pdf');w.reset(w.saved,0);w.setMode(0)
    app.processEvents();w.select(75,89);app.processEvents()
    def count():
        image=w.pic.toImage()
        scale=image.width()/w.page.rect.width
        return sum(1 for y in range(int(72*scale),int(112*scale)) for x in range(int(41*scale),int(270*scale))
                   if image.pixelColor(x,y).red()>180 and image.pixelColor(x,y).green()<65)
    for partial in (True,False):
        cur=w.inline.textCursor()
        cur.setPosition(0)
        if partial:cur.setPosition(9,QTextCursor.KeepAnchor)
        w.inline.setTextCursor(cur)
        state=w.draftState()
        back=len(w.draftBack)
        for accept in (False,True):
            seen=[]
            def check():
                dlg=app.activeModalWidget()
                dlg.setCurrentColor(QColor('#ff0000'))
                QTest.qWait(135)
                seen.append(count())
                dlg.setCurrentColor(QColor('#0044ee'))
                QTest.qWait(125)
                seen.append(count())
                if accept:dlg.accept()
                else:dlg.reject()
            QTimer.singleShot(50,check)
            w.inkBtn.click()
            app.processEvents()
            assert seen[0]>5 and seen[1]==0,seen
            assert w.raw==w.saved and len(w.draftBack)==back+int(accept)
            if accept:
                assert w.draftState()!=state
                w.undoEdit(-1)
            assert w.draftState()[:-2]==state[:-2]
    w.cancel()
    w.select(65,88)
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertPlainText(' more text'*175)
    w.timer.stop();w.preview()
    assert w.layoutBlocked
    def select_policy():
        from PySide6.QtWidgets import QComboBox,QPushButton
        dlg=app.activeModalWidget()
        combos=dlg.findChildren(QComboBox)
        selector=next(c for c in combos if c.findData('自动续页')>=0)
        selector.setCurrentIndex(selector.findData('自动续页'))
        use=next(btn for btn in dlg.findChildren(QPushButton) if btn.text()=='采用方案')
        seen.append(use.isEnabled())
        if use.isEnabled():use.click()
        else:dlg.reject()
    QTimer.singleShot(180,select_policy)
    w.proof.click()
    assert seen[-1] and w.flow.currentText()=='自动续页' and w.raw==w.saved
    assert w.apply() and len(w.doc)>1
    w.history(-1);assert w.raw==w.saved
    w.close()



def arrangements():
    from engine import edit
    def attempt(d,b,t,policy):
        rep={}
        sz,n=edit(d,0,b,t,b.family,b.size,b.color,policy,report=rep,allow_continuation=policy=='自动续页')
        assert abs(sz-b.size)<.1
        return rep
    with pdf.open() as d:
        p=d.new_page(width=370,height=240)
        p.draw_rect((34,100,330,226),color=(.4,.6,.4),fill=(.94,.99,.94),radius=.12)
        p.insert_text((50,124),'Keep this heading',fontsize=15)
        p.insert_text((50,207),'Edit me',fontsize=12)
        b=native(p)[1]
        t='Edit me and keep this extra description inside the green card. '*2
        before=render(p,2)[0]
        rep=attempt(d,b,t,'借用留白')
        assert rep['box'].y0<b.box.y0 and rep['box'].y0>130 and rep['box'].y1<225
        after=render(p,2)[0]
        assert np.array_equal(before[:260],after[:260])
        assert np.array_equal(before[450:],after[450:])
        assert len(d)==1
        assert ''.join(t.split()) in ''.join(p.get_text(sort=True).split())
    with pdf.open() as d:
        p=d.new_page(width=380,height=360)
        for y in (50,80,156,206):p.draw_line((40,y),(340,y),width=.8)
        for x in (40,190,340):p.draw_line((x,50),(x,206),width=.8)
        for y in (70,115,185):
            p.insert_text((55,y),'Field',fontsize=12)
            p.insert_text((210,y),'Other',fontsize=12)
        p.insert_text((40,245),'Unchanged footer',fontsize=12)
        before=render(p,3)[0]
        rects=cells.locate(p)
        b=cells.block_at(rects[0],native(p))
        t='a longer field which needs three lines to fit in the table'
        rep=attempt(d,b,t,'借用行高')
        changed=cells.locate(p)
        assert len(changed)==len(rects)==6 and changed[0].height>rects[0].height+5
        assert abs(changed[-1].y1-rects[-1].y1)<.6
        assert np.array_equal(before[640:],render(p,3)[0][640:])
        assert p.get_text().count('Other')==3
        assert rep['rows']>=3

if __name__=='__main__':
    rules();inks();arrangements()
    print('v21 OK')
