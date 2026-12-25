"""Edit the end of a scanned line without repainting its prefix."""
from dataclasses import replace
from unicodedata import category
import pymupdf as pdf
import ink_session,scan_match

def terminal_mark(old,new):
    """Delete or replace only the final punctuation, in either width."""
    if len(old)<2 or not category(old[-1]).startswith('P'):return False
    return new==old[:-1] or (new!=old and new[:-1]==old[:-1] and category(new[-1]).startswith('P'))


def mark_left(page,model,row,x):
    """Leave blank source columns before a mark intact even at fractional zoom."""
    if not model or not row.scan_grid or row.source.startswith('PaperScan:'):return x
    sample=model.samples.get(scan_match.key(row))
    if not sample or not sample.native or row.box.x1<=x:return x
    from engine import render
    import numpy as np
    a,z,left,_=render(page,sample.z,pdf.Rect(x,row.box.y0,row.box.x1,row.box.y1))
    if a.shape[1]<4 or abs(z-sample.z)>.001:return x
    paper=np.median(a[[0,-1]].reshape(-1,3),axis=0)
    ink=np.flatnonzero(np.max(np.abs(a-paper),axis=(0,2))>12)
    if not len(ink):return x
    # Leave one source pixel for the faint antialiased edge of the old mark.
    return max(x,(left+int(ink[0])-1)/z)


def mark_size(row,stops):
    """A stretched hidden prefix can report a different size from the mark."""
    from engine import font
    if row.source.startswith('PaperScan:') and len(stops)==len(row.text)+1:
        unit=font(row.family).text_length(row.text[-1],fontsize=1)
        if unit>0:
            size=(stops[-1][1]-stops[-2][1])/unit
            if .9*row.size<size<1.1*row.size:return size
    return row.size


def original_cut(row,new):
    if (row.kind!='ocr' or not row.baseline or row.score<.9 or row.cell is not None
            or not new or row.text==new or row.text==new+'.'):return False
    # Equal-length changes normally go through CJK slot replacement, which
    # only handles ideographs. Keep the original gap before terminal marks.
    if terminal_mark(row.text,new) and not row.text.endswith('.'):return True
    if len(row.text)<4:return False
    # Backspace followed by typing in the same edit is a single replacement.
    end=max(2,len(row.text)*2//3)
    retype=(new.startswith(row.text[:end]) and not new.startswith(row.text)
            and len(new)!=len(row.text) and not (row.text.endswith('.') and new.startswith(row.text[:-1])))
    return (retype or row.text.startswith(new) or
            (new.replace(' ','')==row.text.replace(' ','') and not new.startswith(row.text)))


def eligible(row,new,style,face,pt,ink,flow,blend):
    return (row.kind=='ocr' and (row.source.startswith('PaperScan:') or original_cut(row,new)) and row.cell is None
            and flow in ('智能排版','固定字号') and not blend and not style and not row.styles
            and row.family==face and abs(row.size-pt)<.051 and row.color==ink
            and abs(row.angle)<1.8 and row.text!=new and new and row.text.startswith(new[0])
            and not new.startswith(row.text) and '\n' not in new)


def restore(page,row,new,model,background,patch):
    """Roll back our own overlay and search stream together, or repair just the cut."""
    from paper_text import positions
    from engine import erase_text,repair
    mapped=positions(page,row)[0]
    if len(mapped.stops)!=len(row.text)+1:return
    n=0
    for a,b in zip(new,row.text):
        if a!=b:break
        n+=1
    if not n or not row.text[:n].strip():return
    if any(a[1]>=b[1] for a,b in zip(mapped.stops,mapped.stops[1:])):return
    y=row.box.y0+row.baseline
    size=row.size
    contents=page.get_contents()
    drop=set()
    # For multiple consecutive appends, walk right to left, stopping at
    # the run containing the edit. The scanned paper underneath is intact.
    end=len(row.text)
    for rec in reversed(model.records if model else ()):
        g=rec.recipe
        if not g or not g.search or g.line.text+g.text!=row.text[:end]:continue
        if (abs(g.right-mapped.stops[end][1])>1 or abs(y-g.line.box.y0-g.line.baseline)>.4
                or abs(g.left-mapped.stops[len(g.line.text)][1])>1):continue
        # A single image may contain both tuned words and their punctuation.
        # Keep that image in place and mask only the mark, as on a saved PDF.
        if len(g.line.text)<n and terminal_mark(row.text,new):break
        if not replace(rec,streams=rec.streams+g.search).valid(page,contents):break
        end=len(g.line.text)
        if end<n:
            # Rebuild the changed run from the same sample and size.
            n=end
        drop.update(i for i,_ in rec.streams+g.search)
        size=g.size
        if end<=n:break
    if drop:ink_session.update(page,[i for i in contents if i not in drop])
    if terminal_mark(row.text,new):size=mark_size(row,mapped.stops)
    x=mapped.stops[n][1]
    scanned=not row.source.startswith('PaperScan:')
    if end>n:
        # Saved PDFs may no longer have individually addressable drawing streams.
        # Trim only the changed area; never clean or rescale the untouched prefix.
        cut=pdf.Rect(x,row.box.y0,mapped.stops[end][1]+.1,max(row.box.y1,y+.2*size))&page.rect
        if scanned:
            cut.x1=row.box.x1;cut.y1=row.box.y1
            if terminal_mark(row.text,new):cut.x0=mark_left(page,model,row,x)
        if page.get_text('words',clip=cut):
            erase_text(page,replace(row,box=cut,areas=(cut,)))
        if scanned and patch:
            import io
            from PIL import Image
            buf=io.BytesIO()
            with Image.open(io.BytesIO(patch[0])) as im:
                start=round(im.width*(cut.x0-row.box.x0)/row.box.width)
                im.crop((min(start,im.width-1),0,im.width,im.height)).save(buf,format='PNG')
            page.insert_image(cut,stream=buf.getvalue(),keep_proportion=False)
        else:repair(page,cut,background)
    rect=pdf.Rect(row.box);rect.x1=x
    short=replace(row,text=row.text[:n],box=rect,size=size,areas=(rect,),members=(),region_lines=())
    if scanned:
        from line_tail import _searchable_prefix
        _searchable_prefix(page,row,short.text,mapped,x,y)
        short=replace(short,source='PaperScan:'+row.family)
    # Hidden prefix spans may have different horizontal scaling than the tail.
    for group in page.get_text('dict',flags=0,clip=rect+(-1,-1,1,1))['blocks']:
        for line in group.get('lines',()):
            for span in line['spans']:
                if not span.get('alpha',255) and abs(span['origin'][1]-y)<.3:
                    scan_match.mark(page,span['bbox'][0],span['bbox'][2],y)
    stops=mapped.stops[:n+1]
    if model:
        sample=model.samples.get(scan_match.key(row))
        if sample:model.samples[scan_match.key(short)]=sample
    return short,replace(mapped,stops=stops)
