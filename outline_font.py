"""Recover editable Type 3 glyphs when an empty text font labels visible vector paths."""
from collections import defaultdict
import re
from faces import FontResource

PREFIX='PaperOutline'

def _paths(drawing,chars,size):
    # Split compound fills into subpaths. Assign holes to the same character
    # as their outer contour by measuring against the PDF advance boxes.
    by_line=defaultdict(list)
    for u,g,(x,y),r in chars:
        if g>=0 and not chr(u).isspace() and r[2]>x:
            by_line[y].append((x,r[2],g))
    if not by_line or len(by_line)>100 or len(drawing['items'])>80000:return {}
    contours=[]
    for item in drawing['items']:
        if item[0]=='re':
            l,t,r,b=item[1]
            if b-t<.15*size and r-l>size*.45 and any(.045*size<(t+b)/2-y<.265*size for y in by_line):
                continue
        if item[0] not in ('l','c'):return {}
        if not contours or contours[-1][-1][-1]!=item[1]:contours.append([])
        contours[-1].append(item)
    paths=defaultdict(list)
    for contour in contours:
        pts=[pt for item in contour for pt in item[1:]]
        xs,ys=zip(*pts)
        l,r,t,b=min(xs),max(xs),min(ys),max(ys)
        if r-l<.001 or b-t<.001:continue
        if r-l>size*1.6 or b-t>size*1.5:return {}
        mid=(l+r)*.5
        y=min(by_line,key=lambda v:abs(v-size*.31-(t+b)*.5))
        x,end,g=min(by_line[y],key=lambda a:max(a[0]-mid,mid-a[1],0)+abs(a[0]+a[1]-2*mid)*.05)
        if b<y-1.25*size or t>y+size*.43:continue
        if mid<x-size*.13 or mid>end+size*.13 or b>y+size*.43 or t<y-size*1.25:return {}
        def point(q):
            return f'{(q[0]-x)*1000/size:.3f} {(y-q[1])*1000/size:.3f}'
        ops=[point(pts[0])+' m']
        for op in contour:ops.append(' '.join(point(pt) for pt in op[2:])+' '+op[0])
        paths[g,x,y].append(' '.join(ops)+' h')
    result={}
    for (g,x,y),ops in paths.items():
        result.setdefault(g,' '.join(ops)+(' f*' if drawing['even_odd'] else ' f'))
    return result

def _new(doc,obj,stream=None):
    ref=doc.get_new_xref()
    doc.update_object(ref,obj)
    if stream:doc.update_stream(ref,stream.encode('ascii'))
    return ref

def _font(doc,codes,paths,kern):
    widths=[];mapping=[];names=[];procs=[]
    for ch,(code,advance) in codes.items():
        w=advance*1000
        proc=_new(doc,'<<>>',f'{w:.5f} 0 -400 -450 1800 1500 d1\n'+paths[ch])
        names.append('/G'+code);procs.append(f'/G{code} {proc} 0 R')
        widths.append(f'{w:.5f}')
        mapping.append(f'<{code}> <{ch.encode("utf-16-be").hex()}>')
    table=''
    for i in range(0,len(mapping),90):
        batch=mapping[i:i+90]
        table+=f'{len(batch)} beginbfchar\n'+'\n'.join(batch)+'\nendbfchar\n'
    cmap=_new(doc,'<<>>','begincmap\n/CMapType 2 def\n1 begincodespacerange\n<00> <FF>\nendcodespacerange\n'+table+'endcmap')
    pairs=' '.join(f'{ord(a)} {ord(b)} {v:.7f}' for (a,b),v in kern.items())
    import uuid
    name=PREFIX+uuid.uuid4().hex[:12]
    ref=_new(doc,f"""<</Type/Font/Subtype/Type3/Name/{name}
        /FontBBox[-400 -450 1800 1500]/FontMatrix[.001 0 0 .001 0 0]
        /FirstChar 1/LastChar {len(names)}/Widths[{' '.join(widths)}]
        /Encoding<</Type/Encoding/Differences[1 {' '.join(names)}]>>
        /Resources<<>>/CharProcs<<{' '.join(procs)}>>/ToUnicode {cmap} 0 R
        /PaperPairs[{pairs}]>>""")
    return ref

