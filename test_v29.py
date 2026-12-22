"""Re-edit a searchable scan and export edited standalone pictures."""
from test_v28 import *
from test_v27 import settle
from PIL import Image
from unittest.mock import patch
from PySide6.QtWidgets import QFileDialog
import tempfile

def tails(w):
    area=pdf.Rect(40,268,458,401)
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,area),area,True)
    select(w,items)
    first=w.active.text.splitlines()[-1]
    original=pixels(w)
    for replacement in ['',' '+first[-3:]]:
        c=w.inline.textCursor();c.movePosition(QTextCursor.End)
        c.movePosition(QTextCursor.Left,QTextCursor.KeepAnchor,3)
        w.inline.setTextCursor(c)
        if replacement:w.inline.insertPlainText(replacement)
        else:c.removeSelectedText()
        preview(w)
        assert w.previewPic.toImage().copy(0,0,int(original.width()*.55),original.height())==original.copy(0,0,int(original.width()*.55),original.height())
        assert w.apply() and first[:-3]+replacement in w.page.get_text()
        w.saved=w.raw;select(w,items)
    w.inline.insertPlainText('aaa我真的');preview(w);assert w.apply()
    with tempfile.TemporaryDirectory(dir='tmp') as folder:
        from engine import export
        out=Path(folder)/'scan.pdf'
        export(w.raw,w.src,out)
        w.saved=w.raw;w.start(out);w.go(1)
        w.select(106,370);settle(w)
        assert w.active and w.active.kind=='ocr'
        c=w.inline.textCursor();c.setPosition(len(first));w.inline.setTextCursor(c)
        w.inline.insertPlainText(' ')
        preview(w)
        assert w.apply()
        assert any(l.text==first+' aaa我真的' and l.source.startswith('PaperScan:') for l in w.lines),w.lines
        w.saved=w.raw
    select(w,items)
    w.inline.insertPlainText('aaa我真的');preview(w);assert w.apply()
    def left(im):return im.copy(0,0,int(im.width()*395/600),im.height())
    original=left(pixels(w))
    for before,after in [('aaa我真的',' aaa我真的'),(' aaa我真的',''),('','啊啊'),('啊啊','啊啊啊啊啊啊啊啊啊啊啊啊啊啊啊啊')]:
        w.select(106,370);settle(w)
        assert w.active.text==first+before and w.active.kind=='ocr',(w.active.text,w.active.kind)
        c=w.inline.textCursor();c.movePosition(QTextCursor.End)
        if before:c.movePosition(QTextCursor.Left,QTextCursor.KeepAnchor,len(before))
        w.inline.setTextCursor(c)
        if after:w.inline.insertPlainText(after)
        else:c.removeSelectedText()
        preview(w)
        im=w.previewPic.toImage()
        assert left(im).copy(0,0,original.width(),int(im.height()*379/780))==original.copy(0,0,original.width(),int(im.height()*379/780)),after
        for row in w.inline.rows:assert row.stops[-1][1]<=w.liveFrame.x1+.5
        assert w.apply() and pixels(w)==im
        assert first+after in w.page.get_text().replace('\n',''),w.page.get_text()
    w.saved=w.raw

def legacy(w):
    from engine import FONTS,fontpath,edit,native
    from io import BytesIO
    with pdf.open() as d:
        p=d.new_page(width=300,height=180)
        buf=BytesIO();Image.new('RGB',(600,360),'ivory').save(buf,format='PNG')
        p.insert_image(p.rect,stream=buf.getvalue())
        buf=BytesIO();Image.new('RGB',(420,40),'ivory').save(buf,format='PNG')
        p.insert_image(pdf.Rect(16,81,226,101),stream=buf.getvalue())
        p.insert_text((15,95),'这是旧版编辑过的行',fontsize=16,fontfile=fontpath('宋体'),fontname='test')
        b=native(p)[0];report={}
        a=render(p,2)[0]
        edit(d,0,b,b.text+'啊啊',b.family,b.size,b.color,'智能排版',report=report,allow_continuation=False)
        assert np.array_equal(a[:,:284],render(p,2)[0][:,:284])
        assert report['box'].x1>=b.box.x1+31 and '啊啊' in p.get_text()

def pictures(w):
    from engine import export_image
    with tempfile.TemporaryDirectory(dir='tmp') as folder:
        src=Path(folder).resolve()/'输入.png'
        with pdf.open('练习册.pdf') as d:
            d[1].get_pixmap(matrix=pdf.Matrix(2,2)).save(str(src))
        data=src.read_bytes()
        with patch.object(QFileDialog,'getOpenFileName',return_value=(str(src),'')):
            w.openImageBtn.click()
        assert w.src==src and w.imageSize==(1200,1560) and '图片' in w.save.text()
        w.read(area=pdf.Rect(40,268,458,401)*(842/780))
        for _ in range(1600):
            QTest.qWait(20)
            if not w.busy:break
        assert w.active and '木桥' in w.active.text
        w.inline.moveCursor(QTextCursor.End)
        w.inline.insertPlainText('新字');preview(w);assert w.apply()
        for ext in ['png','jpg','webp','pdf']:
            out=src.with_name('修改.'+ext)
            with patch.object(QFileDialog,'getSaveFileName',return_value=(str(out),'')):
                w.saveAs()
            assert out.exists() and src.read_bytes()==data
            if ext=='pdf':
                with pdf.open(out) as d:assert '新字' in d[0].get_text()
            else:
                with Image.open(out) as im:
                    assert im.size==(1200,1560)
                    a=np.array(im.convert('RGB'))
                    assert a[718:758,800:860].min()<150
                    if ext=='png':assert np.array_equal(a[:650],np.array(Image.open(src))[:650])
        try:export_image(w.raw,src,src)
        except ValueError:pass
        else:raise AssertionError('overwrote input')
        assert src.read_bytes()==data
        src=src.with_name('透明.png')
        Image.new('RGBA',(811,501),(10,40,60,100)).save(src)
        w.start(src)
        out=src.with_name('透明另存.png')
        export_image(w.raw,src,out)
        with Image.open(out) as im:
            assert im.size==(811,501) and abs(im.getpixel((200,200))[3]-100)<=1
        w.start('练习册.pdf')
        assert not w.imageSize and 'PDF' in w.save.text()

if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    legacy(w)
    pictures(w)
    tails(w)
    w.close()
    print('v29 OK')
