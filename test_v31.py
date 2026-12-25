"""In-place scan edits on the public booklet. No personal input files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtGui import QPainter
from test_v30 import (QApplication,Editor,STYLE,Qt,QTextCursor,pdf,np,render,rgb,
                      pixels,wait,export,PREFIX,MULTI,scan_preview)
from test_v24 import select
from engine import recognize


def replace_text(w,before,after):
    text=w.inline.toPlainText()
    i=text.index(before)
    c=w.inline.textCursor()
    c.setPosition(i);c.setPosition(i+len(before),QTextCursor.KeepAnchor)
    w.inline.setTextCursor(c)
    if after:w.inline.insertPlainText(after)
    else:c.removeSelectedText()


def unchanged(a,b,slots):
    # Source is a 2x scan with 34px full-width cells, starting at (100,720).
    assert a.shape==b.shape
    z=a.shape[1]/600
    diff=np.any(a!=b,axis=2)
    for n in slots:
        x=50+17*n
        region=np.s_[round(z*358):round(z*380),int(z*x):int(np.ceil(z*(x+17)))]
        assert diff[region].sum()>5,n
        diff[region]=False
    y,x=np.where(diff)
    assert not len(x),(len(x),x.min()/z,x.max()/z,y.min()/z,y.max()/z)


def apply(w,expected,slots):
    original=render(w.page,4)[0]
    base=rgb(pixels(w))
    draft=None
    if w.scanDraft:
        im=w.pic.toImage().copy()
        with QPainter(im) as p:
            p.scale(w.devicePixelRatioF(),w.devicePixelRatioF())
            scan_preview.paint(w,p)
        draft=rgb(im)
    w.timer.stop();w.preview();wait(w)
    assert not w.layoutBlocked,w.info.text()
    im=w.previewPic.toImage()
    unchanged(base,rgb(im),slots)
    assert draft is not None
    unchanged(base,draft,slots)
    assert w.apply() and pixels(w)==im
    unchanged(original,render(w.page,4)[0],slots)
    assert w.page.get_text().strip()==expected,repr(w.page.get_text())
    assert any(b.source.startswith('PaperScan:') and b.text==expected for b in w.lines)
    w.saved=w.raw


def calibration(w,items):
    from dataclasses import replace
    from scan_match import Collection,key
    select(w,items)
    row=w.active.region_lines[-1]
    sample=w.scanMatch.primary
    # Withhold all reusable glyphs so this tests unseen characters.
    model=Collection()
    model.samples[key(row)]=replace(sample,glyphs={})
    with pdf.open('练习册.pdf') as d:
        p=d[1]
        area=pdf.Rect(50,359,390,379)
        original=render(p,2,area)[0]
        assert model.draw(p,row,PREFIX,50,row.box.y0+row.baseline+50,row.size,{})
        actual=render(p,2,area+(0,50,0,50))[0]
    def metrics(a):
        ink=np.clip((250-a.mean(2))/185,0,1)
        edge=sum(np.square(np.diff(ink,axis=axis)).sum() for axis in [0,1])
        return np.array([ink.sum(),np.sqrt(edge/np.square(ink).sum())])
    errors=[];scores=[]
    for i,c in enumerate(PREFIX):
        if c=='，':continue
        a,b=[img[:,34*i:34*i+34] for img in (original,actual)]
        scores.append(metrics(b)/metrics(a))
        errors.append(np.mean(np.abs(a.astype(float)-b)))
    coverage,sharpness=np.median(abs(np.array(scores)-1),axis=0)
    print('ink, edge and pixel errors',coverage,sharpness,np.median(errors))
    assert coverage<.035 and sharpness<.07 and np.median(errors)<7
    w.cancel()


def shifting(w,items):
    for old,new,slot,shift in [('等','再等',11,1),('木桥','桥',3,-1),('，等','等',10,-1)]:
        select(w,items)
        a=render(w.page,2)[0]
        replace_text(w,old,new)
        w.timer.stop();w.preview();wait(w)
        im=w.previewPic.toImage()
        assert w.apply() and pixels(w)==im
        b=render(w.page,2)[0]
        start=100+slot*34
        assert np.array_equal(a[:,:start],b[:,:start]),old
        x=start+max(0,-shift)*34
        assert np.array_equal(a[720:755,x:794],b[720:755,x+34*shift:794+34*shift]),new
        assert w.page.get_text().strip()==(PREFIX+'。').replace(old,new)
        w.saved=w.raw


def middle(w,items,folder):
    select(w,items)
    replace_text(w,'久，等','久；等')
    line=PREFIX.replace('，','；')+'。'
    apply(w,line,[10])
    first=pixels(w)
    w.select(106,370);wait(w)
    replace_text(w,'木','石')
    replace_text(w,'；','？')
    replace_text(w,'亮','升')
    line=line.replace('木','石').replace('；','？').replace('亮','升')
    apply(w,line,[3,10,18])
    second=pixels(w)
    w.history(-1);assert pixels(w)==first
    w.history(1);assert pixels(w)==second
    out=folder/'middle.pdf'
    export(w.raw,w.src,out)
    w.start(out);w.go(1)
    assert pixels(w)==second
    w.select(106,370);wait(w)
    replace_text(w,'等','盼')
    apply(w,line.replace('等','盼'),[11])


def mixed(w):
    w.start('练习册.pdf');w.go(1)
    w.select(106,370);wait(w)
    replace_text(w,'起。','起，aaa我真的')
    w.timer.stop();w.preview();wait(w)
    assert w.apply()
    w.select(106,370);wait(w)
    replace_text(w,'久，','久,')
    line=PREFIX.replace('，',',')+'，aaa我真的'
    apply(w,line,[10])
    w.select(106,370);wait(w)
    replace_text(w,',','、')
    apply(w,line.replace(',','、'),[10])


def long_scan():
    from io import BytesIO
    from PIL import Image,ImageDraw,ImageFont
    from engine import Block,edit,fontpath
    from scan_match import Collection
    from region_edit import group
    text='春风吹过，湖面泛起波纹。'*4+'风起。'
    src=Image.new('RGB',(34*len(text)+40,100),'ivory')
    ImageDraw.Draw(src).text((20,22),text,font=ImageFont.truetype(fontpath('宋体'),34),fill='#2b4347')
    buf=BytesIO();src.save(buf,format='PNG')
    with pdf.open() as doc:
        page=doc.new_page(width=src.width/2,height=50)
        page.insert_image(page.rect,stream=buf.getvalue())
        before=render(page,2)[0]
        row=Block(pdf.Rect(8,9,page.rect.width-18,32),text,17,'宋体',kind='ocr',score=.99,baseline=16)
        model=Collection()
        b=model.fit(page,group([row]))
        new=text.replace('，','；',1)
        edit(doc,0,b,new,b.family,b.size,b.color,'智能排版',scan_match=model)
        after=render(page,2)[0]
        y,x=np.where(np.any(before!=after,axis=2))
        assert 20+4*34<=x.min()<x.max()<20+5*34
        assert page.get_text().strip()==new


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.dataDir=lambda:Path('tmp').resolve()
    def fail(e):raise AssertionError(e)
    w.warn=fail
    with pdf.open('练习册.pdf') as d:items=recognize(*render(d[1],2.2,MULTI),MULTI,True)
    long_scan()
    calibration(w,items)
    mixed(w)
    shifting(w,items)
    with TemporaryDirectory(dir='tmp') as folder:middle(w,items,Path(folder))
    w.close();print('v31 OK')
