"""Changing a terminal mark must leave the scanned words in place."""
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtGui import QPainter
from test_v26 import QApplication, Editor, STYLE, Qt, QTest, QTextCursor, pdf, np, pix, rgb
from engine import export, export_image, render
from PIL import Image
import scan_preview

PREFIX='我们在木桥上站了很久，等到第一颗星星亮起'
MARKS='，、.,！？'
SINGLE=pdf.Rect(40,353,458,385)
MULTI=pdf.Rect(40,268,458,401)


def wait(w):
    for _ in range(600):
        if not w.busy and not w.job:return
        (w.worker if w.busy else w.job).wait(100)
        QApplication.processEvents()
    raise AssertionError(w.status.text())


def pixels(w):
    return pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()


def pick(w,area=None):
    scale=w.page.rect.width/600
    if area:w.read(area=area*scale)
    else:w.select(106*scale,370*scale)
    wait(w)
    assert w.active and w.active.kind=='ocr'
    assert w.active.text.splitlines()[-1].startswith(PREFIX),w.active.text
    w.inline.moveCursor(QTextCursor.End)


def check(original,current,stage):
    # At 2x the source image has 34 px cells starting at x=100.
    # Include the entire last ideograph, the interior comma gap and the row above.
    a,b=rgb(original),rgb(current)
    z=a.shape[1]/600
    assert a.shape==b.shape
    for x in (237,373):  # 等 and 起
        cell=np.s_[round(359*z):round(378*z),round(x*z):round((x+17)*z),0]
        def edges(im):
            y,x=np.where(im[cell]<170)
            return x.min(),x.max(),y.min(),y.max()
        assert edges(a)==edges(b),stage
    region=np.s_[round(318*z):round(381*z),round(46*z):round(390*z)]
    assert np.array_equal(a[region],b[region]),stage


def draft(w,original):
    assert w.scanDraft,'missing immediate feedback'
    im=w.pic.toImage().copy()
    # Paint just the transient scan layer without selection, caret or handles.
    with QPainter(im) as painter:
        painter.scale(w.devicePixelRatioF(),w.devicePixelRatioF())
        scan_preview.paint(w,painter)
    check(original,im,'typing')
    return w.inline.rows[-1],w.liveFrame


def exact(w,original):
    w.timer.stop();w.preview();wait(w)
    assert w.inline.mapped() and w.applyBtn.isEnabled() and not w.layoutBlocked,w.info.text()
    im=w.previewPic.toImage()
    check(original,im,'preview')
    return im


def change(w,original,mark,direct=False,immediate=False):
    check(original,w.pic.toImage(),'selected')
    old=w.originalRows[-1]
    if w.active.text.endswith(PREFIX):
        kept=old.stops
    else:
        kept=old.stops[:-1]
        if direct:
            w.inline.moveCursor(QTextCursor.Left,QTextCursor.KeepAnchor)
        else:
            QTest.keyClick(w.inline,Qt.Key_Backspace)
            if not immediate:
                draft(w,original)
                exact(w,original)
                assert w.inline.rows[-1].stops==kept
    if mark:w.inline.insertPlainText(mark)
    row,frame=draft(w,original) if mark or immediate else (w.inline.rows[-1],w.liveFrame)
    assert row.stops[:len(kept)]==kept
    assert row.stops[-1][1]<=frame.x1
    if not immediate:
        im=exact(w,original)
        assert w.inline.rows[-1].stops==row.stops,(row,w.inline.rows[-1])
        assert frame==w.liveFrame,(frame,w.liveFrame)
    if not w.apply():
        assert w.pending=='apply'
        wait(w)
    assert not w.active
    current=pixels(w)
    assert immediate or im==current
    check(original,current,'applied')
    assert w.page.get_text().strip()==PREFIX+mark,w.page.get_text()
    assert any(l.source.startswith('PaperScan:') and l.text==PREFIX+mark for l in w.lines)
    z=current.width()/600
    tail=rgb(current)[round(358*z):round(379*z),round(391*z):round(410*z),0]
    assert (tail.min()<195)==bool(mark),(mark,tail.min())
    w.saved=w.raw
    return current


