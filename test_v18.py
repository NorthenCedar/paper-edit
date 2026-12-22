"""Synthetic hanging list, real keyboard and mouse gestures and PDF round trips."""
from pathlib import Path
import widget_events
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint
from app import Editor,QApplication,Qt,STYLE
from engine import pdf,native,render,export,edit,np,fontpath,paragraphs,faces,font
from test_v17 import preview

def sample():
    doc=pdf.open()
    p=doc.new_page(width=470,height=520)
    p.draw_rect((24,35,390,152),color=(.7,.9,.8),fill=(.95,1,.98))
    for x,y,t in [(42,69,'• Please check the timetable and pack a warm coat for the'),
                  (54,82,'trip to the mountain.'),
                  (42,106,'• Another group leaves tomorrow morning.'),
                  (42,250,'A single line')]:
        p.insert_text((x,y),t,fontsize=11,fontfile=fontpath('Arial'),fontname='TestFace',
                      color=(.05,.42,.33))
    doc.new_page(width=470,height=520).insert_text((42,200),'page two')
    doc.save('tmp/input18.pdf')
    doc.close()

def test_last_letter():
    with pdf.open() as doc:
        p=doc.new_page(width=430,height=420)
        for x,y,t in [(44,100,'•Leave room to write down the remaining items.'),
                      (54,113,'Choose a safe spot.'),(44,134,'•Another list.')]:
            p.insert_text((x,y),t,fontfile=fontpath('Arial'),fontname='Reg',fontsize=11)
        a=paragraphs(native(p),p)[0]
        t='•a'+'b'*26
        m=faces.measure_face(font(a.family),faces.original_codes(p,a))
        width=m.text_length(t[:-1],fontsize=11)
        edit(doc,0,a,t,a.family,11,a.color,'智能排版',custom_box=True,
             target_box=pdf.Rect(32,180,32+width,220))
        g=paragraphs(native(p),p)
        assert len(g)==2 and g[-1].text==t and g[-1].members[-1][1]=='b'

def run():
    test_last_letter()
    sample()
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    errors=[];w.warn=lambda e:errors.append(str(e))
    w.start('tmp/input18.pdf');app.processEvents();w.setMode(0)
    print([(b.text,len(b.members),b.box) for b in w.groups])
    w.select(75,66)
    assert len(w.active.members)==2,w.active
    original=w.active.text
    other=render(w.page,3,pdf.Rect(30,94,400,150))[0]
    c=w.inline.textCursor();c.setPosition(9);w.inline.setTextCursor(c)
    QTest.keyClicks(w.inline,'again ')
    edited=original[:9]+'again '+original[9:]
    preview(w)
    print(w.report)
    assert len(w.inline.rows)==2 and w.box.toPlainText()==edited
    assert w.apply(),errors
    assert len(w.doc)==2
    assert np.array_equal(other,render(w.page,3,pdf.Rect(30,94,400,150))[0])
    print([(b.text,b.box) for b in w.groups])
    assert w.hit(60,80).text==w.hit(70,65).text==edited
    w.select(75,66)
    def drag(name,dx,dy):
        p=w.paper
        at=(p._move_grip() if name=='move' else next(r for n,r,_,_ in p._active_handles() if n==name)).center().toPoint()
        assert p._hit_box_handle(at)[0]==name
        to=at+QPoint(round(dx*w.z),round(dy*w.z))
        widget_events.mousePress(p,Qt.LeftButton,pos=at)
        widget_events.mouseMove(p,to)
        widget_events.mouseRelease(p,Qt.LeftButton,pos=to)
        preview(w)
    assert w.paper._hit_box_handle(w.paper._active_frame().topLeft()+QPoint(25,0))[0]=='move'
    drag('bottom',0,12)
    assert len(w.inline.rows)==2
    drag('move',20,260)
    print(w.report)
    assert w.apply(),errors
    assert not w.hit(75,66)
    w.history(-1);assert w.hit(75,66).text==edited and not w.hit(85,326)
    w.history(1);assert not w.hit(75,66)
    assert w.hit(85,326).text==edited
    w.select(85,326)
    drag('right',-110,0)
    assert len(w.inline.rows)>=3
    drag('right',180,0)
    assert len(w.inline.rows)<=2
    assert w.apply(),errors
    assert w.hit(85,326).text==edited
    w.select(62,247)
    w.inline.moveCursor(w.inline.textCursor().MoveOperation.End)
    QTest.keyClicks(w.inline,'abcdefghijklmnopqrstuvwxyz')
    w.resizeActiveBox(pdf.Rect(42,238,186,282))
    preview(w)
    expected=w.inline.toPlainText()
    print(w.report)
    assert len(w.inline.rows)>=2 and w.apply(),errors
    export(w.raw,w.src,'tmp/export18.pdf')
    w.saved=w.raw
    w.start('tmp/export18.pdf');app.processEvents()
    print([(b.text,b.box) for b in w.groups])
    assert w.hit(50,246).text==expected
    assert w.hit(50,262).text==expected
    assert w.hit(85,326).text==edited
    w.select(50,246)
    w.resizeActiveBox(pdf.Rect(42,95,186,140));w.timer.stop();w.preview()
    assert not w.applyBtn.isEnabled() and '盖住' in w.info.text(),w.info.text()
    w.cancel()
    w.select(50,246)
    w.inline.insertPlainText('long text '*150);w.timer.stop();w.preview()
    assert not w.applyBtn.isEnabled() and '自动续页' in w.info.text(),w.info.text()
    assert len(w.doc)==2
    w.cancel()
    w.select(50,262)
    assert w.inline.toPlainText()==expected
    c=w.inline.textCursor();c.setPosition(2);w.inline.setTextCursor(c)
    QTest.keyClick(w.inline,Qt.Key_Down)
    assert w.inline.textCursor().position()>=w.inline.rows[1].stops[0][0]
    QTest.keyClick(w.inline,Qt.Key_Up)
    assert w.inline.textCursor().position()<=w.inline.rows[0].stops[-1][0]
    w.inline.moveCursor(c.MoveOperation.End)
    QTest.keyClicks(w.inline,'xy')
    preview(w)
    assert w.apply(),errors
    assert w.hit(50,246).text==expected+'xy',[(b.text,b.box) for b in w.groups]
    w.saved=w.raw
    w.close()
    assert not errors,errors

if __name__=='__main__':
    run()
    print('v18 OK')
