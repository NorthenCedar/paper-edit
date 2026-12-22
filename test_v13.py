"""Regression suite for local punctuation deletion and editable inline symbol runs."""
from engine import *
def stripe(p,x,y,g='bars',unicode=0xfffd):
    d=p.parent
    def obj(data,stream=None):
        ref=d.get_new_xref();d.update_object(ref,data)
        if stream:d.update_stream(ref,stream)
        return ref
    ink='800 0 d0 '+(' '.join(f'40 {i*200-110} 720 140 re f' for i in range(5)) if g=='bars' else '300 0 140 140 re f')
    proc=obj('<<>>',ink.encode())
    cmap=obj('<<>>',f"""begincmap
/CMapType 2 def
1 begincodespacerange
<00> <ff>
endcodespacerange
1 beginbfchar
<41> <{unicode:04X}>
endbfchar
endcmap""".encode())
    f=obj(f"""<</Type/Font/Subtype/Type3/Name/Fm/FontBBox[0 -200 800 850]/FontMatrix[.001 0 0 .001 0 0]
/CharProcs<</{g} {proc} 0 R>>/Encoding<</Type/Encoding/Differences[65 /{g}]>>/FirstChar 65/LastChar 65
/Widths[800]/Resources<<>>/ToUnicode {cmap} 0 R>>""")
    alias=f'Fs{f}'
    assert faces._ensure_page_font(p,alias,f)
    assert faces.draw_exact(p,(alias,{'x':('41',.8)}),'x',x,y,15,0x444444)
    return x+12

def fixture():
    d=pdf.open()
    p=d.new_page(width=510,height=280)
    x=35
    for t in ['Event 10','3','17']:
        p.insert_text((x,100),t,fontsize=15,fontname='helv',color=rgb(0x444444))
        x+=pdf.get_text_length(t,fontname='helv',fontsize=15)
        x=stripe(p,x,100)
    p.insert_text((35,175),'Notes',fontsize=17,fontname='hebo')
    p.insert_text((50,200),'Bullet text.',fontsize=15)
    t='Another sample'
    p.insert_text((50,225),t,fontsize=15)
    stripe(p,50+pdf.get_text_length(t,fontsize=15),225,g='dotshape')
    return d

def legacy_check():
    # Reproduce the old stream layout using only a synthetic symbol and local fonts.
    with fixture() as d:
        line=native(d[0])[0]
        faces.GLYPH_IMAGES['\ufffd']=faces.glyph_image(line.text[-1])
        with pdf.open() as doc:
            p=doc.new_page(width=400,height=200)
            edit(doc,0,Block(pdf.Rect(30,30,380,65),kind='add'),
                 'Ref 18\ufffd2\ufffd7\ufffd','Arial',15,0x444444,'智能排版')
            assert len(p.get_image_info())==3
            export(doc.tobytes(),None,'tmp/old-symbols13.pdf')
    faces.GLYPH_IMAGES.clear()
    path=Path('tmp/old-symbols13.pdf')
    before=path.read_bytes()
    with pdf.open(stream=load(path),filetype='pdf') as doc:
        lines=native(doc[0])
        assert len(lines)==1 and lines[0].text.startswith('Ref 18')
        assert sum(bool(faces.glyph_image(c)) for c in lines[0].text)==3
        assert before==path.read_bytes()
        print('Legacy inline image recovery and original file verification OK.')



def run():
    legacy_check()
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QTextCursor
    from app import Editor, QApplication, Qt, STYLE
    app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
    w.dataDir=lambda: Path('tmp').resolve()
    errors=[];w.warn=lambda e:errors.append(str(e))
    with fixture() as d:
        d.save('tmp/start13.pdf')
    w.start('tmp/start13.pdf');app.processEvents()
    assert w.doc,errors
    w.setMode(1);w.select(40,165,pdf.Rect(28,145,330,250))
    assert len(w.active.members)==3 and w.active.text.endswith('sample.'),ascii(w.active.text)
    before=render(w.page,3)[0]
    QTest.keyClick(w.inline,Qt.Key_Backspace)
    w.preview();app.processEvents()
    assert w.report.get('reason')=='仅删除所选字符', (w.report,w.info.text())
    assert w.inline.mapped() and len(w.inline.rows)==3
    assert w.apply(),errors
    after=render(w.page,3)[0]
    diff=(after!=before).any(axis=-1)
    assert diff.sum()>0
    diff[210*3:235*3,155*3:168*3]=False
    assert not diff.any(),diff.sum()
    print('Only final punctuation changed. Other pixels identical.')
    w.setMode(0)
    line=w.lines[0]
    assert len([c for c in line.text if faces.glyph_image(c)])==3
    w.begin(line)
    w.inline.moveCursor(QTextCursor.End)
    # Use Qt's own selection MIME payload without altering the system clipboard.
    c=w.inline.textCursor();c.movePosition(QTextCursor.PreviousCharacter,QTextCursor.KeepAnchor)
    w.inline.setTextCursor(c)
    mime=w.inline.createMimeDataFromSelection()
    w.inline.moveCursor(QTextCursor.End)
    w.inline.insertFromMimeData(mime)
    w.preview();app.processEvents()
    assert w.report.get('reason')=='原位追加符号', (w.report,w.info.text(),errors)
    assert w.inline.mapped() and w.inline.rows[0].stops[-1][0]==len(line.text)+1
    assert w.apply(),errors
    assert (after[:120*3,:155*3]==render(w.page,3)[0][:120*3,:155*3]).all()
    for x in [45,100,109,122,138,149,162]:
        hit=w.hit(x,97)
        assert hit and hit.text==line.text+line.text[-1],(x,ascii(hit))
    export(w.raw,None,'tmp/edited13.pdf')
    w.saved=w.raw
    w.start('tmp/edited13.pdf')
    assert not errors,errors
    w.select(163,98)
    assert w.active and w.active.text.startswith('Event 10') and len(w.active.text)==15
    assert all(faces.glyph_image(w.active.text[i]) for i in (8,10,13,14))
    cur=w.inline.textCursor();cur.setPosition(9);cur.setPosition(10,QTextCursor.KeepAnchor);w.inline.setTextCursor(cur)
    w.inline.insertPlainText('5');w.preview()
    assert w.apply(),errors
    print([(ascii(t.text),t.size) for t in w.lines])
    assert w.hit(109,97).text.startswith('Event 10') and w.hit(109,97).text[9]=='5'
    assert len(w.hit(109,97).text)==15
    assert w.hit(161,97) and w.hit(161,97).text.startswith('Event 10')
    w.select(162,98)
    w.inline.moveCursor(QTextCursor.End);QTest.keyClick(w.inline,Qt.Key_Backspace)
    assert w.apply(),errors
    assert len(w.hit(109,97).text)==14
    w.saved=w.raw;w.close()
    assert not errors,errors
    print('Symbol append, save, reopen, whole-line hit test and second edit OK.')

if __name__=='__main__':run()