def tuned_run(w):
    # The punctuation shares a raster overlay with previously tuned letters.
    w.start('练习册.pdf');w.go(1)
    pick(w)
    w.inline.insertPlainText('明天。')
    w.setInkTuning((25,65,8))
    assert w.apply()
    pick(w)
    edge=w.originalRows[-1].stops[-2][1]
    original=render(w.page,4)[0]
    w.inline.moveCursor(QTextCursor.Left,QTextCursor.KeepAnchor)
    w.inline.insertPlainText('！')
    w.timer.stop();w.preview()
    assert w.apply()
    after=render(w.page,4)[0]
    assert np.array_equal(original[:,:int(4*edge)],after[:,:int(4*edge)])
    assert w.page.get_text().strip()==PREFIX+'。明天！'
    w.saved=w.raw


def long_line():
    # Beyond whole-line glyph segmentation, a full-width mark still only
    # uses the left portion of its cell. Its trailing whitespace isn't ink.
    from io import BytesIO
    from PIL import ImageDraw,ImageFont
    from engine import Block,edit,fontpath
    from region_edit import group
    text='春风吹过，湖面泛起波纹。'*4+'风起。'
    edge=10+17*(len(text)-1)
    im=Image.new('RGB',(2*edge+54,100),'ivory')
    ImageDraw.Draw(im).text((20,22),text,font=ImageFont.truetype(fontpath('宋体'),34),fill='#2b4347')
    buf=BytesIO();im.save(buf,format='PNG')
    with pdf.open() as doc:
        page=doc.new_page(width=im.width/2,height=50)
        page.insert_image(page.rect,stream=buf.getvalue())
        before=render(page,4)[0]
        line=Block(pdf.Rect(8,9,edge+9,32),text,17,'宋体',kind='ocr',score=.99,baseline=16)
        new=text[:-1]+'，'
        edit(doc,0,group([line]),new,line.family,line.size,line.color,'智能排版')
        after=render(page,4)[0]
        assert np.array_equal(before[:,:4*edge],after[:,:4*edge])
        assert not np.array_equal(before,after) and page.get_text().strip()==new


def exercise(w,folder):
    long_line()
    tuned_run(w)
    results=[]
    for i,mark in enumerate(MARKS):
        w.start('练习册.pdf');w.go(1)
        original=pixels(w)
        pick(w)
        assert w.active.text==PREFIX+'。'
        result=change(w,original,mark)
        assert result!=original and result not in results
        results.append(result)
        if i==0:
            w.history(-1);assert pixels(w)==original
            w.history(1);assert pixels(w)==result
            pick(w)
            change(w,original,'！',direct=True)
            w.history(-1);w.saved=w.raw
            out=folder/'scan.pdf'
            export(w.raw,w.src,out)
            w.start(out);w.go(1)
            assert pixels(w)==result and w.page.get_text().strip()==PREFIX+mark
            pick(w)
            assert w.active.source.startswith('PaperScan:')
            change(w,original,'.',direct=True)
            pick(w)
            change(w,original,'。')
        print('OCR',mark,'OK')
    for area in (SINGLE,MULTI):
        w.start('练习册.pdf');w.go(1)
        original=pixels(w)
        pick(w,area)
        assert len(w.active.region_lines)==(1 if area==SINGLE else 3)
        expected=change(w,original,'，',direct=True)
        w.start('练习册.pdf');w.go(1)
        pick(w,area)
        assert change(w,original,'，',immediate=True)==expected
    w.start('练习册.pdf');w.go(1)
    original=pixels(w)
    pick(w)
    change(w,original,'')
    pick(w)
    change(w,original,'、',immediate=True)
    src=folder/'source.png'
    with pdf.open('练习册.pdf') as d:
        d[1].get_pixmap(matrix=pdf.Matrix(2,2)).save(str(src))
    w.start(src)
    original=pixels(w)
    pick(w,MULTI)
    change(w,original,'？')
    out=folder/'changed.png'
    export_image(w.raw,src,out)
    with Image.open(src) as a,Image.open(out) as b:
        assert a.size==b.size
        # Keep the blank columns just inside the original punctuation cell
        # as well. Erasing from the cell boundary leaks left at 150% DPI.
        assert np.array_equal(np.asarray(a)[:,:782,:3],np.asarray(b)[:,:782,:3])


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    with TemporaryDirectory(dir='tmp') as folder:exercise(w,Path(folder))
    w.close()
    print('v30 OK')
