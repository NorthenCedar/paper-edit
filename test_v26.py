"""Scan ink controls on the public practice sheet, including live preview and PDF output."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage,QTextCursor
from PySide6.QtTest import QTest
from app import QApplication,Editor,STYLE,pix
from engine import pdf,recognize,render,np
from test_v24 import select,preview
from test_v25 import sharpness

def rgb(im):
    a=im.convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(a.constBits(),dtype=np.uint8).reshape(a.height(),-1)[:,:a.width()*3].reshape(a.height(),-1,3).copy()

def detail(im):
    z=im.width()/600
    return rgb(im)[round(z*356):round(z*383),round(z*397):round(z*435)]

def extent(a):
    y,x=np.where(a[:,:,0]<177)
    return np.ptp(y)+1

def exercise(w,items):
    select(w,items)
    assert w.blurBtn.isVisible() and w.blurBtn.isEnabled()
    w.blurBtn.click();QApplication.processEvents()
    assert w.inkBar.isVisible()
    w.resize(1020,665);QTest.qWait(90)
    assert w.inkBar.height()>=w.inkBar.minimumSizeHint().height()
    assert w.scaleSlider.isVisible() and w.applyBtn.isVisible()
    w.resize(1330,840);QTest.qWait(90)
    w.blurSlider.setValue(-30);preview(w)
    assert w.unchanged() and w.previewPic.toImage()==w.base.toImage()
    w.autoInk.click()
    w.inline.insertPlainText('啊啊');preview(w)
    auto=w.previewPic.toImage()
    rows=list(w.inline.rows)
    def current():
        for _ in range(150):
            QTest.qWait(15)
            if not w.timer.isActive() and not w.job:break
        assert not w.timer.isActive() and not w.job
        assert w.inline.rows==rows and w.applyBtn.isEnabled(),w.info.text()
        image=w.previewPic.toImage()
        edge=round(image.width()*395/600)
        assert auto.copy(0,0,edge,image.height())==image.copy(0,0,edge,image.height())
        return image
    w.blurSlider.setSliderDown(True)
    w.blurSlider.setValue(-45);w.blurSlider.setValue(-100)
    w.blurSlider.setSliderDown(False)
    sharp=current()
    w.undoEdit(-1);assert current()==auto and w.blurSlider.value()==0
    w.undoEdit(1);assert current()==sharp and w.blurSlider.value()==-100
    w.blurSlider.setValue(100);soft=current()
    edges=[sharpness(detail(i))[0] for i in (sharp,auto,soft)]
    print('sharp, auto, soft',edges)
    assert edges[0]>edges[1]>edges[2]
    w.autoInk.click();assert current()==auto
    w.weightSlider.setValue(-70);light=current()
    w.weightSlider.setValue(70);bold=current()
    assert detail(light).mean()>detail(auto).mean()>detail(bold).mean()
    w.weightSlider.setValue(0)
    w.scaleSlider.setValue(-12);small=current()
    w.scaleSlider.setValue(12);big=current()
    heights=[extent(detail(i)) for i in (small,auto,big)]
    print('small, auto, big',heights)
    assert heights[0]<heights[1]<heights[2]
    w.blurSlider.setValue(-67);w.weightSlider.setValue(-15)
    saved=current()
    w.blurBtn.click();assert not w.inkBar.isVisible() and w.ocrTuneRow.isVisible()
    assert w.apply() and '啊啊' in w.page.get_text()
    assert pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()==saved
    with pdf.open(stream=w.doc.tobytes(),filetype='pdf') as d:
        assert pix(d[1],w.z*max(1,w.devicePixelRatioF())).toImage()==saved
    w.history(-1)
    select(w,items)
    cursor=w.inline.textCursor()
    start=w.box.toPlainText().index('木桥')
    cursor.setPosition(start);cursor.setPosition(start+1,QTextCursor.KeepAnchor)
    w.inline.setTextCursor(cursor);w.inline.insertPlainText('石');preview(w)
    original=w.previewPic.toImage()
    w.setInkTuning((-46,22,-6));preview(w)
    changed=w.previewPic.toImage()
    assert original!=changed and w.report.get('synthesized')==1
    import tempfile,recovery
    with tempfile.TemporaryDirectory(dir='tmp') as folder:
        journal=recovery.Journal(w,folder)
        try:
            journal.flush()
            w.cancel()
            journal.load_state(journal.folder)
            preview(w)
            assert w.scanMatch.tuning==(-46,22,-6)
            assert changed==w.previewPic.toImage()
        finally:journal.close()
    w.cancel();w.saved=w.raw
    select(w,items)
    assert w.scanMatch.tuning==(0,0,0) and not w.inkBar.isVisible()
    w.cancel();w.go(0);w.begin(w.lines[0])
    assert not w.blurBtn.isVisible() and not w.inkBar.isVisible()
    w.cancel()

if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1330,840);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    area=pdf.Rect(40,268,458,401)
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,area),area,True)
    exercise(w,items)
    w.saved=w.raw;w.close()
    print('v26 OK')
