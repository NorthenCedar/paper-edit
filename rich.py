"""Offsets are Python character positions except at the Qt document boundary."""
from itertools import groupby

def collect(chunks,base):
    runs=[];offset=0
    for s in chunks:
        last=offset+len(s['text'])
        color=s['color'] if s['color']!=base['color'] else None
        bold=bool(s.get('ink_stroke') or s['flags']&16 and not base['flags']&16)
        if color is not None or bold:runs.append((offset,last,bold,color))
        offset=last
    return tuple(runs)

def shifted(styles,n):
    return tuple((l+n,r+n,b,c) for l,r,b,c in styles)

def normalize(text,styles):
    if not styles:return text.replace('\r','').replace('\t','    '),()
    flags=[(False,None)]*len(text)
    for l,r,b,c in styles:
        if 0<=l<r<=len(text):flags[l:r]=[(b,c)]*(r-l)
    data=[];result=[]
    for ch,style in zip(text,flags):
        if ch=='\r':continue
        part='    ' if ch=='\t' else ch
        data.append(part);result.extend([style]*len(part))
    return ''.join(data),result

class Painter:
    def __init__(self,text,styles,family):
        self.text=text;self.styles=styles;self.offset=0;self.family=family
        self.fonts=set()
    def parts(self,line):
        if not self.styles:
            yield line,False,None
            return
        pos=self.offset
        while pos<len(self.text) and self.text[pos]==' ' and not self.text.startswith(line,pos):pos+=1
        if not self.text.startswith(line,pos):raise ValueError('样式与排版位置不一致，请检查换行。')
        self.offset=pos+len(line)
        if self.text[self.offset:self.offset+1]=='\n':self.offset+=1
        idx=0
        for (bold,c),items in groupby(self.styles[pos:pos+len(line)]):
            end=idx+sum(1 for _ in items)
            yield line[idx:end],bold,c
            idx=end
    def draw(self,p,line,x,y,size,color,resource=None,angle=0.,invisible=False):
        import math
        from engine import FONTS,font,fontpath,ALIAS,rgb,faces,pdf
        family=self.family
        tilted=abs(angle)>=1.8
        rad=math.radians(angle) if tilted else 0.
        ux,uy=(math.cos(rad),math.sin(rad)) if tilted else (1.,0.)
        rot=pdf.Matrix(-angle) if tilted else None
        for run,bold,override in self.parts(line):
            ink=color if override is None else override
            face=family
            if bold:
                candidate=family+(' Bold' if family.isascii() else ' 粗体')
                if candidate in FONTS and abs(font(candidate).text_length(run,fontsize=size)-font(family).text_length(run,fontsize=size))<.2:
                    face=candidate
            for reuse,part in faces.runs(resource if (not bold and not tilted and not invisible) else None,run,font(face),size):
                advance=font(face).text_length(part,fontsize=size)
                if reuse and faces.draw_exact(p,resource,part,x,y,size,ink,advance):
                    self.fonts.add('PDF 原字形')
                elif part:
                    self.fonts.add('本机字体')
                    synthetic=bold and face==family and 'Bold' not in face and '粗体' not in face
                    pt=pdf.Point(x,y)
                    kw={'morph':(pt,rot)} if tilted else {}
                    mode=3 if invisible else (2 if synthetic else 0)
                    p.insert_text(pt,part,fontsize=size,fontfile=fontpath(face),
                                  fontname=ALIAS+str(list(FONTS).index(face)),color=rgb(ink),fill=rgb(ink),
                                  render_mode=mode,border_width=.032,**kw)
                x+=advance*ux
                y+=advance*uy
