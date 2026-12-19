"""Synthetic striped paper with text, including a clean reference for scoring."""
from engine import *
from PIL import ImageDraw,ImageFont
import restore
def exercise():
    x,y=np.meshgrid(np.arange(900),np.arange(450))
    base=178+14*np.sin(y/6+x/95)+14*np.cos((x+3*y)/70)
    clean=np.stack([base*.92,base*1.11,base*1.04],axis=2).astype(np.uint8)
    bg=Image.fromarray(clean)
    draw=ImageDraw.Draw(bg)
    draw.text((232,166),'周末去看日落',fill='#183731',font=ImageFont.truetype(fontpath('微软雅黑 粗体'),65))
    stream=io.BytesIO();bg.save(stream,format='PNG')
    d=pdf.open();p=d.new_page(width=900,height=450)
    p.insert_image(p.rect,stream=stream.getvalue())
    b=Block(pdf.Rect(225,167,634,254),'周末去看日落',65,'微软雅黑 粗体',0x183731,'ocr')
    report={}
    edit(d,0,b,'',b.family,65,b.color,'智能排版','智能修复',report=report)
    print(report)
    assert report['repair']=='LaMa 局部修复'
    recovered=render(p,1)[0]
    for im in [np.array(bg),recovered]:
        print('Mean absolute RGB error',np.abs(im.astype(float)-clean)[167:254,225:634].mean())
    assert np.abs(recovered.astype(float)-clean)[167:254,225:634].mean()<10
    assert np.array_equal(recovered[:160],clean[:160])
    im=Image.fromarray(np.concatenate([i[124:298,145:714] for i in (np.array(bg),recovered,clean)]))
    im.save('tmp/texture.png')
if __name__=='__main__':exercise()
