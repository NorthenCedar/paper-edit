"""Isolated regression fixtures. No user content."""
from pathlib import Path
import widget_events
from PySide6.QtTest import QTest
from PySide6.QtCore import QPoint
from app import Editor,QApplication,Qt,STYLE
from engine import pdf,native,edit,paragraphs,fontpath,faces
import paper_text
from test_v17 import preview

def fixture():
    d=pdf.open()
    p=d.new_page(width=500,height=510)
    for x,y,t in [(48,80,'•  You can draw a house here. '),(62,94,'Keep it simple.')]:
        p.insert_text((x,y),t,fontname='Reg',fontfile=fontpath('Arial'),fontsize=12)
    p.insert_text((60,152),'Test 01234',fontname='Key',fontfile=fontpath('Arial Bold'),fontsize=16)
    ref=next(f[0] for f in p.get_fonts() if f[4]=='Key')
    faces._ensure_page_font(p,'Second',ref)
    return d

def caret():
    with fixture() as d:
        p=d[0]
        b=paragraphs(native(p),p)[0]
        line=p.get_text('rawdict',flags=0)['blocks'][0]['lines'][0]
        expected=next(c['origin'][0] for s in line['spans'] for c in s['chars'] if c['c']=='n')
        stop=paper_text.positions(p,b)[0].stops[b.text.index('n')][1]
        assert abs(stop-expected)<.04,(stop,expected)

def fonts():
    with fixture() as d:
        p=d[0];b=native(p)[-1]
        assert faces.original_codes(p,b)
        b.family='微软雅黑 粗体'
        dest=b.box+(0,36,0,36)
        edit(d,0,b,b.text,b.family,b.size,b.color,'智能排版',custom_box=True,target_box=dest)
        rows=native(p)
        assert len(rows)==3 and rows[-1].text==b.text
        assert rows[-1].source==b.source
        assert abs(rows[-1].box.width-b.box.width)<.15

def gestures():
    app=QApplication.instance() or QApplication([])
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.dataDir=lambda:Path('tmp').resolve();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1280,800);w.show()
    with fixture() as d:Path('tmp/input19.pdf').write_bytes(d.tobytes())
    w.start('tmp/input19.pdf');app.processEvents();w.setMode(0)
    initial=w.raw
    w.select(76,150);app.processEvents()
    def drag():
        at=w.paper._move_grip().center().toPoint()
        dest=at+QPoint(32,80)
        widget_events.mousePress(w.paper,Qt.LeftButton,pos=at)
        widget_events.mouseMove(w.paper,dest)
        widget_events.mouseRelease(w.paper,Qt.LeftButton,pos=dest)
        preview(w)
    b=pdf.Rect(w.active.box)
    drag()
    after=pdf.Rect(w.active.box)
    assert after.y0>b.y0+20
    QTest.keyClick(w.inline,Qt.Key_Z,Qt.ControlModifier)
    assert w.active and w.active.box==b
    QTest.keyClick(w.inline,Qt.Key_Y,Qt.ControlModifier)
    assert w.active.box==after
    QTest.keyClicks(w.inline,'a')
    w.undo.click()
    assert w.active.box==after and w.inline.toPlainText()==w.active.text
    w.undo.click();assert w.active.box==b
    w.redo.click();assert w.active.box==after
    assert w.apply()
    changed=w.raw
    assert changed!=initial
    w.undo.click();assert w.raw==initial
    w.redo.click();assert w.raw==changed
    w.restoreBtn.click();assert w.raw==initial
    w.undo.click();assert w.raw==changed
    w.select(after.x0+5,after.y0+5)
    QTest.keyClicks(w.inline,'abc')
    drag()
    draft=w.inline.toPlainText();rect=pdf.Rect(w.active.box)
    w.restoreBtn.click();assert w.raw==initial and not w.active
    w.undo.click();assert w.active and w.inline.toPlainText()==draft and w.active.box==rect
    w.redo.click();assert w.raw==initial and not w.active
    w.undo.click();assert w.active and w.inline.toPlainText()==draft and w.active.box==rect
    w.cancel();w.saved=w.raw;w.close()

def outline_roundtrip():
    # Two independent rows sharing one path fill, with a text-only Type 3 font.
    from engine import render
    import numpy as np
    with pdf.open() as d:
        p=d.new_page(width=350,height=300)
        p.insert_text((30,250),'Control')
        def obj(body,stream=None):
            ref=d.get_new_xref()
            d.update_object(ref,body)
            if stream:d.update_stream(ref,stream.encode('ascii'))
            return ref
        empty=obj('<<>>','0.6 0 0 0 0.6 0.7 d1')
        cm=obj('<<>>','begincmap\n/CMapType 2 def\n1 begincodespacerange\n<00> <FF>\nendcodespacerange\n2 beginbfchar\n<01> <0041>\n<02> <0042>\nendbfchar\nendcmap')
        font=obj(f"""<</Type/Font/Subtype/Type3/FontBBox[0 0 0 0]/FontMatrix[1 0 0 1 0 0]
/CharProcs<</C1 {empty} 0 R /C2 {empty} 0 R>>/Encoding<</Type/Encoding/Differences[1 /C1 /C2]>>
/FirstChar 1/LastChar 2/Widths[.6 .6]/Resources<<>>/ToUnicode {cm} 0 R>>""")
        assert faces._ensure_page_font(p,'Label',font)
        commands=['q 0.1 0.3 0.2 rg']
        for y in (230,190):
            for x in (40,52,64,76):
                commands.append(f'{x+1} {y} m {x+5} {y+14} l {x+11} {y} l h')
        commands+=['f Q BT /Label 1 Tf 20 0 0 20 40 230 Tm <01020102> Tj 20 0 0 20 40 190 Tm <01020102> Tj ET']
        pdf.TOOLS._insert_contents(p,'\n'.join(commands).encode(),1)
        before=render(p,3)[0]
        for top in (70,110):
            b=next(b for b in native(p) if b.text=='ABAB' and abs(b.box.y0+b.baseline-top)<1)
            report={}
            edit(d,0,b,'ABAAB',b.family,b.size,b.color,'智能排版',report=report)
            assert report.get('font')=='PDF 原字形',report
            after=render(p,3)[0]
            assert np.mean(np.abs(after[(top-14)*3:top*3,123:216].astype(float)-before[(top-14)*3:top*3,123:216]))<2
        d.subset_fonts()
        raw=d.tobytes(garbage=3,deflate=True)
    with pdf.open(stream=raw,filetype='pdf') as d:
        p=d[0]
        rows=[b for b in native(p) if b.text=='ABAAB']
        assert len(rows)==2
        b=rows[0]
        report={}
        edit(d,0,b,'ABAB',b.family,b.size,b.color,'智能排版',report=report)
        assert report['font']=='PDF 原字形'
        assert any(b.text=='ABAB' for b in native(p))


if __name__=='__main__':
    caret();fonts();gestures();outline_roundtrip()
    print('v19 OK')
