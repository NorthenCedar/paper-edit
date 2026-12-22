"""Restore omitted Latin word spaces from source geometry, never a dictionary."""
from dataclasses import replace
import numpy as np


def _align(compact,lengths,em,family):
    from engine import font
    # Match the width of every word separately. Nearest cumulative width
    # alone can move an i or l over a gap after several rounding errors.
    best=None
    for name in dict.fromkeys((family,'Arial','Arial Bold')):
        widths=np.array([font(name).text_length(c,fontsize=1) for c in compact])
        advances=np.r_[0,widths.cumsum()]
        scale=sum(lengths)/max(.001,advances[-1])
        if not .71*em<scale<1.27*em:continue
        advances*=scale
        states={0:(0.,())}
        for j,target in enumerate(lengths):
            paths={}
            limit=.155*em+.04*target
            for start,(cost,path) in states.items():
                goal=advances[start]+target
                lo=max(start+1,int(np.searchsorted(advances,goal-limit)))
                hi=min(len(compact)-len(lengths)+j+1,int(np.searchsorted(advances,goal+limit,side='right'))-1)
                for end in range(lo,hi+1):
                    err=(advances[end]-goal)/em
                    score=cost+err**2
                    if end not in paths or score<paths[end][0]:
                        paths[end]=(score,path+(end,))
            if not paths:break
            states=paths
        else:
            result=states.get(len(compact))
            if result and (best is None or result[0]<best[0]):best=result
    if best is None or best[0]>.012*len(lengths):return ()
    return best[1][:-1]


def _gaps(page,line):
    from engine import render,ink_mask
    from native_spans import _fragments
    text=line.text
    if (len(text)<4 or len(text)>320 or line.styles or abs(line.angle)>=1.8
            or not any(c.isascii() and c.isalpha() for c in text)):return set()
    src=''.join(g['c'] for _,g,_ in _fragments(page,line.box)).strip()
    compact=''.join(text.split())
    if ' ' in src and ''.join(src.split())==compact:
        boundaries=set()
        count=0
        for c in src:
            if c.isspace():boundaries.add(count)
            else:count+=1
        return boundaries
    if len(compact)<4 or not all(c.isascii() or c in '’“”–—‘•' for c in compact):return set()
    arr,z,_,_=render(page,min(6.,3200/max(1,line.box.width)),line.box)
    if min(arr.shape[:2])<10:return set()
    em=line.size*z
    if em<16:return set()
    _,contrast=ink_mask(arr)
    mask=contrast>max(12.,np.percentile(contrast,97)*.40)
    # Discard stray strokes from adjacent rows or the edge of a card.
    if line.baseline:
        baseline=line.baseline*z
        mask[:max(0,int(baseline-.85*em))]=False
        mask[int(baseline+.21*em):]=False
    mask[mask.mean(axis=1)>.82]=False
    active=mask.sum(axis=0)>=max(1,.035*em)
    if active.mean()>.96:return set()
    spans=np.flatnonzero(np.diff(np.r_[0,active,0])).reshape(-1,2)
    if len(spans)<3:return set()
    gaps=spans[1:,0]-spans[:-1,1]
    # Ignore an isolated list marker when OCR has already omitted it.
    if (gaps[0]>.51*em and spans[0,1]-spans[0,0]<.34*em and compact[0].isalpha()
            and mask[:,spans[0,0]:spans[0,1]].any(axis=1).sum()<.34*em):
        spans=spans[1:]
        gaps=gaps[1:]
    cuts=np.flatnonzero(gaps>max(.215*em,np.median(gaps)+.115*em))
    if not len(cuts):return set()
    # Each measured word must agree with the widths of the corresponding
    # letters. A ligature can span multiple letters even on a sharp scan.
    starts=np.r_[spans[0,0],spans[cuts+1,0]]
    ends=np.r_[spans[cuts,1],spans[-1,1]]
    lengths=ends-starts+.085*em
    breaks=_align(compact,lengths,em,line.family)
    return {i for i in breaks if 0<i<len(compact)
            and compact[i-1] not in "‘'’-/@(" and compact[i] not in ".,;:!?@-’'/)"}


def restore_spaces(page,line):
    if line.kind!='ocr':return line
    gaps=_gaps(page,line)
    if not gaps:return line
    out=[];pos=0
    for c in line.text:
        if not c.isspace():
            if pos in gaps and out and not out[-1].isspace():out.append(' ')
            pos+=1
        out.append(c)
    return replace(line,text=''.join(out))
