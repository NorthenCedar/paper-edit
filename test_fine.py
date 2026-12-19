from engine import *
from PIL import ImageDraw, ImageFont
import restore, time
x,y=np.meshgrid(np.arange(1400),np.arange(360))
base=78+20*np.sin(y/4+x/44)+13*np.cos((x+2*y)/28)
clean=np.stack([base*.7,base*1.18,base],axis=2).astype(np.uint8)
bg=Image.fromarray(clean)
draw=ImageDraw.Draw(bg)
draw.text((108,146),'晚风吹过水面，岸边的柳树轻轻摇晃。',fill='#fffbea',font=ImageFont.truetype(fontpath('宋体'),65))
stream=io.BytesIO();bg.save(stream,format='PNG')
d=pdf.open();p=d.new_page(width=1400,height=360)
p.insert_image(p.rect,stream=stream.getvalue())
b=Block(pdf.Rect(100,135,1236,227),'晚风吹过水面，岸边的柳树轻轻摇晃。',65,'宋体',0xfffbea,'ocr')
start=time.perf_counter()
report={}
edit(d,0,b,'',b.family,65,b.color,'智能排版','AI 精细',report=report)
print(report,time.perf_counter()-start)
assert report['repair']=='LaMa 精细修复'
recovered=render(p,1)[0]
for im in [np.array(bg),recovered]:
    err=np.abs(im.astype(float)-clean)[135:227,100:1236].mean(axis=2)
    print('Mean error, worst column',err.mean(),err.mean(axis=0).max())
Image.fromarray(np.concatenate([i[110:255,78:1256] for i in (np.array(bg),recovered,clean)])).save('tmp/fine.png')
assert err.mean()<8 and err.mean(axis=0).max()<24
assert np.array_equal(recovered[:133],clean[:133])
