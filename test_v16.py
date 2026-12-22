"""No user documents: synthetic vector, raster and OCR text-layer regressions."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtTest import QTest
from app import Editor,QApplication,Qt,STYLE
from engine import pdf,native,render,export,edit,np
import region_edit

TEXT='Please take care of the new garden plot.'
AREA=pdf.Rect(15,14,325,109)

def sheet(kind):
    d=pdf.open()
    p=d.new_page(width=350,height=140)
    p.draw_rect(AREA,fill=(.96,.99,.98),color=None)
    def write(page,mode):
        for y,t in [(45,'Garden notes'),(67,'Plan for a sunny day.'),(90,TEXT)]:
            page.insert_text((34,y),t,fontsize=11,color=(.08,.48,.36),render_mode=mode)
    write(p,0)
    rows=native(p)
    if kind!='vector':
        data=p.get_pixmap(matrix=pdf.Matrix(4,4)).tobytes()
        d.close()
        d=pdf.open()
        p=d.new_page(width=350,height=140)
        p.insert_image(p.rect,stream=data)
        if kind=='hidden':write(p,3)
    # Simulate an OCR engine dropping spaces even though the image has word gaps.
    blocks=[replace(l,box=l.box+(-2,-2,10,2),kind='ocr',areas=(),text=l.text.replace(' ','')) for l in rows]
    return d,blocks

def verify(a,b):
    y,x=np.where((a!=b).any(axis=2))
    assert len(x)>3 and x.min()>226*4 and x.max()<232*4 and y.min()>87*4 and y.max()<92*4,(len(x),x.min(),x.max())
    assert b[353:361,913:923].min()>220,'visible dot remains'

def regression():
    for kind in ('hidden','vector','image'):
        d,blocks=sheet(kind)
        with d:
            before=render(d[0],4)[0]
            b=region_edit.group(blocks)
            edit(d,0,b,b.text[:-1],b.family,b.size,b.color,'智能排版','智能修复')
            verify(before,render(d[0],4)[0])
            if kind!='image':assert 'plot.' not in d[0].get_text()
            print(kind,'local deletion OK')

def gui():
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    errors=[];w.warn=lambda e:errors.append(str(e))
    for kind in ('image','hidden','vector'):
        d,blocks=sheet(kind)
        with d:Path('tmp/input16.pdf').write_bytes(d.tobytes())
        w.start('tmp/input16.pdf');app.processEvents();w.setMode(2)
        before=render(w.page,4)[0]
        w.area=AREA;w.readCell=w.clickpoint=None
        w.worker=SimpleNamespace(wait=lambda:None)
        w.recognized(blocks,None);app.processEvents()
        text=w.box.toPlainText()
        assert text.splitlines()==['Garden notes','Plan for a sunny day.',TEXT],text
        assert w.inline.toPlainText()==text
        QTest.keyClick(w.inline,Qt.Key_Backspace)
        w.timer.stop();w.preview()
        assert w.inline.mapped() and not w.job,w.info.text()
        assert w.inline.toPlainText()==w.box.toPlainText()==text[:-1]
        assert w.apply(),errors
        verify(before,render(w.page,4)[0])
        export(w.raw,w.src,'tmp/export16.pdf')
        with pdf.open('tmp/export16.pdf') as out:verify(before,render(out[0],4)[0])
        w.history(-1)
        assert np.array_equal(before,render(w.page,4)[0])
        w.area=blocks[-1].box+(-9,-1,24,1)
        w.worker=SimpleNamespace(wait=lambda:None)
        w.recognized(blocks[-1:],None);app.processEvents()
        assert w.inline.toPlainText()==TEXT
        QTest.keyClick(w.inline,Qt.Key_Backspace)
        w.timer.stop();w.preview()
        assert w.inline.mapped() and not w.job and w.apply(),(w.info.text(),errors)
        verify(before,render(w.page,4)[0])
        w.saved=w.raw
    w.close()
    assert not errors,errors

def endings():
    from ocr_spacing import restore_spaces
    from string import ascii_lowercase
    for scale in [1.45,2,4]:
        with pdf.open() as d,pdf.open() as v:
            p=d.new_page(width=370,height=800)
            for i,c in enumerate(ascii_lowercase):
                p.insert_text((30,34+i*25),'A short line with a letter '+c+'.',fontsize=11)
            q=v.new_page(width=370,height=800)
            q.insert_image(q.rect,stream=p.get_pixmap(matrix=pdf.Matrix(scale,scale)).tobytes())
            for l in native(p):
                b=replace(l,kind='ocr',box=l.box+(-1,-1,3,1),baseline=l.baseline+1,text=l.text.replace(' ',''))
                assert region_edit.dot_box(q,b,b.text[:-1]) is not None,l.text
                assert restore_spaces(q,b).text==l.text,l.text
    print('26 endings x 3 resolutions OK')

if __name__=='__main__':
    endings()
    regression()
    gui()
    print('v16 OK')
