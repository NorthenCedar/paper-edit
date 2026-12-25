"""Exercise native-size export, independently of the zoomed editor preview."""
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
from PIL import Image
from engine import pdf,load,export,export_image


def pixels(path):
    with Image.open(path) as im:
        im.load()
        return np.asarray(im.convert('RGB'))


def check(folder,w,h):
    src=folder/'测试原图.png'
    # Include both sharp edges and smooth colour gradients so that a shift
    # by even one source pixel is detected on either axis.
    y,x=np.ogrid[:h,:w]
    a=np.empty((h,w,3),np.uint8)
    a[:,:,0]=x%256
    a[:,:,1]=y%256
    a[:,:,2]=np.where((x%31<2)|(y%37<2),10,250)
    Image.fromarray(a).save(src)
    original=src.read_bytes()
    raw=load(src)
    png=folder/'无改动.png'
    export_image(raw,src,png)
    assert np.array_equal(pixels(png),a),(w,h,'untouched image resampled')
    with pdf.open(stream=raw,filetype='pdf') as d:
        p=d[0]
        p.draw_rect(pdf.Rect(30,30,60,60),fill=(0,0,0),color=None)
        edited=d.tobytes()
        outside=np.ones((h,w),bool)
        scale=max(w,h)/842
        outside[int(30*scale)-1:int(60*scale)+2,int(30*scale)-1:int(60*scale)+2]=False
    for ext in ('png','webp','jpg','jpeg'):
        dest=folder/('导出副本.'+ext)
        export_image(edited,src,dest)
        b=pixels(dest)
        assert b.shape==a.shape
        assert np.abs(b.astype(int)-a)[~outside].mean()>20
        if ext in ('png','webp'):
            assert np.array_equal(a[outside],b[outside]),(w,h,ext)
    dest=folder/'导出副本.pdf'
    export(edited,src,dest)
    with pdf.open(dest) as d:
        p=d[0]
        pix=p.get_pixmap(matrix=pdf.Matrix(w/p.rect.width,h/p.rect.height))
        b=np.frombuffer(pix.samples,np.uint8).reshape(h,w,3)
        assert np.array_equal(a[outside],b[outside])
    assert np.array_equal(pixels(folder/'导出副本.png'),b)
    try:export_image(edited,src,src)
    except ValueError:pass
    else:raise AssertionError('source overwrite allowed')
    assert src.read_bytes()==original


def transparent(folder):
    src=folder/'透明.png'
    a=np.empty((151,352,4),dtype=np.uint8)
    a[:,:,:3]=[34,51,121]
    a[:,:,3]=np.arange(352)%256
    Image.fromarray(a).save(src)
    raw=load(src)
    with pdf.open(stream=raw,filetype='pdf') as d:
        d[0].draw_rect(pdf.Rect(710,80,780,210),color=None,fill=(1,0,0))
        raw=d.tobytes()
    for ext in ('png','webp','jpg'):
        dest=folder/('透明副本.'+ext)
        export_image(raw,src,dest)
        with Image.open(dest) as im:
            assert im.size==(352,151)
            assert im.getpixel((310,65))[0]>245
            if ext=='jpg':
                assert min(im.getpixel((0,0)))>235
            else:
                assert im.mode=='RGBA'
                assert np.array_equal(np.asarray(im)[:,1:256],a[:,1:256])
                assert im.getpixel((0,0))[3]==0


if __name__=='__main__':
    with TemporaryDirectory(dir='tmp') as td:
        for size in [(1320,928),(600,780),(1281,921),(842,842)]:
            check(Path(td),*size)
        transparent(Path(td))
    print('v33 OK')
