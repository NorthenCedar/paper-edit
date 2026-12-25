"""Explicit local check for the packaged runtime and bundled OCR data."""
def check():
    import traceback
    from pathlib import Path
    target=Path('tmp/selftest.txt')
    try:
        from app import Editor, QApplication, STYLE, ROOT, Qt
        from engine import pdf,load,render,recognize,native,edit,export
        app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
        w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
        import local_fonts
        bundled=[f for f in local_fonts.entries.values() if f.builtin]
        assert len(bundled)==8,local_fonts.warnings
        assert all('SIL OPEN FONT LICENSE' in f.license.read_text(encoding='utf-8-sig') for f in bundled)
        from engine import Block
        specimen=ROOT/'tmp/check-bundled.pdf'
        with pdf.open() as sample:
            sample.new_page(width=320,height=140)
            for i,family in enumerate(('思源黑体','思源宋体 粗体')):
                line=Block(pdf.Rect(25,20+55*i,295,75+55*i),'',26,family,kind='add')
                edit(sample,0,line,'山川大地明月清光',family,26,0x223c39)
            expected=sample[0].get_pixmap().samples
            export(sample.tobytes(),None,specimen)
        with pdf.open(specimen) as saved:
            assert saved[0].get_text().count('山川大地明月清光')==2
            assert saved[0].get_pixmap().samples==expected and specimen.stat().st_size<1000000
        w.dataDir=lambda:ROOT/'tmp'
        def fail(msg):raise ValueError(msg)
        w.warn=fail
        w.start(ROOT/'练习册.pdf')
        app.processEvents()
        w.grab().save('tmp/window.png')
        w.begin(native(w.doc[0])[2])
        w.nextPage.click()
        assert w.pageNo.value()==2 and w.pages.currentRow()==1 and not w.active
        w.prevPage.click()
        w.modes[5].click()
        assert w.mode==5 and w.cellRects==[]
        w.modes[0].click()
        w.select(78,477)
        assert w.active.members and w.inline.textCursor().position()==33
        w.cancel()
        assert w.dragText((442,452),(78,477))
        w.applyStyle('bold');w.applyStyle('color',0xc23a23)
        assert w.apply() and any(t.styles for t in w.lines)
        w.modes[6].click()
        w.gesture.press(200,220);w.gesture.release(200,220)
        w.gesture.press(550,352);w.gesture.release(450,318)
        assert abs(w.images[0].box.width-400)<1
        w.modes[0].click()
        b=native(w.doc[0])[2]
        w.begin(b,(113,108))
        assert w.inline.textCursor().position()==2
        w.inline.selectAll()
        w.inline.insertPlainText('今天去看一场晚霞')
        assert w.box.toPlainText()=='今天去看一场晚霞'
        w.proofreading()
        assert w.apply()
        assert '今天去看一场晚霞' in w.page.get_text(sort=True)
        d=pdf.open(stream=w.raw,filetype='pdf')
        assert b.family=='微软雅黑 粗体'
        blocks=recognize(*render(d[1],2),d[1].rect)
        line=next(x for x in blocks if '木桥' in x.text)
        assert line.text.endswith('起。')
        w.go(1);w.begin(line)
        before=render(w.page,2)[0]
        new=line.text[:-1]+'，'
        w.inline.setPlainText(new)
        if not w.apply():
            assert w.pending=='apply'
            w.job.wait();app.processEvents()
        assert not w.active and w.page.get_text().strip()==new
        assert (before[:,:780]==render(w.page,2)[0][:,:780]).all()
        before=render(w.page,2)[0]
        w.select(106,370)
        assert w.active and w.active.source.startswith('PaperScan:')
        new=new.replace('木桥','石桥').replace('久，','久；')
        w.inline.setPlainText(new)
        assert w.apply() and w.page.get_text().strip()==new
        changed=(before!=render(w.page,2)[0]).any(axis=2)
        assert changed[:,202:236].any() and changed[:,440:474].any()
        changed[716:760,202:236]=False
        changed[716:760,440:474]=False
        assert not changed.any()
        from PySide6.QtGui import QTextCursor
        w.select(106,370)
        w.inline.moveCursor(QTextCursor.End)
        bottom=w.liveFrame.y1
        w.inline.insertPlainText('\n')
        assert len(w.inline.rows)==2 and w.liveFrame.y1>bottom
        w.timer.stop();w.preview()
        assert w.inline.rows[-1].stops[-1][0]==w.inline.textCursor().position()
        assert w.inline.viewport().rect().contains(w.inline.cursorRect())
        w.cancel()
        b=next(x for x in blocks if '来自湖边' in x.text)
        edit(d,1,b,'一封家书',b.family,b.size,b.color,background='AI 精细')
        export(d.tobytes(),w.src,'tmp/check.pdf')
        with pdf.open('tmp/check.pdf') as check:
            assert '一封家书' in check[1].get_text(sort=True) and '今天去看一场晚霞' in check[0].get_text(sort=True)
        w.saved=w.raw
        w.start(ROOT/'表格练习.pdf')
        w.modes[5].click()
        w.gesture.press(195,185);w.gesture.release(216,185)
        assert abs(w.cellRects[0].x1-215)<2
        w.select(256,186)
        w.tableButtons['下插行'].click()
        assert len(w.cellRects)==18 and w.active.kind=='add'
        w.inline.insertPlainText('临时讨论')
        w.tableButtons['右插列'].click()
        assert len(w.cellRects)==24 and '临时讨论' in w.page.get_text()
        export(w.raw,w.src,'tmp/check-grid.pdf')
        w.modes[0].click()
        w.visualOn.setChecked(False);w.findOpen(True);w.needle.setText('自由阅读');w.runSearch()
        assert len(w.searchItems)==1
        w.repl.setText('个人阅读');w.replaceFound(False);w.closeFind()
        assert '个人阅读' in w.page.get_text()
        w.pageAction('after',0);assert len(w.doc)==3
        w.armPicture(ROOT/'paper.png');w.placePicture(120,120)
        assert len(w.images)==1
        w.pageAction('move',1,2);assert w.index==2 and len(w.images)==1
        w.modes[0].click();w.select(300,310)
        w.inline.insertPlainText('页面测试');w.alignment.setCurrentIndex(2);assert w.apply()
        export(w.raw,w.src,'tmp/check-tools.pdf')
        import time
        from document_ops import replace_hits
        w.saved=w.raw;w.start(ROOT/'练习册.pdf')
        w.visualOn.setChecked(True);w.findOpen(True);w.needle.setText('湖畔漫步');w.runSearch()
        while w.searching or w.visualJob:
            app.processEvents();time.sleep(.01)
        assert len(w.searchItems)==2 and not w.failedPages
        assert len(w.visualCache)==2
        import document_ops as ops
        visual=[m for m in w.searchItems if m.block.kind=='ocr']
        visual+=ops.locate(w.doc[0],'出行清单',False,w.visualCache[0])
        visual+=ops.locate(w.doc[1],'湖边',False,w.visualCache[1])
        assert len(visual)==3
        raw=replace_hits(w.raw,visual,'远方',w.visualCache)
        export(raw,w.src,'tmp/check-visual.pdf')
        with pdf.open('tmp/check-visual.pdf') as out:
            assert out[0].get_text().count('远方')==2 and out[1].get_text().count('远方')==1
        from engine import export_image
        from PIL import Image
        image=Path('tmp/check-image.png')
        with pdf.open(ROOT/'练习册.pdf') as doc:
            doc[1].get_pixmap().save(str(image))
        w.saved=w.raw
        w.start(image)
        assert w.imageSize==(600,780) and '图片' in w.save.text()
        copy=image.with_suffix('.roundtrip.png')
        export_image(w.raw,w.src,copy)
        with Image.open(image) as src,Image.open(copy) as out:
            assert src.convert('RGB').tobytes()==out.convert('RGB').tobytes()
        area=pdf.Rect(40,268,458,401)*(842/780)
        rows=recognize(*render(w.page,2.2,area),area,True)
        assert rows and '木桥' in rows[-1].text
        w.begin(rows[-1])
        w.inline.insertPlainText('新字')
        assert w.apply() and '新字' in w.page.get_text()
        for ext in ('png','webp','jpg'):
            out=image.with_suffix('.out.'+ext)
            export_image(w.raw,w.src,out)
            with Image.open(out) as im:assert im.size==(600,780)
        target.write_text('OK',encoding='utf8')
        return 0
    except Exception:
        target.write_text(traceback.format_exc(),encoding='utf8')
        return 1
