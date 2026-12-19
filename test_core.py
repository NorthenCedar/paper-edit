from engine import *
from PIL import ImageDraw,ImageFont
from tempfile import TemporaryDirectory
from time import perf_counter

def run():
    with TemporaryDirectory(dir='tmp') as working:
        tmp=Path(working)
        original=Path('练习册.pdf').read_bytes();raw=load('练习册.pdf')
        d=pdf.open(stream=raw,filetype='pdf')
        before=render(d[0],2)[0]
        block=native(d[0])[2]
        start=perf_counter()
        edit(d,0,block,'周末去看一场晚霞',block.family,32,block.color)
        print('native',round(perf_counter()-start,3))
        export(d.tobytes(),None,tmp/'edit.pdf')
        after=pdf.open(stream=(tmp/'edit.pdf').read_bytes(),filetype='pdf')
        page=after[0]
        assert '周末去看一场晚霞' in page.get_text()
        assert '日落' not in page.get_text().splitlines()[2]
        b=render(page,2)[0]
        # Test away from modified row
        print('unchanged region error',np.mean(np.abs(b[280:].astype(float)-before[280:])))
        assert np.mean(np.abs(b[280:].astype(float)-before[280:]))<.1
        try:export(raw,'练习册.pdf','练习册.pdf')
        except ValueError:pass
        else:raise AssertionError
        assert original==Path('练习册.pdf').read_bytes()
        im=Image.new('RGB',(900,500),'#3f7f6d')
        ImageDraw.Draw(im).text((100,200),'照片里的文字',fill='white',font=ImageFont.truetype(fontpath('微软雅黑'),72))
        im.save(tmp/'pic.jpg')
        photo=pdf.open(stream=load(tmp/'pic.jpg'),filetype='pdf')
        found=recognize(*render(photo[0],2),photo[0].rect)
        print('jpeg',found)
        assert any('照片' in b.text for b in found)
        edit(photo,0,found[0],'新的照片','微软雅黑',50,0xffffff)
        export(photo.tobytes(),None,tmp/'photo.pdf')
        assert '新的照片' in pdf.open(stream=(tmp/'photo.pdf').read_bytes(),filetype='pdf')[0].get_text()
        p=d[0]
        replace_picture(p,pdf.Rect(50,182,550,352),tmp/'pic.jpg')
        sample=render(p,1)[0]
        assert abs(int(sample[210,100,0])-63)<5
        edit(d,0,Block(pdf.Rect(30,745,480,770),kind='add'),'新建文字','宋体',12,0)
        assert '新建文字' in d[0].get_text()
        for txt in ['春天来了，花儿都开了。'*290+'终点','An example of a long English paragraph. '*210+'End.']:
            test=pdf.open();test.new_page(width=600,height=800)
            edit(test,0,Block(pdf.Rect(50,50,350,110),kind='add'),txt,'微软雅黑',16,0,'自动续页')
            actual=''.join(p.get_text() for p in test)
            assert ''.join(actual.split())==''.join(txt.split())
        print('core checks passed')
if __name__=='__main__':run()

