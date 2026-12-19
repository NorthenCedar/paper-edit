from app import *
import geometry_edit
from PySide6.QtTest import QTest
app=QApplication([])
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
w.start('练习册.pdf');w.select(100,454)
cur=w.inline.textCursor();cur.setPosition(1);cur.setPosition(4,QTextCursor.KeepAnchor)
w.inline.setTextCursor(cur)
w.boldBtn.click();assert text_format.styles(w.box)==((1,4,True,None),)
w.applyStyle('color',0x78562a);assert text_format.styles(w.box)==((1,4,True,0x78562a),)
w.clearBtn.click();assert not text_format.styles(w.box)
w.undoEdit(-1);assert text_format.styles(w.box)==((1,4,True,0x78562a),)
w.cancel()
w.modes[6].click()
hold=w.raw
w.gesture.press(115,109);w.gesture.move(170,109)
w.cancel();w.gesture.release(170,109)
assert w.raw is hold
with pdf.open('练习册.pdf') as d:
    page=d[0]
    ref=page.get_image_info(xrefs=True)[0]['xref']
    page.insert_image((340,400,440,434),xref=ref)
    image=Block(pdf.Rect(page.get_image_info()[0]['bbox']),kind='image')
    geometry_edit.apply(d,0,image,pdf.Rect(52,185,452,321))
    assert len(d[0].get_image_info())==2
    assert sum(abs(i['bbox'][0]-340)<1 for i in d[0].get_image_info())==1
with pdf.open('练习册.pdf') as d:
    b=native(d[0])[6]
    edit(d,0,b,b.text,'宋体',b.size,b.color,'智能排版',styles=[(2,5,True,0x128532)])
    export(d.tobytes(),None,'tmp/song6.pdf')
    with pdf.open('tmp/song6.pdf') as check:
        row=next(a for a in native(check[0]) if '东门出发' in a.text)
        print('song',row.styles)
        assert row.styles==((2,5,True,0x128532),)
with pdf.open() as d:
    d.new_page(width=400,height=450)
    b=Block(pdf.Rect(50,52,259,78),kind='add')
    text='正文内容。\n'*90+'重点说明'
    edit(d,0,b,text,'微软雅黑',14,0x224433,'自动续页',styles=[(len(text)-4,len(text),True,0xb42233)])
    assert len(d)>1
    assert any(s['color']==0xb42233 and s['text']=='重点说明' for b in d[-1].get_text('dict',flags=0)['blocks'] for l in b['lines'] for s in l['spans'])
print('undo, cancel, shared image, synthetic bold and continued page OK')
