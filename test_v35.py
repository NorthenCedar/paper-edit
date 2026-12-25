"""Hold back a second line as a reference for unseen low-resolution glyphs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image,ImageFont,ImageDraw,ImageFilter
from engine import FONTS,fontpath,load,render,pdf,recognize,Block
from scan_match import Collection
from test_v25 import sharpness
import numpy as np

LINE='晚风吹过河岸，树叶轻轻摇动。'
MORE='清晨我们沿着小路散步。'
CASES=[('宋体',16,.52),('仿宋',19,.65),('华文行楷',24,.6),('隶书',22,.55),('幼圆',18,.6),
       ('微软雅黑 粗体',17,.78),('方正舒体',26,.7),('华文新魏',24,.5),('华文隶书',22,.6),('华文琥珀',24,.5)]
def specimen(folder,face,px,blur,factor=1):
    path=folder/(face+'.jpg')
    im=Image.new('RGB',(624*factor,320*factor),'#f6f3e9')
    f=ImageFont.truetype(fontpath(face),px*factor)
    d=ImageDraw.Draw(im)
    for y,line in [(80,LINE),(224,MORE)]:
        d.text((40*factor,y*factor),line,anchor='ls',font=f,fill='#34434d')
    if factor>1:im=im.resize((624,320),Image.Resampling.LANCZOS)
    im.filter(ImageFilter.GaussianBlur(blur)).save(path,quality=63)
    return path

def compare(src,face,px,ocr=True):
    with pdf.open(stream=load(src),filetype='pdf') as doc:
        page=doc[0];z=624/page.rect.width
        if ocr:
            area=pdf.Rect(22/z,38/z,470/z,101/z)
            lines=recognize(*render(page,2.2,area),area,True)
            if not lines:return print(face,'no OCR')
            row=max(lines,key=lambda l:len(l.text))
            assert row.text==LINE,(face,row.text)
        else:
            row=Block(pdf.Rect(38/z,(80-px)/z,(40+len(LINE)*px)/z,(80+px*.3)/z),LINE,px/z,'微软雅黑',kind='ocr',baseline=px/z,score=.99)
        model=Collection()
        result=model.fit(page,row)
        b=(result.region_lines or (result,))[0]
        s=model.primary
        print(face,px,row.family,'->',b.family, end=' ')
        if not s or not model.draw(page,b,MORE,40/z,(row.box.y0+row.baseline)+64/z,b.size,{}):
            print('unmatched');return
        a=render(page,z)[0]
        old,new=[a[y-px-4:y+px//2,37:43+len(MORE)*px] for y in (224,144)]
        edge=sharpness(new)[0]/sharpness(old)[0]
        ink=(242.67-new.mean())/(242.67-old.mean())
        mae=np.abs(old.astype(float)-new).mean()
        print('native',s.native and s.native[0],round(s.weight,2),round(s.sigma,2),'metrics',round(edge,3),round(ink,3),round(mae,1))
        return b.family,edge,ink,mae

if __name__=='__main__':
    with TemporaryDirectory(dir='tmp') as td:
        for face,px,blur in CASES:
            if face not in FONTS:continue
            src=specimen(Path(td),face,px,blur)
            result=compare(src,face,px)
            assert result and result[0]==face,(face,result)
            _,edge,ink,mae=result
            assert .92<edge<1.08 and .92<ink<1.08 and mae<9,(face,result)
        src=specimen(Path(td),'宋体',16,.52,2)
        family,edge,ink,mae=compare(src,'宋体',16,False)
        assert family=='宋体' and .9<edge<1.1 and .9<ink<1.1 and mae<10
    print('v35 OK')
