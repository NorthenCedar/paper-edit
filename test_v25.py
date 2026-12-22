"""Cold-start selection, punctuation and sharpness of mixed OCR additions."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QInputMethodEvent,QTextCursor
from app import QApplication,Editor,STYLE,pix
from engine import pdf,render,np
import cv2 as cv
from test_v22 import preview

def sharpness(image):
    grey=cv.cvtColor(image,cv.COLOR_RGB2GRAY).astype('float32')
    ink=np.maximum(np.median(grey)-grey,0)
    energy=np.sum(np.diff(ink,axis=0)**2)+np.sum(np.diff(ink,axis=1)**2)
    return float(np.sqrt(energy/max(1,np.sum(ink**2)))),float(np.percentile(ink,98))

def exercise(w,coords):
    w.start('练习册.pdf');w.go(1)
    w.read(area=pdf.Rect(coords))
    for _ in range(1600):
        QTest.qWait(20)
        if not w.busy:break
    assert w.active and not w.busy
    w.inline.moveCursor(QTextCursor.End)
    print('selection',coords,'last text',repr(w.active.text[-5:]),'edge',w.active.region_lines[-1].box.x1)
    y=w.inline.cursorRect().top()
    for _ in range(3):
        QTest.keyClick(w.inline,Qt.Key_A)
        assert w.inline.cursorRect().top()==y
        preview(w)
        assert w.report['rows']==3 and w.inline.cursorRect().top()==y,'unexpected wrap at punctuation'
    assert w.box.toPlainText().endswith('亮起。aaa')
    ime=QInputMethodEvent();ime.setCommitString('这个字有点糊');QApplication.sendEvent(w.inline,ime)
    preview(w)
    assert len(w.inline.rows)==3 and w.report.get('synthesized',0)>=6
    before=w.previewPic.toImage()
    assert w.apply()
    assert before==pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()
    assert '亮起。aaa这个字有点糊' in w.page.get_text().replace('\n','')
    for z in [1.5,1.875,2.,3.]:
        old=sharpness(render(w.page,z,pdf.Rect(294,360,389,378))[0])
        new=sharpness(render(w.page,z,pdf.Rect(422,360,519,378))[0])
        print('scale',z,'edge and contrast ratio',round(new[0]/old[0],3),round(new[1]/old[1],3))
        assert .76<new[0]/old[0]<1.19 and .86<new[1]/old[1]<1.12
    w.history(-1)

def reused(w):
    w.start('练习册.pdf');w.go(1)
    from engine import recognize
    from region_edit import group
    area=pdf.Rect(40,268,458,401)
    w.begin(group(recognize(*render(w.page,2.2,area),area,True)))
    w.inline.insertPlainText('aaa第一颗星星亮起');preview(w)
    assert w.report['reused']>=6
    assert w.apply()
    for scale in [1.875,2.,3.]:
        src=sharpness(render(w.page,scale,pdf.Rect(294,360,389,378))[0])
        dst=sharpness(render(w.page,scale,pdf.Rect(422,360,519,378))[0])
        print('repeat',scale,dst[0]/src[0],dst[1]/src[1])
        assert .78<dst[0]/src[0]<1.2 and .88<dst[1]/src[1]<1.14
    w.history(-1)

def obstacles():
    from engine import _scan_ending
    from line_tail import _room
    a=np.full((40,160,3),245,np.uint8)
    a[4:36,93:97]=40
    for fill in (-1,1):
        m=a.copy()
        cv.circle(m,(104,31),4,(40,40,40),fill)
        x,txt=_scan_ending(m,0,0,100,40,'测试')
        if fill<0:assert x==100 and txt=='测试'
        else:assert x>=109 and txt=='测试。'
    a[:,103:106]=40
    assert _scan_ending(a,0,0,100,40,'测试')==(100,'测试')
    with pdf.open() as d:
        p=d.new_page(width=300,height=140)
        p.draw_line((124,15),(124,100),width=1.5)
        assert not _room(p,100,152,60,16,True)

if __name__=='__main__':
    import sys
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1330,840);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(msg):raise AssertionError(msg)
    w.warn=fail
    selections=[(38,266,485,422),(40,268,458,401),(26,266,466,399),(38,265,486,422)]
    for i in ([int(v) for v in sys.argv[1:]] or range(len(selections))):
        exercise(w,selections[i])
    obstacles();reused(w)
    w.saved=w.raw;w.close()
    print('v25 OK')
