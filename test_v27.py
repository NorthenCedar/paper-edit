"""Retouch existing scan ink after applying, without retyping the text."""
from test_v26 import QApplication,Editor,STYLE,Qt,Path,QTextCursor,QTest,pdf,pix,render,recognize,select,preview,rgb,np
from PySide6.QtGui import QPalette,QColor
from PySide6.QtWidgets import QMessageBox,QInputDialog,QColorDialog

def dialogs(w):
    question=QMessageBox(QMessageBox.Question,'有未保存的修改','继续将丢弃未保存的修改。确定继续吗？',
                         QMessageBox.Yes|QMessageBox.No,w)
    question.setDefaultButton(QMessageBox.No)
    for dlg in (question,QInputDialog(w),QColorDialog(w)):
        dlg.setAttribute(Qt.WA_DontShowOnScreen)
        dlg.show();QApplication.processEvents()
        im=dlg.grab().toImage()
        assert im.pixelColor(4,4).lightness()>200,type(dlg)
        if dlg is question:
            assert np.mean(rgb(im)>210)>.68
            for button in dlg.buttons():
                fg=button.palette().buttonText().color().lightness()
                bg=button.palette().button().color().lightness()
                assert abs(fg-bg)>100,(fg,bg)
        dlg.close()


def menus(w):
    for widget in (w.inline,w.box):
        menu=widget.createStandardContextMenu()
        menu.ensurePolished();menu.resize(menu.sizeHint())
        im=menu.grab().toImage()
        a=rgb(im)
        assert np.mean(a>215)>.65,'dark or transparent context menu'
        assert np.mean(a<85)>.001,'unreadable labels'
        assert im.pixelColor(6,6).alpha()==255
        menu.deleteLater()

def settle(w):
    for _ in range(120):
        QTest.qWait(10)
        if not w.timer.isActive() and not w.job:break
    assert not w.job and not w.timer.isActive()
    assert w.applyBtn.isEnabled(),w.info.text()
    return w.previewPic.toImage()

def choose(widget):
    c=widget.textCursor();c.movePosition(QTextCursor.End)
    c.movePosition(QTextCursor.Left,QTextCursor.KeepAnchor,3)
    widget.setTextCursor(c)
    assert c.selectedText()=='我真的'

def exercise(w,items):
    select(w,items)
    # Previously untouched scan, with no embedded text layer.
    c=w.inline.textCursor();c.movePosition(QTextCursor.Left,QTextCursor.KeepAnchor,3)
    w.inline.setTextCursor(c);w.blurBtn.click();w.weightSlider.setValue(85)
    assert settle(w)!=w.base.toImage()
    w.autoInk.click();assert settle(w)==w.base.toImage()
    w.cancel();select(w,items)
    w.inline.insertPlainText('aaa我真的')
    preview(w);assert w.apply()
    w.select(106,370);settle(w)
    before=w.base.toImage();text=w.page.get_text()
    w.blurSlider.setValue(80)
    assert settle(w)!=before
    w.autoInk.click();assert settle(w)==before
    choose(w.inline)
    print('reopened',w.active.text[-6:])
    assert w.blurBtn.isVisible() and w.blurBtn.isEnabled(),'missing controls after apply'
    w.blurBtn.click();QTest.qWait(100)
    def geometry():
        return tuple((k.mapTo(w.editPanel,k.rect().center()).y(),k.height()) for k in [*w.inkSliders,w.info,w.applyBtn])
    layout=geometry()
    rows=list(w.inline.rows)
    for slider,values in [(w.blurSlider,(40,100,-100)),(w.weightSlider,(-60,-100)),(w.scaleSlider,(-9,12))]:
        slider.setSliderDown(True)
        for value in values:
            prior=w.previewPic.toImage()
            slider.setValue(value);QTest.qWait(12)
            assert layout==geometry(),(layout,geometry())
            current=settle(w)
            assert layout==geometry()
            assert prior!=current and current!=before and not w.unchanged()
            assert w.inline.rows==rows and w.inline.textCursor().selectedText()=='我真的'
            edge=round(420*current.width()/600)
            assert before.copy(0,0,edge,current.height())==current.copy(0,0,edge,current.height())
        slider.setSliderDown(False)
    w.autoInk.click()
    assert settle(w)==before and w.unchanged()
    w.undoEdit(-1);assert settle(w)==current
    w.undoEdit(1);assert settle(w)==before
    w.box.setFocus();choose(w.box)
    w.weightSlider.setValue(85);output=settle(w)
    assert output!=before
    assert w.apply() and w.page.get_text()==text
    with pdf.open(stream=w.doc.tobytes(),filetype='pdf') as d:
        assert pix(d[1],w.z*max(1,w.devicePixelRatioF())).toImage()==output
    w.history(-1)
    assert pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()==before

if __name__=='__main__':
    import sys
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    pal=app.palette()
    for role in (QPalette.Window,QPalette.Base):pal.setColor(role,QColor('#161616'))
    app.setPalette(pal)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    area=pdf.Rect(40,268,458,401)
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,area),area,True)
    dialogs(w)
    if 'menu' not in sys.argv:exercise(w,items)
    w.saved=w.raw
    select(w,items);w.inline.selectAll();w.box.selectAll()
    menus(w)
    w.cancel();w.saved=w.raw;w.close()
    print('v27 OK')
