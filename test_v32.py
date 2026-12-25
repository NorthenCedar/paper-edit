"""Scan paragraph flow and visible empty lines, using the public booklet."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QPoint
from test_v30 import (QApplication,Editor,STYLE,Qt,QTextCursor,QTest,pdf,np,render,
                      pixels,wait,export,MULTI)
from test_v24 import select
from test_v31 import replace_text
from engine import recognize,Block


def preview(w):
    w.timer.stop();w.preview();wait(w)
    assert not w.layoutBlocked and w.inline.mapped(),w.info.text()
    return w.previewPic.toImage()


def check_caret(w):
    e=w.inline
    r=e.cursorRect()
    assert e.viewport().rect().contains(r), (e.geometry(),r)
    assert w.paper._active_frame().contains(r.translated(e.viewport().mapTo(w.paper,QPoint())))
    assert e.rows[-1].stops[-1][0]==e.textCursor().position()


def enter(w,items):
    select(w,items)
    original=pixels(w)
    before=w.liveFrame.y1
    QTest.keyClick(w.inline,Qt.Key_Return,Qt.ShiftModifier)
    assert w.inline.toPlainText().endswith('\n')
    assert len(w.inline.rows)==4 and w.liveFrame.y1>before+30,(w.liveFrame,len(w.inline.rows))
    check_caret(w)
    assert preview(w)==original
    check_caret(w)
    w.undoEdit(-1)
    assert len(w.inline.rows)==3
    w.undoEdit(1)
    check_caret(w)
    w.inline.insertPlainText('晚风吹过木桥。')
    im=preview(w)
    assert len(w.inline.rows)==4
    assert abs(w.inline.rows[-1].top-w.inline.rows[-2].top-35)<1
    assert w.apply() and pixels(w)==im
    assert '晚风吹过木桥。' in w.page.get_text()
    assert original.copy(0,0,original.width(),int(original.height()*390/780))==im.copy(0,0,im.width(),int(im.height()*390/780))
    w.history(-1);assert pixels(w)==original
    w.saved=w.raw


def flow(w,items,folder):
    select(w,items)
    before=render(w.page,2)[0]
    replace_text(w,'水面','水面上漂着小船')
    plan=w.scanLayout
    assert plan and not plan.error and len(w.inline.rows)==4
    assert [t for _,t,_,_ in plan.lines]==[
        '傍晚，风吹过水面上漂着小船，岸边的柳树轻轻','摇晃。我们在木桥上站了很久，等到第一颗星星','亮起。']
    im=preview(w)
    assert w.report['reused']>=32 and w.report['synthesized']<=5
    assert w.apply() and pixels(w)==im
    after=render(w.page,2)[0]
    assert np.array_equal(before[:648],after[:648])
    assert np.array_equal(before[648:690,:372],after[648:690,:372])
    assert np.array_equal(before[840:],after[840:])
    # Exact 2x source pixels, both within a line and across a wrap boundary.
    assert np.array_equal(before[720:755,100:712],after[720:755,202:814])
    assert np.array_equal(before[720:755,712:794],after[790:825,100:182])
    w.history(-1);assert np.array_equal(before,render(w.page,2)[0])
    w.history(1);assert np.array_equal(after,render(w.page,2)[0])
    out=folder/'flow.pdf'
    export(w.raw,w.src,out);w.saved=w.raw;w.start(out);w.go(1)
    w.select(75,363)
    assert len(w.active.region_lines)==3
    replace_text(w,'水面上漂着小船','水面')
    assert len(w.inline.rows)==2 and w.scanLayout.lines[0][1].endswith('摇晃。我们')
    im=preview(w);assert w.apply() and pixels(w)==im
    assert ''.join(w.page.get_text().split())==''.join(l.text for l in items[1:])
    cleared=render(w.page,2)[0][785:835,100:202]
    assert np.min(cleared)>225
    w.saved=w.raw


def type_then_enter(w,items):
    select(w,items)
    w.inline.insertPlainText('aaa我真的')
    before=preview(w)
    QTest.keyClick(w.inline,Qt.Key_Return,Qt.ShiftModifier)
    assert len(w.inline.rows)==4
    check_caret(w)
    assert before==preview(w)
    w.inline.insertPlainText('我也想去。')
    im=preview(w)
    assert w.apply() and pixels(w)==im
    assert w.page.get_text().strip().endswith('aaa我真的\n我也想去。')
    w.saved=w.raw


def navigation(w,items):
    select(w,items)
    replace_text(w,'水面','水面上漂着小船')
    e=w.inline
    c=e.textCursor()
    end=e.toPlainText().index('我们')
    c.setPosition(end);e.setTextCursor(c)
    QTest.keyClick(e,Qt.Key_Left)
    assert e.textCursor().position()==end-2
    QTest.keyClick(e,Qt.Key_Right)
    assert e.textCursor().position()==end
    QTest.keyClick(e,Qt.Key_Backspace)
    assert '摇晃我们' in e.toPlainText().replace('\n','')
    preview(w)
    w.cancel()


def manual(w,items):
    select(w,items)
    c=w.inline.textCursor()
    c.setPosition(w.active.text.index('岸边'));w.inline.setTextCursor(c)
    QTest.keyClick(w.inline,Qt.Key_Return,Qt.ShiftModifier)
    assert len(w.inline.rows)==4 and w.scanLayout.lines[1][3]
    assert w.inline.rows[2].stops[0][0]==w.inline.textCursor().position()
    preview(w);assert w.apply()
    w.select(75,333)
    replace_text(w,'水面','清澈的水面')
    preview(w)
    assert w.scanLayout.lines[1][3] and w.scanLayout.lines[1][1].startswith('岸边')
    w.cancel();w.saved=w.raw


def empty_rows(w):
    for case in ('native','add'):
        w.start('练习册.pdf')
        if case=='add':
            with pdf.open() as d:
                d.new_page(width=600,height=780)
                w.reset(d.tobytes(),0)
            w.begin(Block(pdf.Rect(90,241,475,268),'',14,'微软雅黑',0x253832,'add',baseline=11))
            w.inline.insertPlainText('换行');preview(w)
        else:w.select(94,454)
        w.inline.moveCursor(QTextCursor.End)
        for i in range(2 if case=='add' else 1):
            bottom=w.liveFrame.y1
            QTest.keyClick(w.inline,Qt.Key_Return,Qt.ShiftModifier)
            assert w.liveFrame.y1>bottom
            check_caret(w)
            preview(w);check_caret(w)
        w.inline.insertPlainText('新行')
        preview(w);assert w.apply() and '新行' in w.page.get_text()
        w.saved=w.raw


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,MULTI),MULTI,True)
    enter(w,items)
    type_then_enter(w,items)
    navigation(w,items)
    with TemporaryDirectory(dir='tmp') as folder:flow(w,items,Path(folder))
    manual(w,items)
    empty_rows(w)
    w.close();print('v32 OK')
