"""Editable first-run practice pages, generated entirely locally."""
from engine import *
from PIL import ImageDraw, ImageFont
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

def outlines(p,x,y,text,size):
    tt=TTFont(fontpath('黑体'))
    cmap=tt.getBestCmap()
    scale=size/tt['head'].unitsPerEm
    glyphs=tt.getGlyphSet()
    class Pen(BasePen):
        def xy(self,v): return (x+v[0]*scale,y-v[1]*scale)
        def _moveTo(self,v): self.pt=self.start=self.xy(v)
        def _lineTo(self,v): self.pt=shape.draw_line(self.pt,self.xy(v))
        def _curveToOne(self,u,v,w):
            self.pt=shape.draw_bezier(self.pt,self.xy(u),self.xy(v),self.xy(w))
        def _closePath(self): self._lineToPoint()
        def _lineToPoint(self):
            if self.pt!=self.start: shape.draw_line(self.pt,self.start)
    for ch in text:
        shape=p.new_shape()
        glyphs[cmap[ord(ch)]].draw(Pen(glyphs))
        shape.finish(color=None,fill=rgb(0x164e4b),even_odd=True)
        shape.commit()
        x+=size
    tt.close()

def landscape():
    im=Image.new('RGB',(1500,510))
    paint=ImageDraw.Draw(im)
    for i in range(510):
        t=min(1,i/350)
        paint.line((0,i,1500,i),fill=(int(197+57*t),int(224+12*t),int(221-18*t)))
    paint.ellipse((1040,66,1190,216),fill='#ec885b')
    for j,(color,base) in enumerate([('#96bdb2',260),('#639997',312),('#306f70',371)]):
        pts=[(i,base+35*math.sin(i*.007+j*1.4)+14*math.cos(i*.015+j)+8*math.sin(i*.023+j*4)-max(0,i-1200)*.35) for i in range(0,1501,5)]
        paint.polygon(pts+[(1500,510),(0,510)],fill=color)
    paint.rectangle((0,376,1500,510),fill='#498582')
    for i in range(14):
        x=1110+math.sin(i*24)*24
        paint.line((x-i*6,390+i*8,x+i*6,390+i*8),fill='#f8c694',width=3)
    paint.text((80,66),'湖畔漫步',font=ImageFont.truetype(fontpath('微软雅黑 粗体'),84),fill='#133f41')
    buf=io.BytesIO(); im.save(buf,format='PNG'); return buf.getvalue()

def demo():
    d=pdf.open(); p=d.new_page(width=600,height=780)
    def line(x,y,t,s=13,c=0x263948,b=False):
        p.insert_text((x,y),t,fontsize=s,fontname='inkb' if b else 'inkr',
                      fontfile=fontpath('微软雅黑 粗体' if b else '微软雅黑'),color=rgb(c))
    line(50,51,'纸上练习册     /     01',11,0x246f64,True)
    line(439,51,'单击下方标题试试',12,0x526570)
    p.draw_line((50,65),(550,65),color=rgb(0xbacdc9))
    line(48,119,'周末去看一场日落',32,0x163437,True)
    line(50,154,'周六  16:30     ·     南岸公园东门集合     ·     全程约 3 公里',13,0x485c65)
    p.insert_image(pdf.Rect(50,182,550,352),stream=landscape())
    line(50,376,'试一试     点图中的「湖畔漫步」改字，或切换到「换图」替换整幅插图。',11,0x4a656b)
    line(50,426,'沿湖散步',18,0x164e4b,True)
    line(50,457,'从东门出发，沿着水边的木栈道一直往西走。穿过芦苇荡后，在白色的',14)
    line(50,481,'小桥旁停一停。日落时，湖面会慢慢从浅金色变成橘红色。',14)
    p.draw_line((50,514),(550,514),color=rgb(0xbacdc9))
    outlines(p,50,560,'出行清单',23)
    line(50,592,'带上饮用水、薄外套和相机。遇雨改期。',14)
    line(50,626,'上面的「出行清单」是矢量轮廓。用「框选改字」圈住这四个字即可编辑。',11,0x4a656b)
    p.draw_rect((50,670,550,730),color=None,fill=rgb(0xedf5f3))
    line(68,696,'想试试整页扫描件？请翻到第 2 页。',13,0x164e4b,True)
    line(68,716,'所有修改都留在本地。按 Ctrl + S 另存一份 PDF。',11,0x40635f)
    pic=Image.new('RGB',(1200,1560),'#fcfaf4')
    pen=ImageDraw.Draw(pic)
    for y,t,s in [(105,'纸上练习册    /    02',26),(217,'一封来自湖边的信',60),
                  (360,'这是一张模拟扫描件。点击任意一行文字，',36),
                  (427,'或按上方的「识别本页」，即可开始编辑。',36),
                  (565,'亲爱的朋友：',34),(650,'傍晚，风吹过水面，岸边的柳树轻轻摇晃。',34),
                  (720,'我们在木桥上站了很久，等到第一颗星星亮起。',34),
                  (860,'下次一起去吧！',34)]:
        pen.text((100,y),t,fill='#2b4347',font=ImageFont.truetype(fontpath('宋体'),s))
    buf=io.BytesIO(); pic.save(buf,format='JPEG',quality=90)
    p=d.new_page(width=600,height=780);p.insert_image(p.rect,stream=buf.getvalue())
    d.subset_fonts()
    return d.tobytes(garbage=3,deflate=True)

if __name__=='__main__':
    Path('练习册.pdf').write_bytes(demo())
