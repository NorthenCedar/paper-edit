"""Synthetic tests for overlaid headings, raised symbols and OCR cursor geometry."""
from pathlib import Path
from types import SimpleNamespace
import widget_events
from PySide6.QtTest import QTest
from PySide6.QtGui import QTextCursor
from app import QApplication,Editor,STYLE,Qt,QPoint
from engine import pdf,native,edit,export,render,Block,np
from test_v13 import stripe
import restore

def layered():
    d=pdf.open()
    p=d.new_page(width=460,height=230)
    p.draw_rect((30,25,390,180),fill=(.94,.99,.97),color=None)
    args=((70,80),'Green garden sign')
    kwargs=dict(fontname='hebo',fontsize=16,color=(.08,.47,.36))
    p.insert_text(*args,**kwargs)
    image=p.get_pixmap(matrix=pdf.Matrix(6,6),clip=(52,56,275,98)).tobytes()
    p.insert_image((52,56,275,98),stream=image)
    return d

def check_tail():
    d=layered()
    line=native(d[0])[0]
    before=render(d[0],4)[0]
    rep={}
    prefix='Green ga'
    edit(d,0,line,prefix,line.family,line.size,line.color,'智能排版',report=rep)
    assert rep.get('reason')=='仅删除所选字符',rep
    export(d.tobytes(),None,'tmp/layered14.pdf')
    with pdf.open('tmp/layered14.pdf') as saved:
        after=render(saved[0],4)[0]
        assert saved[0].get_text().strip()==prefix, saved[0].get_text()
        end=round(4*(70+pdf.get_text_length(prefix,fontname='hebo',fontsize=16)))
        assert np.array_equal(before[:,:end-2],after[:,:end-2])
        tail=after[57*4:92*4,end+2:270*4,0]
        print('residual',int((tail<160).sum()),int(tail.min()))
        assert tail.min()>230
        for scale in (1.5,3.,6.):
            region=pdf.Rect(end/4+1,59,269,91)
            assert render(saved[0],scale,region)[0][:,:,0].min()>230
    d.close()

def check_stripe():
    d=pdf.open()
    p=d.new_page(width=500,height=180)
    p.insert_text((40,75),'Ref 21',fontsize=15)
    x=40+pdf.get_text_length('Ref 21',fontsize=15)
    for _ in range(3):
        x=stripe(p,x,75)
    # Simulate overhanging ink, extending beyond the nominal em box at the top.
    for ref,_,kind,*_ in p.get_fonts():
        if kind=='Type3':
            proc=int(d.xref_get_key(ref,'CharProcs/bars')[1].split()[0])
            d.update_stream(proc,b'800 0 d0 '+b' '.join(f'30 {i*220-90} 740 165 re f'.encode() for i in range(5)))
    b=native(p)[0]
    assert len(b.text)==9,ascii(b.text)
    rep={}
    edit(d,0,b,b.text+b.text[-1],b.family,b.size,b.color,'智能排版',styles=b.styles,report=rep)
    export(d.tobytes(),None,'tmp/stripes14.pdf')
    with pdf.open('tmp/stripes14.pdf') as out:
        assert len(native(out[0])[0].text)==10
        a=render(out[0],8)[0]
        def bounds(cx):
            col=a[:,round(cx*8),0]<155
            return np.where(np.diff(col.astype(int)))[0]
        old,new=bounds(x-6),bounds(x+6)
        print('stripe edges',old,new)
        assert len(old)==len(new)==10 and abs(old-new).max()<=2
    d.close()

def check_gui():
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    errors=[];w.warn=lambda e:errors.append(str(e))
    with layered() as d:
        d.save('tmp/source14.pdf')
    w.start('tmp/source14.pdf');app.processEvents()
    w.begin(w.lines[0]);app.processEvents()
    for _ in range(9):QTest.keyClick(w.inline,Qt.Key_Backspace)
    w.preview()
    assert w.box.toPlainText()=='Green ga'
    assert w.inline.mapped() and w.apply(),errors
    w.history(-1)
    w.setMode(2)
    r=pdf.Rect(45,59,260,90)
    w.area=r;w.clickpoint=w.readCell=None
    w.worker=SimpleNamespace(wait=lambda:None)
    b=Block(pdf.Rect(68,65,218,85),'Green garden sign',16,'Arial Bold',0x147859,'ocr',15,1)
    w.recognized([b],None);app.processEvents()
    app.setActiveWindow(w)
    w.inline.setFocus();app.processEvents()
    assert w.inline.hasFocus()
    assert w.inline.mapped()
    def verify_cursor(text):
        row=w.inline.rows[0]
        print('stops',[(i,round(x,1)) for i,x in row.stops])
        assert abs(row.stops[0][1]-70)<4 and row.stops[-1][1]<241
        assert len(row.stops)==len(text)+1
        n=6
        pt=QPoint(round(row.stops[n][1]*w.z),round((row.top+row.bottom)*.5*w.z))
        widget_events.mouseClick(w.inline.viewport(),Qt.LeftButton,Qt.NoModifier,w.inline.viewport().mapFrom(w.paper,pt))
        cur=w.inline.textCursor()
        assert cur.position()==n,cur.position()
        left=[]
        def caret_x():
            # Verify the painted cursor, including blink-off restoration.
            w.inline.caretOn=False
            a=w.inline.viewport().grab().toImage()
            w.inline.refreshCaret()
            b=w.inline.viewport().grab().toImage()
            col=np.flatnonzero(np.any(np.frombuffer(a.bits(),dtype='uint8').reshape(a.height(),-1,4)!=
                 np.frombuffer(b.bits(),dtype='uint8').reshape(b.height(),-1,4),axis=(0,2)))
            assert len(col) and abs(col.mean()/b.devicePixelRatio()-w.inline.cursorRect().x())<=1.5
            return col.mean()
        pixels=[caret_x()]
        for key in (Qt.Key_Left,Qt.Key_Left,Qt.Key_Right,Qt.Key_Right):
            QTest.keyClick(w.inline,key);app.processEvents()
            left.append((w.inline.textCursor().position(),w.inline.cursorRect().x()))
            pixels.append(caret_x())
        assert pixels[0]>pixels[1]>pixels[2] and pixels[0]==pixels[-1]
        print('arrow motion',left)
        assert [j for j,_ in left]==[5,4,5,6] and left[1][1]<left[0][1]==left[2][1]<left[3][1]
        QTest.keyClick(w.inline,Qt.Key_Right,Qt.ShiftModifier)
        assert w.inline.textCursor().selectedText()==text[6]
        QTest.keyClick(w.inline,Qt.Key_Left)
        assert w.inline.textCursor().position()==6
    verify_cursor(b.text)
    w.patches[w.patchKey()]=restore.repair_data(restore.prepare(w.page,w.active,'智能修复'),'智能修复')
    QTest.keyClick(w.inline,Qt.Key_Delete)
    w.timer.stop();w.preview();app.processEvents()
    assert w.inline.mapped(),(w.report,w.info.text())
    assert w.box.toPlainText()=='Green arden sign'
    verify_cursor(w.box.toPlainText())
    assert w.apply(),errors
    w.saved=w.raw;w.close()
    assert not errors,errors

if __name__=='__main__':
    check_tail()
    check_stripe()
    check_gui()
    print('v14 OK')
