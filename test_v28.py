"""Non-destructive per-run ink tuning, history and per-document isolation."""
from test_v27 import *

def open_span(w,values,word='我真的'):
    w.select(106,370);settle(w)
    c=w.inline.textCursor()
    i=w.active.text.index(word)
    c.setPosition(i);c.setPosition(i+len(word),QTextCursor.KeepAnchor)
    w.inline.setTextCursor(c);w.blurBtn.click()
    assert tuple(k.value() for k in w.inkSliders)==values,(w.scanMatch.tuning,values)
    assert w.unchanged() and settle(w)==w.base.toImage()

def pixels(w):
    return pix(w.page,w.z*max(1,w.devicePixelRatioF())).toImage()

def edit_span(w,values):
    w.setInkTuning(values)
    out=settle(w)
    assert not w.unchanged() and w.apply()
    assert pixels(w)==out
    return out

def exercise28(w,items):
    select(w,items)
    # Tuning an unsearchable scan must not require recognizing blurred pixels again.
    original=pixels(w)
    c=w.inline.textCursor();i=w.active.text.index('木桥')
    c.setPosition(i);c.setPosition(i+2,QTextCursor.KeepAnchor);w.inline.setTextCursor(c)
    w.blurBtn.click()
    edit_span(w,(180,0,0))
    open_span(w,(180,0,0),'木桥')
    w.autoInk.click();assert settle(w)==original and w.apply()
    w.saved=w.raw;select(w,items)
    w.inline.insertPlainText('aaa我真的');preview(w)
    assert w.apply()
    base=pixels(w)
    orig=(0,0,0)
    open_span(w,orig)
    soft=(180,22,-5);sharp=(-180,-10,-4)
    w.setInkTuning(sharp);direct=settle(w);w.cancel()
    open_span(w,orig)
    blurred=edit_span(w,soft)
    assert base!=blurred and direct!=blurred
    w.go(0);w.go(1)
    open_span(w,soft)
    assert edit_span(w,sharp)==direct
    w.history(-1);open_span(w,soft);w.cancel()
    w.history(1);open_span(w,sharp)
    w.autoInk.click();assert settle(w)==base
    assert w.apply() and pixels(w)==base
    open_span(w,orig);w.cancel()
    open_span(w,orig,'aaa')
    other=edit_span(w,(5,33,0))
    open_span(w,orig)
    edit_span(w,soft)
    open_span(w,(5,33,0),'aaa');w.cancel()
    open_span(w,soft);w.autoInk.click()
    assert settle(w)==other and w.apply()
    assert '我真的' in w.page.get_text()
    w.saved=w.raw
    select(w,items)
    w.inline.insertPlainText('我真的');preview(w)
    neutral=w.previewPic.toImage()
    w.setInkTuning(soft);preview(w);assert w.apply()
    open_span(w,soft)
    w.autoInk.click();assert settle(w)==neutral
    assert w.apply()
    open_span(w,orig)
    assert all(k.maximum()>v for k,v in zip(w.inkSliders,[100,100,12]))
    w.cancel();w.saved=w.raw

def specimen_fit():
    from PIL import Image,ImageDraw,ImageFont
    import scan_match,cv2 as cv
    from engine import Block,fontpath
    from io import BytesIO
    text='傍晚风吹过水面'
    im=Image.new('RGB',(600,130),'#faf8f4')
    ImageDraw.Draw(im).text((26,23),text,font=ImageFont.truetype(fontpath('宋体'),54),fill='#334849')
    fits=[]
    for sigma in (0,.6,1.15,1.8):
        rgb=np.asarray(im)
        if sigma:rgb=cv.GaussianBlur(rgb,(0,0),sigma)
        yy,xx=np.where(rgb[:,:,0]<150)
        box=pdf.Rect((min(xx)-5)/2,(min(yy)-5)/2,(max(xx)+6)/2,(max(yy)+6)/2)
        buf=BytesIO();Image.fromarray(rgb).save(buf,format='PNG')
        with pdf.open() as doc:
            page=doc.new_page(width=300,height=65);page.insert_image(page.rect,stream=buf.getvalue())
            line=Block(box,text,27,'宋体',kind='ocr',score=1,baseline=24)
            model=scan_match.Collection();model.fit(page,line)
            sample=model.primary
            assert sample and sample.family=='宋体'
            assert abs(sample.scale-108/64)<.12
            fits.append(sample.sigma)
    assert fits[0]<fits[1]<fits[2]<fits[3],fits
    print('measured softening',fits)

if __name__=='__main__':
    specimen_fit()
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e): raise AssertionError(e)
    w.warn=fail
    area=pdf.Rect(40,268,458,401)
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,area),area,True)
    exercise28(w,items)
    w.close()
    print('v28 OK')
