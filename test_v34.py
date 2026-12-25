"""Compare identical rows after a native-resolution image round trip."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from PIL import Image
from PySide6.QtGui import QInputMethodEvent
from test_v32 import (QApplication,Editor,STYLE,Qt,QTextCursor,QTest,pdf,np,
                      render,recognize,preview,pixels,check_caret)
from test_v25 import sharpness
from engine import fontpath,export_image


def notice(path):
    with pdf.open() as d:
        p=d.new_page(width=660,height=464)
        p.draw_rect(p.rect,color=None,fill=(.99,.98,.95))
        for y,text in [(155,'本周六下午四点，我们在湖边书房见面。'),
                       (193,'请带上一本喜欢的书，和大家分享阅读的快乐。'),
                       (231,'活动结束后，我们一起去公园散步。')]:
            p.insert_text((48,y),text,fontname='song',fontfile=fontpath('宋体'),
                          fontsize=20,color=(.16,.22,.24))
        p.get_pixmap(matrix=pdf.Matrix(2,2)).save(str(path))


def select(w,path):
    w.start(path)
    area=pdf.Rect(38,156,627,319)
    lines=recognize(*render(w.page,2.2,area),area,True)
    w.area=area;w.clickpoint=w.readCell=None;w.worker=SimpleNamespace(wait=lambda:None)
    w.recognized(lines,None)
    assert len(w.active.region_lines)==3
    w.inline.moveCursor(QTextCursor.End)
    QTest.keyClick(w.inline,Qt.Key_Return,Qt.ShiftModifier)
    check_caret(w)


def small_rows(folder):
    from engine import load,Block
    from region_edit import group
    from scan_match import Collection
    src=folder/'小字.png'
    text='活动结束后，我们一起去公园散步。'
    for face,pt in [('宋体',17),('微软雅黑',14),('微软雅黑',20)]:
        with pdf.open() as d:
            p=d.new_page(width=660,height=464)
            p.draw_rect(p.rect,color=None,fill=(.99,.98,.95))
            p.insert_text((48,155),text,fontname='test',fontfile=fontpath(face),
                          fontsize=pt,color=(.16,.22,.24))
            p.get_pixmap(matrix=pdf.Matrix(2,2)).save(str(src))
        with pdf.open(stream=load(src),filetype='pdf') as d:
            p=d[0];z=1320/p.rect.width
            box=pdf.Rect(93/z,(310-pt*1.9)/z,(96+len(text)*2*pt)/z,(310+.48*pt)/z)
            for label in (text.replace('我们','手我们'),text):
                row=Block(box,label,pt*2/z,face,kind='ocr',baseline=pt*1.9/z,score=.99)
                m=Collection()
                b=m.fit(p,group([row]))
                if label!=text:
                    assert not m.primary or not m.primary.native
                    continue
                assert m.primary.native and m.primary.grid
                row=b.region_lines[0]
                for y in (410,510):
                    if y==510:m.primary.glyphs.clear()
                    assert m.draw(p,row,text,96/z,y/z,row.size,{})
                    a=render(p,z)[0]
                    old,new=[a[k-2*pt:k+pt,96:96+len(text)*2*pt] for k in (310,y)]
                    assert .94<sharpness(new)[0]/sharpness(old)[0]<1.06
                    assert .95<(250.-new.mean())/(250.-old.mean())<1.05


def exercise(w,folder):
    from app import copy_name
    small_rows(folder)
    src=folder/'读书会.png'
    notice(src)
    assert copy_name(src,folder,True)=='读书会 - 已编辑'
    first=folder/'读书会 - 已编辑.png'
    first.touch()
    assert copy_name(src,folder,True)==copy_name(first,folder,True)=='读书会 - 已编辑 (2)'
    assert copy_name(folder/'读书会 - 已编辑 (2).pdf',folder,False)=='读书会 - 已编辑 (3).pdf'
    for unseen in (False,True):
        select(w,src)
        if unseen:
            for s in w.scanMatch.samples.values():s.glyphs.clear()
        last=w.active.region_lines[-1].text
        w.inline.insertPlainText(last)
        im=preview(w)
        assert w.apply() and pixels(w)==im
        dest=folder/'副本.png'
        export_image(w.raw,src,dest)
        with Image.open(dest) as f,Image.open(src) as original:
            a=np.asarray(f.convert('RGB'))
            assert np.array_equal(a[:495],np.asarray(original)[:495])
        old,new=[a[y-22:y+22,96:736] for y in (446,522)]
        edge=sharpness(new)[0]/sharpness(old)[0]
        ink=(250.-new.mean())/(250.-old.mean())
        error=np.abs(old.astype(float)-new).mean()
        print('unseen, edge, coverage, mean absolute error',unseen,edge,ink,error)
        assert .94<edge<1.06 and .95<ink<1.05
        assert error<(10 if unseen else 3)
        w.saved=w.raw
    select(w,src)
    original=w.inline.toPlainText()
    for part in ('下雨时，','我们','留在书房','喝茶。','aaa我真的'):
        QApplication.sendEvent(w.inline,QInputMethodEvent('pinyin',[]))
        event=QInputMethodEvent();event.setCommitString(part)
        QApplication.sendEvent(w.inline,event)
        original+=part
        assert w.inline.toPlainText()==original==w.box.toPlainText()
    preview(w);check_caret(w)
    assert w.apply() and original.split('\n')[-1] in w.page.get_text()
    w.saved=w.raw


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    with TemporaryDirectory(dir='tmp') as folder:exercise(w,Path(folder))
    w.close();print('v34 OK')