def lookup(page,block):
    if block.source.startswith(PREFIX):
        entries=[f for f in page.get_fonts() if f[3]==block.source and f[4].startswith(PREFIX)]
        if len(entries)!=1:return None
        return reopen(page,entries[0][0])
    if not block.source.startswith('Type3 ('):return None
    doc=page.parent
    # insert_pdf may renumber xrefs. Bind to the trace under the selected row.
    area=block.areas[0] if block.areas else block.box
    traces=page.get_texttrace()
    def coverage(s):
        return sum(1 for u,g,pt,r in s['chars'] if area.x0-.1<=(r[0]+r[2])*.5<=area.x1+.1
                   and area.y0<=pt[1]<=area.y1)
    s=max((s for s in traces if s['font'].startswith('Type3 (')),key=coverage,default=None)
    if not s or not coverage(s):return None
    ref=int(s['font'].split('(')[1].split()[0])
    if doc.xref_get_key(ref,'Name')[1].startswith('/'+PREFIX):
        return reopen(page,ref)
    if doc.xref_get_key(ref,'FontBBox')[1].replace(' ','')!='[0000]':return None
    if len(s['chars'])>5000 or not 2<=s['size']<=250 or s['dir'][0]<.9999:return None
    dr=next((v for v in page.get_cdrawings() if v['seqno']==s['seqno']-1 and v['type']=='f'),None)
    if not dr or len(dr.get('fill') or ())!=3 or dr['fill_opacity']<.99:return None
    size=s['size']
    # Only reconstruct glyphs whose own CharProc is empty. The visible outlines
    # are a separate fill, immediately before the matching text trace.
    first=next((g for u,g,pt,r in s['chars'] if g>=0 and not chr(u).isspace()),None)
    kind,value=doc.xref_get_key(ref,'CharProcs/C'+str(first))
    if kind!='xref' or not doc.xref_stream(int(value.split()[0])).strip().endswith(b'd1'):return None
    # One path may describe more than one paragraph, some already edited.
    # Only associate contours on the baselines still present in this trace.
    contours=_paths(dr,s['chars'],size)
    if not contours:return None
    names={};paths={};codes={};kern={}
    for j,(u,g,(x,y),r) in enumerate(s['chars']):
        if g<0 or u<32:continue
        ch=chr(u)
        if u==65533:
            ch=next((t[k] for _,t,b in block.members or ((0,block.text,block.box),)
                     if b.y0<=y<=b.y1 and b.x0-.05<=x<=b.x1+.05
                     for k in [sum(1 for _,gid,(ox,oy),_ in s['chars'][:j] if gid>=0 and abs(oy-y)<.2 and ox>=b.x0-.05)]
                     if k<len(t) and t[k] in '•·.'),None)
            if not ch:continue
        if ch not in codes:
            if not ch.isspace() and g not in contours:return None
            if len(codes)>=254:return None
            codes[ch]=(f'{len(codes)+1:02x}',int((r[2]-x)*1000/size+.0001)/1000)
            paths[ch]=contours.get(g,'')
        names[j]=ch
        if j and j-1 in names:
            _,_,(px,py),pr=s['chars'][j-1]
            if abs(py-y)<.05 and x>px:
                prev=names[j-1]
                delta=(x-px)/size-codes[prev][1]
                if .0011<abs(delta)<.9:kern[prev,ch]=delta
    if not codes:return None
    if not (set(block.text.strip())-{' ','\n'}<=codes.keys()):
        # A preserved prefix may coexist with rows already written with the
        # recovered font. Reuse that full alphabet on the next edit.
        for span in traces:
            if not span['font'].startswith(PREFIX) or abs(span['size']-size)>.05:continue
            if not any(a.x0-.1<=pt[0]<=a.x1 and a.y0<=pt[1]<=a.y1
                       for _,_,pt,_ in span['chars'][:1] for a in block.areas):continue
            from dataclasses import replace
            prior=lookup(page,replace(block,source=span['font']))
            if prior and all(c in prior[1] and abs(prior[1][c][1]-w)<.002 for c,(_,w) in codes.items()):
                prior.path_fill=True;prior.ink=tuple(dr['fill'])
                return prior
        return None
    xref=_font(doc,codes,paths,kern)
    alias=doc.xref_get_key(xref,'Name')[1].lstrip('/')
    res=FontResource(alias,codes,xref)
    res.kern=kern
    res.path_fill=True
    res.ink=tuple(dr['fill'])
    return res

def reopen(page,ref):
    doc=page.parent
    alias=next((f[4] for f in page.get_fonts() if f[0]==ref),None)
    if not alias or not re.fullmatch(r'PaperOutline[a-zA-Z0-9]+',alias):return None
    stream=doc.xref_stream(int(doc.xref_get_key(ref,'ToUnicode')[1].split()[0]))
    if not stream:return None
    widths=doc.xref_get_key(ref,'Widths')[1].strip('[]').split()
    codes={}
    for a,b in re.findall(rb'<([a-fA-F0-9]{2})>\s*<([a-fA-F0-9]{4,8})>',stream):
        ch=bytes.fromhex(b.decode()).decode('utf-16-be')
        codes[ch]=(a.decode(),float(widths[int(a,16)-1])/1000)
    pairs=doc.xref_get_key(ref,'PaperPairs')[1].strip('[]').split()
    res=FontResource(alias,codes,ref)
    res.kern={(chr(int(a)),chr(int(b))):float(k) for a,b,k in zip(*[iter(pairs)]*3)}
    return res

def clear_paths(page,block):
    """Cover ascenders/descenders too; text-layer bounds often clip the bottom of g and y."""
    from engine import erase_text,render,repair
    import numpy as np
    boxes=block.areas or (block.box,)
    z=min(4.,2600/max(1,block.box.width))
    regions=[]
    for b in boxes:
        # Extend only into inter-line whitespace. Sample the clear left margin.
        r=(b+(-.05*block.size,-.06*block.size,.05*block.size,.13*block.size))&page.rect
        clip=(r+(-3,-1,3,1))&page.rect
        arr=render(page,z,clip)[0]
        samples=np.vstack((arr[:,0],arr[:,-1],arr[0],arr[-1]))
        bg=np.median(samples,axis=0)
        flat=(np.max(abs(samples-bg),axis=1)<5).mean()>.77
        regions.append((r,tuple(bg/255.) if flat else None))
    erase_text(page,block)
    for r,bg in regions:
        if bg is None:repair(page,r,'快速修补')
        else:page.draw_rect(r,color=None,fill=bg)


def fallback(source,default):
    # Match Latin advances to installed regular and bold faces for absent letters.
    from engine import font
    import statistics
    sample=[(c,w) for c,(_,w) in source[1].items() if c.isascii() and c.isalpha()]
    if len(sample)<5:return default
    def score(name):
        f=font(name)
        return statistics.median(abs(f.text_length(c,fontsize=1)-w) for c,w in sample)
    best=min(('Arial','Arial Bold','Calibri','Times New Roman'),key=score)
    return best if score(best)<.04 else default
