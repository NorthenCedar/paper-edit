"""Layout regression: edit a multi-line card without repainting adjacent ink."""
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
import json
from PySide6.QtTest import QTest
from app import Editor,QApplication,STYLE,Qt
from engine import pdf,native,render,edit,np,recognize
import region_edit
import recovery

FRAME=pdf.Rect(21,21,419,193)
def card():
    d=pdf.open()
    p=d.new_page(width=440,height=222)
    p.draw_rect((23,23,417,191),color=(.55,.79,.7),fill=(.95,.99,.97),radius=.09)
    for y in (82,130):
        p.draw_circle((51,y-3),1.6,color=None,fill=(0,.45,.36))
    p.insert_text((38,55),'Garden notes',fontname='hebo',fontsize=16,color=(0,.36,.3))
    for y,line in zip((82,96,130,144,158),('Choose a sunny spot and prepare the soil.',
        'Add compost before planting.', 'Water the seeds in the morning.',
        'Keep the soil moist until the first sprouts appear.',
        'Enjoy the flowers in spring.')):
        p.insert_text((61,y),line,fontsize=11,color=(0,.45,.36))
    return d

def scan(d):
    s=pdf.open()
    p=s.new_page(width=440,height=222)
    p.insert_image(p.rect,stream=d[0].get_pixmap(matrix=pdf.Matrix(4,4)).tobytes())
    return s

def changed(before,after):
    yy,xx=np.where(np.any(before!=after,axis=2))
    assert len(xx)>5,'period still present'
    print('difference extent',xx.min()/4,yy.min()/4,xx.max()/4,yy.max()/4)
    assert (xx.max()-xx.min())<16 and yy.min()/4>154 and yy.max()/4<160

def check():
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    errors=[];w.warn=lambda e:errors.append(str(e))
    with card() as d, scan(d) as s:
        for source in (d,s):
            f=Path('tmp/card15.pdf')
            f.write_bytes(source.tobytes())
            w.start(str(f));app.processEvents()
            w.setMode(2)
            before=render(w.page,4)[0]
            if source is d:
                w.select(22,22,FRAME)
                assert w.active and not w.busy,'unexpected OCR'
            else:
                blocks=[replace(l,kind='ocr',areas=(),text=l.text.replace(' ','')) for l in native(d[0])]
                w.area=FRAME;w.clickpoint=w.readCell=None
                w.worker=SimpleNamespace(wait=lambda:None)
                w.recognized(blocks,None)
            app.processEvents()
            b=w.active
            assert b.size==11 and len(b.region_lines)==6 and w.inline.mapped()
            recovered=recovery.decode(json.loads(json.dumps(recovery.encode(b))))
            assert recovered.region_lines==b.region_lines
            QTest.keyClick(w.inline,Qt.Key_Backspace)
            assert w.inline.mapped() and w.box.toPlainText()==b.text[:-1]
            w.timer.stop();w.preview()
            assert w.inline.mapped() and len(w.inline.rows)==6,w.info.text()
            assert len(w.report['preserved_members'])==6 and w.apply(),errors
            with pdf.open(stream=w.raw,filetype='pdf') as saved:
                changed(before,render(saved[0],4)[0])
                if source is d:assert 'spring.' not in saved[0].get_text()
            w.history(-1)
            assert np.array_equal(before,render(w.page,4)[0])
            if source is s:
                w.begin(b)
                w.box.setPlainText(b.text.replace('sunny','dry').replace('flowers','roses'))
                w.timer.stop()
                assert not w.apply() and w.job and w.inline.mapped()
                for _ in range(1600):
                    if not w.job:break
                    QTest.qWait(25)
                assert not w.job and not w.active,errors
                out=render(w.page,4)[0]
                assert np.array_equal(before[:65*4],out[:65*4])
                assert np.array_equal(before[:,:58*4],out[:,:58*4])
                assert np.array_equal(before[87*4:146*4],out[87*4:146*4])
                assert not np.array_equal(before[72*4:85*4],out[72*4:85*4])
                assert not np.array_equal(before[149*4:162*4],out[149*4:162*4])
                w.history(-1)
            w.saved=w.raw
    w.close()
    assert not errors,errors

def test_rows():
    with card() as d:
        p=d[0]
        p.insert_text((41,82),'·',fontsize=17)
        before=render(p,4)[0]
        b=region_edit.native_region(native(p),FRAME,[])
        assert '•' in b.text
        assert region_edit.native_region(native(p),pdf.Rect(40,70,145,172),[]) is None
        t=b.text.replace('sunny','dry').replace('Add compost before planting.','')
        info={}
        edit(d,0,b,t,b.family,b.size,b.color,'智能排版',report=info)
        diff=np.any(render(d[0],4)[0]!=before,axis=2)
        assert diff.any() and not diff[:,:60*4].any()
        assert not diff[:72*4].any() and not diff[101*4:].any()
        assert 'dry' in d[0].get_text() and 'compost' not in d[0].get_text()
        assert len(info['preserved_members'])==7
    with card() as d,scan(d) as s:
        rows=recognize(*render(s[0],2.2,FRAME),FRAME,True)
        b=region_edit.group(rows)
        assert len(rows)==6 and b.text.endswith('.'),b.text
        before=render(s[0],4)[0]
        edit(s,0,b,b.text[:-1],b.family,b.size,b.color,'智能排版','智能修复')
        changed(before,render(s[0],4)[0])

if __name__=='__main__':
    test_rows()
    check()
    print('v15 OK')
