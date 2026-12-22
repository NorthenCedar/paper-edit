"""Round-trip the supplied demo scan without relying on private documents."""
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from PySide6.QtGui import QTextCursor
from app import QApplication,Editor,STYLE,pix
from engine import pdf,recognize,render,np
from test_v22 import preview

def select(w,items):
    w.start('练习册.pdf');w.go(1)
    w.area=pdf.Rect(40,268,458,401)
    w.clickpoint=w.readCell=None;w.worker=SimpleNamespace(wait=lambda:None)
    w.recognized(items,None)
    w.inline.moveCursor(QTextCursor.End)
    QApplication.processEvents()

def drag(w):
    w.inline.insertPlainText('我真的')
    preview(w)
    img=w.previewPic.toImage()
    rows=list(w.inline.rows)
    r=pdf.Rect(w.liveFrame)
    handle=next(box.center().toPoint() for name,box,_,_ in w.paper._active_handles() if name=='right')
    target=handle+QPoint(round(55*w.z),0)
    QTest.mousePress(w.paper,Qt.LeftButton,Qt.NoModifier,handle)
    QTest.mouseMove(w.paper,target)
    assert w.paper.boxDrag and w.paper.boxDrag[0]=='right'
    assert w.inline.rows==rows,'resize discarded measured lines'
    QTest.mouseRelease(w.paper,Qt.LeftButton,Qt.NoModifier,target)
    preview(w)
    assert w.liveFrame.x1>=r.x1+53
    assert rows==w.inline.rows and img==w.previewPic.toImage()
    assert w.apply() and img==pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()
    assert '我真的' in w.page.get_text()
    w.select(106,370)
    assert w.active and w.active.kind=='ocr' and w.active.text.endswith('我真的')
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertPlainText('好');preview(w)
    assert w.apply() and '我真的好' in w.page.get_text().replace('\n','')
    w.history(-1)
    w.history(-1)

def match(w):
    assert w.family.currentText()=='宋体',w.family.currentText()
    before=render(w.page,4)[0]
    w.inline.insertPlainText('我真的')
    preview(w)
    assert w.report.get('reused')==2 and w.report.get('synthesized')==1,w.report
    assert w.apply()
    after=render(w.page,4)[0]
    assert np.array_equal(before[:1435],after[:1435])
    assert np.array_equal(before[:,:1588],after[:,:1588])
    assert '我真的' in w.page.get_text()
    w.history(-1)

def panel(w):
    w.inline.insertPlainText('我真的');preview(w)
    original=w.previewPic.toImage()
    rows=list(w.inline.rows)
    w.matchButton.click()
    QApplication.processEvents()
    assert w.matchPanel.isVisible() and len(w.matchPanel.options)>=3
    w.matchPanel.options[1].click();preview(w)
    assert w.previewPic.toImage()!=original and w.inline.rows==rows
    w.matchPanel.done.click()
    assert w.editPanel.isVisible()
    w.undoEdit(-1);preview(w)
    assert w.previewPic.toImage()==original
    w.undoEdit(1);preview(w)
    assert w.previewPic.toImage()!=original
    w.matchButton.click();w.matchPanel.auto.click();preview(w)
    assert w.previewPic.toImage()==original
    w.matchPanel.done.click()

def replace_word(w):
    old=w.box.toPlainText()
    start=old.index('木桥')
    cur=w.inline.textCursor()
    cur.setPosition(start);cur.setPosition(start+2,QTextCursor.KeepAnchor)
    w.inline.setTextCursor(cur);w.inline.insertPlainText('石桥')
    before=render(w.page,4)[0]
    preview(w)
    assert w.report.get('synthesized')==1,w.report
    assert w.apply() and '石桥' in w.page.get_text()
    after=render(w.page,4)[0]
    assert np.array_equal(before[:,:399],after[:,:399])
    assert np.array_equal(before[:,475:],after[:,475:])
    assert np.count_nonzero(before!=after)>100
    w.history(-1)

def punctuation(w):
    w.inline.insertPlainText('我真的。');preview(w)
    assert w.report.get('reused')==2 and w.report.get('synthesized')==2
    assert w.apply() and '我真的。' in w.page.get_text()
    w.history(-1)

def specimens(w):
    from PIL import Image,ImageDraw,ImageFont
    from io import BytesIO
    from scan_match import Collection
    from engine import FONTS,fontpath,Block
    for face in ('宋体','微软雅黑','楷体','仿宋','黑体','华文宋体','Arial','Arial Narrow',
                 'Calibri','Times New Roman','Times New Roman Bold','Georgia','Verdana','Consolas'):
        if face not in FONTS:continue
        text='Quiet garden' if face.isascii() else '傍晚风吹过水面'
        im=Image.new('RGB',(600,115),'#faf8f4')
        ImageDraw.Draw(im).text((26,23),text,font=ImageFont.truetype(fontpath(face),44),fill='#334849')
        yy,xx=np.where(np.asarray(im)[:,:,0]<130)
        box=pdf.Rect((min(xx)-3)/2,(min(yy)-3)/2,(max(xx)+4)/2,(max(yy)+4)/2)
        buf=BytesIO();im.save(buf,format='JPEG',quality=89)
        with pdf.open() as doc:
            page=doc.new_page(width=300,height=57.5)
            page.insert_image(page.rect,stream=buf.getvalue())
            b=Block(box,text,22,'Calibri' if face.isascii() else '等线',kind='ocr',baseline=18)
            result=Collection().fit(page,b)
            assert result.family==face,(face,result.family)

if __name__=='__main__':
    import sys
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1330,840);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    area=pdf.Rect(40,268,458,401)
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,area),area,True)
    for case in sys.argv[1:] or ['drag','match','panel','replace_word','punctuation','specimens']:
        select(w,items)
        globals()[case](w)
        w.cancel();print(case,'OK')
    w.saved=w.raw;w.close()
