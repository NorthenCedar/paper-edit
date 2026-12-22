"""Horizontal underline rules and existing URI annotations on editable text."""
from itertools import groupby
import pymupdf as pdf
import rich


def geometry(page,b):
    # Store distances relative to the PDF baseline, independent of zoom.
    # A prior Type 3 label may leave a covered rule in the content stream.
    # Prefer the most recently painted matching rule on each line.
    from dataclasses import replace
    candidates=list(rules(page))
    result=[]
    for _,_,r in b.members or [(0,b.text,b.box)]:
        hits=underlines(replace(b,box=r),candidates)
        if hits:
            a=hits[-1]
            result.append((((a.y0+a.y1)*.5-r.y0-b.baseline)/b.size,a.height/b.size))
        else:result.append(None)
    return result if any(result) else []


def rules(page):
    for d in page.get_cdrawings():
        for op in d['items']:
            if op[0]=='re' and d.get('fill') is not None:
                r=pdf.Rect(op[1])
            elif op[0]=='l' and d.get('color') is not None and len(d['items'])==1:
                (x,y),(u,v)=op[1:]
                h=(d.get('width') or .5)/2
                if abs(y-v)>.15:continue
                r=pdf.Rect(min(x,u),y-h,max(x,u),y+h)
            else:continue
            if 0<r.height<=5 and r.width>max(3,r.height*5):yield r


def underlines(b,lines):
    y=b.box.y0+b.baseline
    return [a for a in lines if .045*b.size<((a.y0+a.y1)/2-y)<.265*b.size
            and a.height<=.15*b.size and a.x0>=b.box.x0-1.5 and a.x1<=b.box.x1+1.5
            and a.width>=.45*b.size]


def collect(page,blocks):
    lines=list(rules(page))
    if not lines:return blocks
    result=[]
    for b in blocks:
        match=underlines(b,lines)
        if match:
            flags=rich.normalize(b.text,b.styles)[1] or [(0,None)]*len(b.text)
            if any(a.width>=b.box.width-1.5 for a in match):
                flags=[(f|rich.UNDERLINE,c) for f,c in flags]
            else:
                chars=[c for g in page.get_text('rawdict',flags=0,clip=b.box+(-1,-1,1,1))['blocks']
                       for l in g.get('lines',()) for s in l['spans'] for c in s['chars']
                       if abs(c['origin'][1]-b.box.y0-b.baseline)<.5 and
                       b.box.x0-.05<=(c['bbox'][0]+c['bbox'][2])/2<=b.box.x1+.05]
                if len(chars)==len(flags):
                    for j,c in enumerate(chars):
                        x=(c['bbox'][0]+c['bbox'][2])/2
                        if any(a.x0<=x<=a.x1 for a in match):
                            f,col=flags[j];flags[j]=(f|rich.UNDERLINE,col)
            b.styles=ranges(flags)
        # Keep a detached trailing stop with its label, but outside its link and underline.
        if result and b.text in ('.','。',',','，','!','?'):
            prev=result[-1]
            if (abs(prev.box.x1-b.box.x0)<.8 and abs(prev.box.y0+prev.baseline-b.box.y0-b.baseline)<.35
                    and any(f&rich.UNDERLINE and r==len(prev.text) for _,r,f,_ in prev.styles)):
                prev.styles+=((len(prev.text),len(prev.text)+1,0,b.color),)
                prev.box=prev.box|b.box
                prev.areas=(pdf.Rect(prev.box),)
                prev.text+=b.text
                continue
        result.append(b)
    return result


def ranges(flags):
    runs=[];start=0
    for (f,col),items in groupby(flags):
        end=start+sum(1 for _ in items)
        if f or col is not None:runs.append((start,end,f,col))
        start=end
    return tuple(runs)


def links(page,block):
    return [l for l in page.get_links() if l.get('kind')==pdf.LINK_URI and l.get('uri')
            and any((a&l['from']).get_area()>.72*l['from'].get_area() and
                    abs(a.x0-l['from'].x0)<2 and abs(a.x1-l['from'].x1)<block.size
                    for a in block.areas or (block.box,))]


def clear_rules(page,b):
    # Remove only fully covered line art. Never redact text, images or the containing panel.
    bands=[]
    marks=list(rules(page))
    for _,_,r in b.members or [(0,b.text,b.box)]:
        from dataclasses import replace
        bands.extend(underlines(replace(b,box=r),marks))
    if not bands:return
    for a in bands:
        pad=max(.6,a.height+.1)
        page.add_redact_annot(a+(-pad,-pad,pad,pad),fill=False,cross_out=False)
    page.apply_redactions(images=0,graphics=1,text=1)


def relink(page,old,planned,marks,metric,size,top):
    if not old or not planned or len({v['uri'] for v in old})!=1:return
    # Keep the original destination. Editing display text should never create a new URL.
    for pos,t,r in planned:
        if not t.strip():continue
        end=len(t.rstrip())
        if marks and end and not marks[pos+end-1][0]&rich.UNDERLINE and t[end-1] in '.,!?。，':
            end-=1
        if not end:continue
        x=r.x0+metric.text_length(t[:end],fontsize=size)
        page.insert_link({'kind':pdf.LINK_URI,'uri':old[0]['uri'],
                          'from':pdf.Rect(r.x0,r.y0+top-size*.88,x,r.y0+top+size*.23)})
