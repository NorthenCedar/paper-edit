"""Transient feedback while typing in a scan. Never used by apply or save."""
from contextlib import contextmanager
from PySide6.QtCore import QPointF,QRectF
from PySide6.QtGui import QColor,QImage
from engine import pdf,font,fontpath,local_alias,FONTS,cells
from paper_text import Row,qtpos


def reset(h):
    h.scanDraft=None
    h._ocrScratch=None


def _copy(h):
    d=pdf.open()
    d.insert_pdf(h.doc,from_page=h.index,to_page=h.index)
    kind,data=h.doc.xref_get_key(h.page.xref,'PaperEditScanInk')
    if kind=='string':d.xref_set_key(d[0].xref,'PaperEditScanInk',pdf.get_pdf_str(data))
    return d


@contextmanager
def sheet(h):
    """Keep the installed font and width table across previews on raster pages.
    Open a fresh document for each pass so edits and image xrefs never leak.
    """
    b=h.active
    family=h.family.currentText()
    use=(b.kind=='ocr' and not h.lines and (not h._boxResized or h.expandedScan()) and family in FONTS
         and not h.blendCheck.isChecked() and abs(h.angleSpin.value())<1.8
         and h.flow.currentText()!='自动续页')
    key=(id(h.doc),h.index,h.request,family)
    saved=getattr(h,'_ocrScratch',None)
    if saved and (not use or saved[0]!=key):
        reset(h)
        saved=None
    if not use:
        with _copy(h) as d:yield d
        return
    if not saved:
        d=_copy(h)
        try:
            p=d[0]
            ref=p.insert_font(fontname=local_alias(p,list(FONTS).index(family)),fontfile=fontpath(family))
            d.get_char_widths(ref,0x10000 if any(ord(c)>255 for c in b.text+h.box.toPlainText()) else 256)
            if len(h.originalRows)==1 and len(b.region_lines)==1:
                row=b.region_lines[0]
                if b.text==row.text and b.box==row.box:
                    d._scanStops={(tuple(row.box),row.text):h.originalRows[0]}
            # Use stable xrefs (no garbage collection) for the width table.
            # Each preview gets separate metadata and a read-only byte source.
            template=d.tobytes(garbage=0)
            h._ocrScratch=(key,template,list(d.FontInfos),getattr(d,'_scanStops',{}))
        except Exception:
            with _copy(h) as copy:yield copy
            return
        finally:
            d.close()
    _,template,fonts,stops=h._ocrScratch
    with pdf.open(stream=template,filetype="pdf") as d:
        d.FontInfos=[[ref,info.copy()] for ref,info in fonts]
        d._scanStops=stops
        yield d


def _stops(metric,size,text,pos,x):
    points=[(pos,x)]
    for ch in text:
        x+=metric.text_length('    ' if ch=='\t' else ch,fontsize=size)
        pos+=1+(ord(ch)>65535)
        points.append((pos,x))
    return points


def prepare(h):
    """Position the caret in this event, without writing a temporary PDF."""
    b=h.active
    if (b.kind!='ocr' or not h.originalRows or not h.inline.isVisible()
            or (h._boxResized and not h.expandedScan()) or abs(h.angleSpin.value())>=1.8 or h.inkPreview is not None
            or h.family.currentText()!=b.family or abs(b.size-h.fontSize.value())>.051
            or h.box.document().characterCount()>600 or h.color!=b.color):return False
    text=h.box.toPlainText()
    if text==b.text:return False
    frame=pdf.Rect(b.cell or b.box)
    draw=[]
    wipe=None
    if b.cell is not None:
        if h.editBackdrop is h.base:return False
        from flow_edit import map_rows
        try:
            block,lines,_,size,base,align,_=cells.layout_cell(b,text,b.family,b.size,h.flow.currentText())
            metric=font(b.family)
            parts=map_rows(text,lines,block.box,base,size,block.leading,align,metric)
        except (ValueError,OverflowError):return False
        rows=[]
        wipe=frame
        for start,line,r in parts:
            stops=_stops(metric,size,line,qtpos(text,start),r.x0)
            y=r.y0+base
            rows.append(Row(y-.82*size,y+.18*size,stops))
            draw.append((line,stops,y,size,b.color))
        if not rows:return False
    else:
        row=b.region_lines[-1] if b.region_lines else b
        last=h.originalRows[-1]
        if not b.text.endswith(row.text):return False
        prefix=b.text[:-len(row.text)] if row.text else ''
        if not text.startswith(prefix) or '\n' in text[len(prefix):]:return False
        tail=text[len(prefix):]
        kept=0
        for a,c in zip(row.text,tail):
            if a!=c:break
            kept+=1
        if kept>=len(last.stops):return False
        pos,x=last.stops[kept]
        if pos!=qtpos(text,len(prefix)+kept):return False
        if kept<len(row.text):
            if h.editBackdrop is h.base:return False
            wipe=pdf.Rect(x,frame.y0,frame.x1,frame.y1)
        elif not row.source.startswith('PaperScan:'):x+=row.size*.045
        stops=_stops(font(row.family),row.size,tail[kept:],pos,x)
        end=stops[-1][1]
        if end>h.page.rect.x1-2:return False
        frame.x1=max(frame.x1,end+2)
        rows=h.originalRows[:-1]+[Row(last.top,last.bottom,last.stops[:kept+1]+stops[1:])]
        y=row.box.y0+row.baseline if row.baseline else last.bottom-.08*row.size
        draw.append((tail[kept:],stops,y,row.size,row.color))
    h.liveFrame=frame
    # Cache the matched ink once per input event. Blinking the cursor
    # must not resample glyphs or encode another PNG.
    ink=[]
    source=b if b.cell is not None else row
    for line,stops,y,size,color in draw:
        data=None
        if (h.scanMatch.samples and not h.blendCheck.isChecked() and not h.alignment.currentIndex()
                and len(line)<=48 and (b.cell is not None or kept==len(row.text)
                or row.source.startswith('PaperScan:'))):
            data=h.scanMatch.raster(source,line,size)
        if data:
            png,width,height,dy,_,_=data
            ink.append((QImage.fromData(png),stops[0][1],y+dy-height/2,width,height))
        else:ink.append(None)
    h.scanDraft=(wipe,draw,ink)
    h.pic=h.base
    h.inline.setRows(rows)
    return True


def paint(h,p):
    wipe,draw,ink_runs=h.scanDraft
    z=h.z
    def scaled(r):return QRectF(r.x0*z,r.y0*z,r.width*z,r.height*z)
    p.save()
    p.setClipRect(scaled(h.liveFrame))
    if wipe is not None:
        p.save()
        p.setClipRect(scaled(wipe))
        p.drawPixmap(h.paper.rect(),h.editBackdrop)
        p.restore()
    f=h.inline.font()
    for (line,stops,y,size,ink),image in zip(draw,ink_runs):
        if image:
            img,x,top,width,height=image
            p.setRenderHint(p.RenderHint.SmoothPixmapTransform)
            p.drawImage(QRectF(x*z,top*z,width*z,height*z),img)
            continue
        f.setPixelSize(max(1,round(size*z)))
        p.setFont(f)
        p.setPen(QColor.fromRgb(ink))
        for ch,(_,x) in zip(line,stops):
            if not ch.isspace():p.drawText(QPointF(x*z,y*z),ch)
    p.restore()
