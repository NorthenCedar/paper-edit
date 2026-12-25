"""Private font imports, restart, scan match and portable PDF export."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image,ImageFont,ImageDraw
from fontTools.ttLib import TTCollection,TTFont
from test_v32 import QApplication,Editor,STYLE,Qt,QTextCursor,preview,pixels,wait
from engine import FONTS,load,render,pdf,recognize,fontpath,export,export_image,native,np
from scan_match import Collection
from PySide6.QtGui import QFontDatabase
import local_fonts as library

HAN=Path('C:/Program Files/Microsoft Office/root/Office16/2052/ClgrFont/HYC4GFM.TTF')
HEAD='山川大地明月清光'
TAIL='江河湖海'

def scan(folder,face):
    src=folder/'山川.png'
    im=Image.new('RGB',(778,405),'#faf8f2')
    ImageDraw.Draw(im).text((50,128),HEAD,anchor='ls',font=ImageFont.truetype(str(face),46),fill='#223c39')
    im.save(src)
    return src


def cff_sample(path):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    fb=FontBuilder(1000,isTTF=False)
    names=['.notdef','box']
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({0x5c71:'box'})
    chars={}
    for n in names:
        pen=T2CharStringPen(1000,None)
        for x,y,w,h in [(100,100,800,80),(100,180,80,400),(460,180,80,650),(820,180,80,400)]:
            pen.moveTo((x,y));pen.lineTo((x+w,y));pen.lineTo((x+w,y+h));pen.lineTo((x,y+h));pen.closePath()
        chars[n]=pen.getCharString()
    fb.setupCFF('PaperHills',{},chars,{})
    fb.setupHorizontalMetrics({n:(1000,100) for n in names})
    fb.setupHorizontalHeader(ascent=900,descent=-100)
    fb.setupNameTable({'familyName':'Paper Hills','styleName':'Regular','psName':'PaperHills','fullName':'Paper Hills'})
    fb.setupOS2();fb.setupPost()
    fb.save(str(path))


def exercise(folder):
    system=set(FONTS)
    library.load(folder)
    before=set(FONTS)
    src=folder/'导入 1.TTF'
    src.write_bytes(Path('C:/Windows/Fonts/impact.ttf').read_bytes())
    original=src.read_bytes()
    bad=folder/'损坏.otf';bad.write_bytes(b'OTTOinvalid')
    names,skipped,errors=library.import_files([bad,src,src])
    assert len(names)==1 and skipped==1 and len(errors)==1,(names,skipped,errors)
    name=names[0]
    assert name in FONTS and src.read_bytes()==original and Path(fontpath(name))!=src
    src.unlink()
    library.unload()
    assert set(FONTS)==system
    library.load(folder)
    assert name in FONTS and Path(fontpath(name)).read_bytes()==original
    collection=TTCollection()
    collection.fonts=[TTFont(fontpath(n)) for n in ('Arial','Calibri')]
    multi=folder/'双字体.ttc';collection.save(multi);collection.close()
    added,skipped,errors=library.import_files([multi,multi])
    assert len(added)==2 and skipped==2 and not errors,(added,skipped,errors)
    assert all(n not in before for n in added)
    for n in [name]+added:library.remove(n)
    assert set(FONTS)==before and multi.exists()
    otf=folder/'山.otf'
    cff_sample(otf)
    added,_,errors=library.import_files([otf])
    assert added==['Paper Hills'] and not errors,(added,errors)
    assert library.is_cjk(added[0]) and library.supports(added[0],'山') and not library.supports(added[0],'海')
    library.remove(added[0])
    if not HAN.exists():return
    src=scan(folder,HAN)
    area=pdf.Rect(33,65,690,157)*(842/778)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1370,900);w.show()
    w.warn=lambda e: (_ for _ in ()).throw(AssertionError(e))
    w.start(src);w.read(area=area);wait(w)
    assert w.active.text==HEAD and w.active.family!='汉仪赵楷繁'
    w.inline.moveCursor(QTextCursor.End);w.inline.insertPlainText(TAIL)
    w.importFonts([HAN])
    family=w.family.currentText()
    assert family in library.entries and library.is_cjk(family),family
    assert w.box.toPlainText()==HEAD+TAIL and w.active.family==family and w.scanMatch.primary.family==family
    assert w.inline.textCursor().position()==len(HEAD+TAIL)
    w.undoEdit(-1);assert w.inline.toPlainText()==HEAD and w.family.currentText()==family
    w.undoEdit(1);assert w.inline.toPlainText()==HEAD+TAIL
    im=preview(w);assert w.apply() and pixels(w)==im
    dest=folder/'结果.png';export_image(w.raw,src,dest)
    a,b=[np.array(Image.open(p).convert('RGB')) for p in (src,dest)]
    y,x=np.where(np.any(a!=b,axis=2))
    assert x.min()>=50+len(HEAD)*46 and y.max()<153
    target=folder/'结果.pdf';export(w.raw,src,target)
    with pdf.open(target) as d:
        assert HEAD+TAIL in d[0].get_text()
    w.saved=w.raw;w.close()
    with pdf.open() as d:
        page=d.new_page()
        page.insert_text((40,90),TAIL,fontfile=fontpath(family),fontname='local',fontsize=20)
        assert native(page)[0].family==family,(native(page)[0],family)
    library.unload();library.load(folder)
    assert family in library.entries
    library.remove(family)
    assert HAN.exists() and set(FONTS)==before


if __name__=='__main__':
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    with TemporaryDirectory(dir='tmp') as td:
        root=Path(td).resolve()
        Editor.dataDir=lambda self:root
        try:exercise(root)
        finally:library.unload()
    print('v37 OK')
