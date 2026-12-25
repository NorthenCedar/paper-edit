"""Bundled fonts, private imports and matching on short scanned headings."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image,ImageDraw,ImageFilter,ImageFont
from PySide6.QtWidgets import QApplication,QWidget
from engine import FONTS,fontpath,load,pdf,Block,local_alias,guess_font
from font_dialog import FontDialog
import local_fonts as library
import scan_match
import numpy as np
import cv2 as cv
from engine import font,edit,export


def portable(root,names):
    # Text extraction alone cannot detect sparse CFF CIDs rendered as wrong glyphs.
    dest=root/'八款字体.pdf'
    text='清风徐来水波不兴'
    with pdf.open() as doc:
        page=doc.new_page(width=565,height=604)
        for i,name in enumerate(names):
            y=36+i*70
            block=Block(pdf.Rect(48,y,520,y+48),'',30,name,kind='add')
            edit(doc,0,block,text,name,30,0x223c39)
        export(doc.tobytes(),None,dest)
    with pdf.open(dest) as doc:
        page=doc[0]
        assert page.get_text().count(text)==len(names)
        for i,name in enumerate(names):
            y=70+i*70
            pix=page.get_pixmap(matrix=pdf.Matrix(2,2),clip=pdf.Rect(37,y-40,505,y+18),colorspace=pdf.csGRAY)
            target=255-np.frombuffer(pix.samples,dtype=np.uint8).reshape(pix.height,pix.width)
            f=ImageFont.truetype(fontpath(name),60)
            x=22
            for ch in text:
                mask=f.getmask(ch,mode='L')
                sample=np.array(mask,dtype=np.uint8).reshape(mask.size[::-1])
                part=target[:,round(x)-12:round(x)+80]
                score=cv.minMaxLoc(cv.matchTemplate(part,sample,cv.TM_CCOEFF_NORMED))[1]
                assert score>.85,(name,ch,score)
                x+=font(name).text_length(ch,fontsize=60)


def heading(root,name,text,px,blur):
    im=Image.new('RGB',(778,405),'#faf8f2')
    f=ImageFont.truetype(fontpath(name),px)
    ImageDraw.Draw(im).text((50,128),text,anchor='ls',font=f,fill='#223c39')
    src=root/'短标题.png'
    im.filter(ImageFilter.GaussianBlur(blur)).save(src)
    with pdf.open(stream=load(src),filetype='pdf') as doc:
        page=doc[0];z=im.width/page.rect.width
        box=pdf.Rect(48,128-px,52+f.getlength(text),128+px*.26)*(1/z)
        row=Block(box,text,px/z,'微软雅黑',kind='ocr',baseline=px/z,score=.99)
        s=scan_match._sample(page,row)
        print(name,text,px,s and s.family,s and s.native)
        assert s and s.family==name,(name,text,s and s.choices[:3])
        return s


def exercise(root):
    library.load(root)
    names=list(library.entries)
    assert len(names)==8 and not library.warnings,names
    before=set(FONTS)
    portable(root,names)
    with pdf.open() as doc:
        page=doc.new_page()
        assert len({local_alias(page,list(FONTS).index(n)) for n in names})==len(names)
    for name in names:
        face=library.entries[name]
        assert face.builtin and 'SIL OPEN FONT LICENSE' in face.license.read_text(encoding='utf-8-sig')
        assert library.import_files([face.path])==([],1,[])
        try:library.remove(name)
        except ValueError:pass
        else:raise AssertionError('built-in was removable')
        assert face.path.exists()
        assert guess_font(dict(font='ABCDEF+'+face.path.stem,text='山水',flags=0))==name
        heading(root,name,'山川大地明月清光',46,0)
    # Off-centre ink on a handwritten line used to bias the grid one pixel left.
    sample=heading(root,'霞鹜文楷','山川大地明月清光',42,0)
    assert sample.native and round(sample.grid[0]*sample.z)==50 and sample.sigma<.3
    for name in ('思源黑体','思源宋体','思源黑体 粗体','思源宋体 粗体','霞鹜文楷'):
        assert heading(root,name,'春风十里',18,.75).native
        assert heading(root,name,'明月',30,.35).native
    host=QWidget();host.active=None
    d=FontDialog(host)
    assert d.list.count()==len(names) and not d.removeBtn.isEnabled()
    added,_,_=library.import_files([fontpath('Arial')])
    d.refresh(added[0])
    assert d.name()==added[0] and d.removeBtn.isEnabled()
    library.unload();library.load(root)
    assert set(FONTS)==before|set(added)
    library.remove(added[0])
    assert set(FONTS)==before


if __name__=='__main__':
    app=QApplication.instance() or QApplication([])
    with TemporaryDirectory(dir='tmp') as td:
        try:exercise(Path(td).resolve())
        finally:library.unload()
    print('v38 OK')
