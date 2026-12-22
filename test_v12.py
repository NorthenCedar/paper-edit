"""Synthetic mixed fonts, glyph geometry and on-page text editing regression."""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtGui import QTextCursor
from app import QApplication, Editor, Qt, STYLE
from engine import pdf, fontpath, font, rgb, native, edit, faces, rich
import text_format

def test_marks():
    d=pdf.open()
    p=d.new_page()
    for y,shape in [(50,'dot'),(100,'bullet'),(150,'bars'),(200,'ring')]:
        if shape=='bars':
            for dy in [-8,-5,-2]:
                p.draw_line((45,y+dy),(53,y+dy),width=1)
        elif shape=='ring':
            p.draw_circle((49,y-4),3,width=.6)
        else:
            p.draw_circle((49,y-(1 if shape=='dot' else 4)),1,fill=(0,0,0),width=.1)
    def ink(y):
        return faces._dot_ink(p,pdf.Rect(44,y-12,54,y+2),14)
    assert ink(50) and ink(100) and not ink(150) and not ink(200)
    stamps=[faces.capture_glyph_image(p,pdf.Rect(44,y-12,54,y+2),14,y) for y in (150,200)]
    keys=[faces._stamp_key(s,set()) for s in stamps]
    assert keys[0]!=keys[1] and all(faces.glyph_image(k)==s for k,s in zip(keys,stamps))
    d.close()

def fixture():
    d=pdf.open()
    p=d.new_page(width=580,height=350)
    def put(x,y,t,f='Arial',col=0x333333):
        p.insert_text((x,y),t,fontfile=fontpath(f),fontname=f.replace(' ',''),fontsize=15,color=rgb(col))
        return x+font(f).text_length(t,fontsize=15)
    x=put(35,100,'Test title?','Arial Bold')
    x=put(x,100,' See the resource at ')
    end=put(x,100,'example.org/info','Arial',0x9966CC)
    p.insert_link({'kind':pdf.LINK_URI,'from':pdf.Rect(x,85,end,103),'uri':'https://example.org/info'})
    put(end,100,'.')
    put(35,160,'• List item one.')
    put(35,220,'Date ≡ 4 ≡ 5 ≡','微软雅黑')
    return d

def spans(p):
    return [s for b in p.get_text('dict',flags=0)['blocks'] for l in b.get('lines',()) for s in l['spans']]

def exercise():
    test_marks()
    # Simulate a PDF whose period is falsely mapped to U+2022.
    with fixture() as broken:
        for ref,*_ in broken[0].get_fonts():
            n=int(broken.xref_get_key(ref,'ToUnicode')[1].split()[0])
            stream=broken.xref_stream(n)
            if b'<0011> <001d> <002e>' in stream:
                broken.update_stream(n,stream.replace(b'<0011> <001d> <002e>',
                    b'<0011> <0011> <2022>\n<0012> <001d> <002f>').replace(
                    b'100 beginbfrange',b'101 beginbfrange',1))
        with pdf.open(stream=broken.tobytes(),filetype='pdf') as mapped:
            assert 'one•' in mapped[0].get_text()
            assert native(mapped[0])[1].text=='• List item one.'
    d=fixture()
    with TemporaryDirectory() as folder:
        path=Path(folder)/'mixed.pdf'
        d.save(path)
        d.close()
        app=QApplication.instance() or QApplication([])
        app.setStyle('Fusion');app.setStyleSheet(STYLE)
        w=Editor()
        w.dataDir=lambda:Path(folder)
        w.setAttribute(Qt.WA_DontShowOnScreen);w.resize(1250,850);w.show()
        w.start(str(path));app.processEvents()
        block,item,date=native(w.page)
        assert item.text=='• List item one.' and date.text.count('≡')==3
        w.begin(date);app.processEvents()
        assert w.inline.mapped() and w.liveFrame==date.box and w.unchanged()
        assert w.pic.cacheKey()==w.base.cacheKey()
        w.cancel()
        link=next(s for s in spans(w.page) if s['color']==0x9966cc)
        w.begin(block);app.processEvents()
        assert w.inline.mapped() and w.inline.width()<=block.box.width*w.z+6
        cur=w.inline.textCursor()
        cur.setPosition(10);cur.deletePreviousChar();w.inline.setTextCursor(cur)
        w.preview();app.processEvents()
        assert w.report.get('reason')=='保留相邻原文', (w.report,w.info.text(),text_format.styles(w.box))
        assert w.inline.mapped()
        with pdf.open(path) as out:
            edit(out,0,*w.args(),styles=text_format.styles(w.box))
            out.save('tmp/mixed12.pdf')
        with pdf.open('tmp/mixed12.pdf') as check:
            changed=spans(check[0])
            assert any(rich.weight(s) and 'Test titl?' in s['text'] for s in changed),changed
            after=next(s for s in changed if s['color']==0x9966cc)
            assert after['origin']==link['origin'] and after['text']==link['text']
            assert check[0].get_links()[0]['uri']=='https://example.org/info'
        w.cancel()
        w.begin(item)
        cur=w.inline.textCursor()
        cur.setPosition(2);cur.setPosition(6,QTextCursor.KeepAnchor)
        w.inline.setTextCursor(cur)
        for name in ('bold','italic','underline','strike'):
            w.styleButtons[name].click()
        w.preview();app.processEvents()
        assert text_format.styles(w.box)==((2,6,15,None),),text_format.styles(w.box)
        assert w.applyBtn.isEnabled(),w.info.text()
        w.grab().scaledToWidth(1100).save('tmp/styles12.png')
        with pdf.open(path) as out:
            edit(out,0,*w.args(),styles=text_format.styles(w.box))
            assert len(out[0].get_drawings())==2
            out.save('tmp/styles12.pdf')
        w.cancel()
        w.begin(item)
        w.inline.moveCursor(QTextCursor.End)
        w.italicBtn.click()
        assert w.unchanged()
        w.inline.insertPlainText('X')
        assert text_format.styles(w.box)==((len(item.text),len(item.text)+1,2,None),)
        w.inline.undo()
        assert w.unchanged() and w.liveFrame==item.box
        w.cancel();w.close()
        print('v12 checks passed')

if __name__=='__main__':
    exercise()
