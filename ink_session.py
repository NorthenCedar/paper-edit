"""In-memory scan adjustment recipes. Never serialize source crops into a PDF."""
from dataclasses import dataclass,replace
from hashlib import blake2s
import re
import pymupdf as pdf

ZERO=(0,0,0)

def signature(doc,xref):
    return blake2s(doc.xref_stream(xref),digest_size=12).digest()

def region(rows,span):
    if not span:return ()
    a,b=span
    return tuple((float(xs[0]),float(xs[-1]),float((r.top+r.bottom)/2))
                 for r in rows if len(xs:=[x for n,x in r.stops if a<=n<=b])>1)

def matches(a,b):
    return len(a)==len(b) and all(abs(l-x)<1.25 and abs(r-y)<1.25 and abs(c-z)<3
                                    for (l,r,c),(x,y,z) in zip(a,b))

@dataclass(frozen=True)
class Record:
    positions:tuple
    settings:tuple
    streams:tuple
    recipe:object=None
    original:object=None

    def valid(self,page,contents):
        return all(i in contents and signature(page.parent,i)==digest for i,digest in self.streams)

    def remove(self,page):
        contents=page.get_contents()
        if not self.valid(page,contents):raise ValueError('原文字层已改变，请重新选择。')
        drop={i for i,_ in self.streams}
        update(page,[i for i in contents if i not in drop])

def update(page,ids):
    page.parent.xref_set_key(page.xref,'Contents','['+' '.join(f'{i} 0 R' for i in ids)+']')

def record(page,positions,tuning,streams,recipe=None):
    return Record(positions,tuning,tuple((i,signature(page.parent,i)) for i in streams),recipe)

def active_records(page,records):
    ids=set(page.get_contents())
    return tuple(r for r in records if r.valid(page,ids))

def source_rows(page,records,lines):
    """Keep the original OCR boxes even when the visible line is heavily softened."""
    result=[]
    for entry in reversed(active_records(page,records)):
        if not entry.original:continue
        for row in entry.original:
            if any(row.box.intersects(r.box) for r in result+lines):continue
            result.append(row)
    return result


def recall(records,rows,span=None):
    if not rows:return None,None
    if span:
        pos=region(rows,span)
        return span,next((r for r in reversed(records) if matches(r.positions,pos)),None)
    for rec in reversed(records):
        found=[]
        for a,b,y in rec.positions:
            row=min(rows,key=lambda r:abs((r.top+r.bottom)/2-y))
            found.extend(min(row.stops,key=lambda p:abs(p[1]-x))[0] for x in (a,b))
        if found and matches(rec.positions,region(rows,(min(found),max(found)))):
            return (min(found),max(found)),rec
    return None,None

@dataclass(frozen=True)
class Generated:
    source:object
    line:object
    text:str
    size:float
    center:float
    left:float
    right:float
    bound:object
    search:tuple=()

    def replace(self,page,old,settings):
        # Replace our own drawing at its original stacking position; leave
        # the invisible search layer and any later PDF objects in place.
        contents=page.get_contents()
        pos=contents.index(old.streams[0][0])
        old.remove(page)
        from copy import copy
        source=copy(self.source);source.tuning=settings
        png,_,height,*_=source.raster(self.line,self.text,self.size)
        rect=pdf.Rect(self.left,self.center-height/2,self.right,self.center+height/2)
        if self.bound:rect &= self.bound
        if not page.rect.contains(rect) or rect.is_empty:raise ValueError('字面超出页面，请减小大小。')
        rect=source.placed(self.line,rect)
        place_image(page,rect,png)
        updated=page.get_contents()
        stream=updated.pop()
        updated.insert(pos,stream)
        update(page,updated)
        return record(page,old.positions,settings,[stream],self)


def place_image(page,box,png):
    """Keep the exact dimensions of a new image, including at export zoom.

    Rounding a scale in insert_image can add an entire pixel to an aligned
    rectangle. Only rewrite our own newly generated, single-image stream.
    """
    page.insert_image(box,stream=png,keep_proportion=False)
    if page.rotation:return
    doc=page.parent
    ref=page.get_contents()[-1]
    stream=doc.xref_stream(ref)
    match=re.fullmatch(rb'\s*q\s+[-.0-9\s]+cm\s+(/\S+)\s+Do\s+Q\s*',stream)
    if not match:return
    # Bias the edges very slightly inward. PDF coordinates are float32,
    # and an edge just below integer 505 would otherwise floor to 504.
    pad=min(.001,box.width/1000,box.height/1000)
    rect=(box+(pad,pad,-pad,-pad))*~page.transformation_matrix
    matrix=f'{rect.width:.9f} 0 0 {rect.height:.9f} {rect.x0:.9f} {rect.y0:.9f}'
    doc.update_stream(ref,b'q\n'+matrix.encode('ascii')+b' cm\n'+match[1]+b' Do\nQ\n')


def insert(page,box,png,source,row,text,size):
    place_image(page,box,png)
    if source.captures is None:return
    from copy import copy
    model=copy(source)
    model.borrowed={k:v for k,v in source.borrowed.items() if k[1] in text}
    model.captures=None;model._source=None;model.selection=None;model.records=()
    center=(box.y0+box.y1)/2
    recipe=Generated(model,row,text,size,center,box.x0,box.x1,row.cell)
    source.captures.append(record(page,((box.x0,box.x1,center),),source.tuning,
                                  [page.get_contents()[-1]],recipe))


def tune(page,model,rows,existing,block):
    if existing and existing.recipe:
        return existing.recipe.replace(page,existing,model.tuning)
    if existing:existing.remove(page)
    if not any(model.tuning):return
    before=set(page.get_contents())
    model.retouch(page,rows)
    added=[i for i in page.get_contents() if i not in before and b' Do' in page.parent.xref_stream(i)]
    if added:
        regions=region(rows,model.selection)
        touched=tuple(line for line in (block.region_lines or (block,))
                      if any(line.box.y0<=y<=line.box.y1 for _,_,y in regions))
        return replace(record(page,regions,model.tuning,added),original=touched)
