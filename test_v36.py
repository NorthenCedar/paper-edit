"""Borrow only the missing ink, without visiting the donor pages first."""
from pathlib import Path
import time
from tempfile import TemporaryDirectory
from test_v32 import (Editor,QApplication,STYLE,Qt,QTextCursor,QTest,wait,preview,
                      pixels,render,np,pdf,export)
from engine import fontpath,native,faces

HEAD='秋天到了，天气渐渐转凉。'
TAIL='清晨，湖边阳光正好。'
ROWS=[[(76,HEAD),(110,'清晨，朋友们相约去公园散步。'),(238,'湖边种着一排高高的柳树。')],
      [(90,'午后的阳光正好，我们出发吧。')],
      [(125,'午后的阳光正好，我们出发吧。')]]


def sample(path):
    with pdf.open() as doc:
        for i,rows in enumerate(ROWS):
            with pdf.open() as src:
                p=src.new_page(width=510,height=320)
                p.draw_rect(p.rect,color=None,fill=(.983,.974,.945))
                for y,line in rows:
                    p.insert_text((36,y),line,fontname='local',fontfile=fontpath('微软雅黑 粗体' if i==1 else '宋体'),
                                  fontsize=18,color=(.18,.26,.28))
                image=p.get_pixmap(matrix=pdf.Matrix(2,2))
                out=doc.new_page(width=510,height=320)
                out.insert_image(out.rect,stream=image.tobytes('png'))
        doc.save(path)


def original():
    with pdf.open() as doc:
        for t in ['秋天到了','阳光正好']:
            p=doc.new_page()
            p.insert_text((50,90),t,fontname='Source',fontfile=fontpath('华文行楷'),fontsize=20)
        a,b=doc[0],doc[1]
        assert a.get_fonts()[0][0]==b.get_fonts()[0][0]
        codes=faces.original_codes(a,native(a)[0])
        assert not hasattr(doc,'_paper_glyphs')
        assert codes and '光' in codes[1], 'missing shared embedded glyph'
        assert codes[1]['光']==faces.original_codes(b,native(b)[0])[1]['光']
        from engine import edit
        block=native(a)[0]
        edit(doc,0,block,block.text+'阳光',block.family,block.size,block.color,'智能排版')
        assert '秋天到了阳光' in doc[0].get_text()
        assert {f[0] for f in doc[0].get_fonts()}=={codes.xref}


def unavailable():
    from engine import FONTS,recognize
    from scan_match import Collection
    from dataclasses import replace
    face='华文新魏'
    if face not in FONTS:return
    with pdf.open() as doc,pdf.open() as art:
        p=art.new_page(width=510,height=320)
        for y,t in ROWS[0]:
            p.insert_text((36,y),t,fontname='Test',fontfile=fontpath(face),fontsize=18)
        page=doc.new_page(width=510,height=320)
        page.insert_image(page.rect,stream=p.get_pixmap(matrix=pdf.Matrix(2,2)).tobytes('png'))
        # Simulate a missing face without changing the installed fonts.
        installed=FONTS.copy()
        try:
            del FONTS[face]
            rows=recognize(*render(page,2.2),page.rect)
            assert len(rows)==3
            models=[]
            for row in rows:
                m=Collection();m.fit(page,row);models.append(m)
            target=models[0]
            donor=models[1].primary
            assert not target.borrow(replace(donor,color=(198,12,87)),set('清晨'),1)
            assert not target.borrow(replace(donor,weight=2.),set('清晨'),1)
            for m,row in zip(models[1:],rows[1:]):
                target.borrow(m.primary,set('清晨湖'),2,row.score)
            assert set(target.origins())==set('清晨湖'),target.origins()
            assert np.array_equal(target.glyph(target.primary,'晨'),donor.glyphs['晨'])
        finally:
            FONTS.clear();FONTS.update(installed)


def edit_scan(w,src):
    w.start(src)
    w.read(area=pdf.Rect(25,48,424,88));wait(w)
    assert w.active.text==HEAD,w.active.text
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertPlainText(TAIL)
    before=render(w.page,2)[0]
    for _ in range(1000):
        if not w.glyphFinder.running:break
        QApplication.processEvents();time.sleep(.04)
    assert not w.glyphFinder.running
    model=w.scanMatch
    print('borrowed',model.origins())
    assert all(model.origins()[c]==0 for c in '清晨湖边')
    assert all(model.origins()[c]==2 for c in '阳光正好')
    im=preview(w)
    assert w.report['reused']>=8,w.report
    assert w.apply() and pixels(w)==im
    after=render(w.page,2)[0]
    assert np.array_equal(before[:,:72+36*len(HEAD)],after[:,:72+36*len(HEAD)])
    assert np.array_equal(before[181:],after[181:])
    dest=src.with_name('复用结果.pdf')
    export(w.raw,src,dest)
    with pdf.open(src) as old,pdf.open(dest) as out:
        assert len(out)==3 and HEAD+TAIL in out[0].get_text()
        for i in (1,2):assert np.array_equal(render(old[i],2)[0],render(out[i],2)[0])
        for c in '清晨湖边阳光正好':
            i,y,text=next((i,y,t) for i in (0,2) for y,t in ROWS[i] if c in t)
            x=72+text.index(c)*36
            pos=72+(len(HEAD)+TAIL.index(c))*36
            donor=render(old[i],2)[0][y*2-30:y*2+4,x:x+36]
            result=after[122:156,pos:pos+36]
            assert np.abs(donor.astype(float)-result).mean()<1,c
    w.history(-1);assert np.array_equal(before,render(w.page,2)[0])
    w.history(1);assert np.array_equal(after,render(w.page,2)[0])
    w.saved=w.raw
    w.start(dest)
    assert np.array_equal(after,render(w.page,2)[0])
    assert not w.glyphFinder.pages
    w.start(src);w.read(area=pdf.Rect(25,48,424,88));wait(w)
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertPlainText('雨')
    w.glyphFinder.step()
    assert w.glyphFinder.future is not None
    w.cancel();w.start(dest)
    assert not w.glyphFinder.running and not w.glyphFinder.pages


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    original()
    unavailable()
    with TemporaryDirectory(dir='tmp') as td:
        src=Path(td)/'秋日小记.pdf'
        sample(src);edit_scan(w,src)
    w.close();print('v36 OK')
