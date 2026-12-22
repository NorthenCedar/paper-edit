from app import *
import widget_events
from PySide6.QtTest import QTest
import time,faulthandler
faulthandler.dump_traceback_later(130,exit=True)
def demo():
    with pdf.open() as d:
        p=d.new_page(width=550,height=460)
        def put(x,y,s,n=14,color=0x233532):
            p.insert_text((x,y),s,fontname='MO',fontfile=fontpath('微软雅黑'),fontsize=n,color=rgb(color))
        put(36,60,'周末读书会',25,0x165437)
        put(36,91,'活动安排    /    试着点击表格中的任意一格，按 Tab 继续。',12)
        p.draw_rect((35,120,515,164),fill=rgb(0xddece5),color=None)
        for i in range(6):p.draw_line((35,120+44*i),(515,120+44*i),color=rgb(0x79968b),width=.8)
        for x in (35,195,355,515):p.draw_line((x,120),(x,340),color=rgb(0x79968b),width=.8)
        for i,row in enumerate([('时间','主题','地点'),('09:00','自由阅读','阅览室'),('10:00','小组讨论','花园'),('11:00','分享心得',''),('12:00','午餐','餐厅')]):
            for j,s in enumerate(row):
                if s:put(115+160*j-font('微软雅黑').text_length(s,fontsize=14)/2,147+44*i,s)
        put(36,389,'第一页是普通 PDF，第二页是相同内容的模拟扫描件。',11,0x52685f)
        pix=p.get_pixmap(matrix=pdf.Matrix(2,2))
        q=d.new_page(width=550,height=460);q.insert_image(q.rect,pixmap=pix)
        d.subset_fonts();d.save('tmp/table-demo.pdf',deflate=True)
def fail(e):raise AssertionError(e)
def idle():
    for i in range(1500):
        app.processEvents()
        if not (w.busy or w.job):return
        time.sleep(.03)
    fail('timeout')
def page(n):
    app.processEvents()
    assert (w.index+1,w.pages.currentRow()+1,w.pageNo.value())==(n,n,n),(w.index,w.pages.currentRow(),w.pageNo.value())
def thumb(n):
    widget_events.mouseClick(w.pages.viewport(),Qt.LeftButton,pos=w.pages.visualItemRect(w.pages.item(n-1)).center())
    page(n)
def click(x,y):
    widget_events.mouseClick(w.paper,Qt.LeftButton,pos=QPointF(x*w.z,y*w.z).toPoint())
    app.processEvents()
demo()
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.warn=fail;w.show();w.start('练习册.pdf')
page(1)
assert not cells.locate(w.page)
thumb(2)
w.begin(Block(pdf.Rect(70,104,312,144),'一封来自湖边的信',25,'宋体',0x284342,'ocr'))
assert w.prevPage.isEnabled() and all(t.isEnabled() for t in w.modes)
w.prevPage.click();page(1)
click(112,110);assert w.active
w.modes[1].click();assert w.mode==1 and not w.active
w.modes[0].click();click(110,110)
w.box.setPlainText('周末去看日落')
w.proofreading();print(w.report);assert w.report['font']=='PDF 原字形'
thumb(2);assert not w.active
assert '周末去看日落' in w.doc[0].get_text(sort=True)
w.pageNo.setFocus();w.pageNo.selectAll();QTest.keyClick(w.pageNo,Qt.Key_1);QTest.keyClick(w.pageNo,Qt.Key_Return)
page(1)
click(110,110)
QTest.keyClick(w.inline,Qt.Key_PageDown,Qt.ControlModifier)
page(2)
w.prevPage.click();page(1)
w.begin(Block(pdf.Rect(76,208,189,240),'湖畔漫步',27,'微软雅黑 粗体',0x133f41,'ocr'))
w.box.setPlainText('碧水青山')
w.nextPage.click();idle();page(2);assert '碧水青山' in w.doc[0].get_text(sort=True)
print('navigation OK')
export(w.raw,w.src,'tmp/font4.pdf')
w.saved=w.raw;w.start('tmp/table-demo.pdf');w.modes[5].click();app.processEvents()
print('cells',len(w.cellRects));assert len(w.cellRects)==15
click(255,185);assert w.active.text=='自由阅读'
w.inline.insertPlainText('安静阅读')
QTest.keyClick(w.inline,Qt.Key_Tab);app.processEvents()
assert w.active.text=='阅览室'
QTest.keyClick(w.inline,Qt.Key_Tab,Qt.ShiftModifier)
assert w.active.text=='安静阅读'
click(410,276);idle();assert w.active.kind=='add'
w.box.setPlainText('湖边小屋')
click(256,227);assert w.active.text=='小组讨论'
w.inline.insertPlainText('讨论本周最喜欢的一个故事')
w.proofreading();app.processEvents()
w.grab().scaledToWidth(1100,Qt.SmoothTransformation).save('tmp/grid-ui.png')
w.nextPage.click();page(2)
assert len(w.cellRects)==15
click(256,185);idle();print('scan cell',w.active);assert w.active.kind=='ocr' and '阅读' in w.active.text
w.box.setPlainText('共读时光')
w.prevPage.click();idle();page(1)
assert '共读时光' in w.doc[1].get_text()
export(w.raw,w.src,'tmp/grid4.pdf')
with pdf.open('tmp/grid4.pdf') as d:
    assert len(cells.locate(d[0]))==len(cells.locate(d[1]))==15
    s=''.join(d[0].get_text().split())
    assert '安静阅读' in s and '湖边小屋' in s and '阅览室' in s and '讨论本周最喜欢的一个故事' in s and '自由阅读' not in s,s
print('native and scanned table edits OK')
