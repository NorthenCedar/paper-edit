from engine import *
from typeset import space
from app import QApplication,Qt,STYLE,Light,QEvent,QPointF
from PySide6.QtGui import QEnterEvent
from PySide6.QtTest import QTest
from PIL import Image
import restore,time,io
def lights():
    app=QApplication([]);app.setStyleSheet(STYLE)
    for col in ['#ff5f57','#febc2e','#28c840']:
        lamp=Light(col,'test',lambda:None)
        lamp.setAttribute(Qt.WA_DontShowOnScreen);lamp.show()
        app.processEvents()
        ev=QEnterEvent(QPointF(10,13),QPointF(10,13),QPointF(10,13))
        app.sendEvent(lamp,ev);QTest.qWait(185)
        assert lamp.scaleMotion.currentValue()==1 and lamp.lightMotion.currentValue()==1
        pix=lamp.grab().toImage()
        pixels={pix.pixelColor(pix.width()//2+dx,pix.height()//2+dy).name() for dx in range(-3,4) for dy in range(-3,4)}
        print(col,pixels)
        assert all(abs(int(pixel[i:i+2],16)-min(255,round(int(col[i:i+2],16)*1.08)))<=2 for pixel in pixels for i in [1,3,5])
        app.sendEvent(lamp,QEvent(QEvent.Leave));QTest.qWait(170)
        assert lamp.lightMotion.currentValue()==0 and lamp.scaleMotion.currentValue()==0
        lamp.close()
def testlayout():
    for i,t in enumerate(('周末去看一场晚霞','周末去看两场日落','周末一起去看一场日落','旅途里的日落。'*300+'到此结束。')):
        d=pdf.open('练习册.pdf');p=d[0];b=native(p)[2]
        before=render(p,2)[0]
        report={}
        size,n=edit(d,0,b,t,b.family,b.size,b.color,'智能排版',report=report)
        print(report,n)
        assert size==32
        assert n>0 if i==3 else n==0
        if i!=3:
            assert t in d[0].get_text(sort=True)
            assert any(q.text==t for q in native(d[0]))
            after=render(d[0],2)[0]
            assert np.array_equal(before[290:],after[290:])
            if i==0:assert np.array_equal(before[:,:475],after[:,:475])
        else:
            assert '到此结束。' in ''.join(pg.get_text(sort=True) for pg in d).replace('\n','')
        d.close()
    d=pdf.open();p=d.new_page(width=400,height=400)
    p.insert_text((50,90),'Left',fontsize=14)
    p.insert_text((170,90),'Right',fontsize=14)
    p.draw_line((40,115),(350,115))
    b=native(p)[0];r,_=space(p,b)
    assert r.x1<170 and r.y1<115
    items=wrap('周末，我们一起去看日落（天气晴朗）。',font('微软雅黑'),16,80)
    assert all(x[0] not in '，。)' and x[-1] not in '（' for x in items)
    for t in ['中文测验段落。'*170+'结束标记', 'Example text for measuring word wraps. '*120+'End.']:
        d=pdf.open();p=d.new_page(width=500,height=600)
        b=Block(pdf.Rect(20,20,300,80),kind='add')
        edit(d,0,b,t,'微软雅黑',15,0,'智能排版')
        assert ''.join(t.split())==''.join(''.join(p.get_text() for p in d).split())
    print('smart flow OK')
def repairtest():
    d=pdf.open('练习册.pdf')
    b=Block(pdf.Rect(76,208,189,240),'湖畔漫步',27,'微软雅黑 粗体',0x133f41,'ocr')
    data=restore.prepare(d[0],b)
    for mode in ('智能修复','AI 笔画','AI 整框'):
        start=time.monotonic()
        result,label=restore.repair_data(data,mode)
        im=Image.open(io.BytesIO(result))
        print(label,round(time.monotonic()-start,2),np.percentile(np.array(im),[0,1,50]))
        im.save('tmp/'+mode+'.png')
        assert np.percentile(np.array(im),1)>130
if __name__=='__main__':
    lights()
    testlayout()
    repairtest()


