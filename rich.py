"""Offsets are Python character positions except at the Qt document boundary."""
from itertools import groupby

# Keep the original four-field style ranges readable by older drafts.
BOLD, ITALIC, UNDERLINE, STRIKE = 1, 2, 4, 8

def weight(s):
    name=s['font'].lower()
    return bool(s.get('ink_stroke') or s['flags']&16 or
                any(k in name for k in ('bold','demi','heavy','black','粗体')))

def slanted(s):
    return bool(s['flags']&2 or any(k in s['font'].lower() for k in ('italic','oblique')))

def collect(chunks,base):
    runs=[];offset=0
    for s in chunks:
        last=offset+len(s['text'])
        color=s['color'] if s['color']!=base['color'] else None
        bold=int(bool(s.get('ink_stroke') or weight(s) and not weight(base)))
        if slanted(s) and not slanted(base):bold|=ITALIC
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
    def _draw_fallback_run(self,p,part,x,y,size,ink,face,bold,tilted,rot,ux,uy,invisible):
        from engine import FONTS,font,fontpath,local_alias,rgb,faces,pdf
        base_f=font(face)
        synthetic=bold and 'Bold' not in face and '粗体' not in face
        mode=3 if invisible else (2 if synthetic else 0)
        # Split into native-face runs, system-fallback-font chars, and captured glyph images.
        buf=[]
        def flush_buf():
            nonlocal x,y
            if not buf:return
            s=''.join(buf);buf.clear()
            self.fonts.add('本机字体')
            pt=pdf.Point(x,y)
            kw={'morph':(pt,rot)} if tilted else {}
            p.insert_text(pt,s,fontsize=size,fontfile=fontpath(face),
                          fontname=local_alias(p,list(FONTS).index(face)),color=rgb(ink),fill=rgb(ink),
                          render_mode=mode,border_width=.032,**kw)
            adv=base_f.text_length(s,fontsize=size)
            x+=adv*ux;y+=adv*uy
        for ch in part:
            if faces.glyph_image(ch) is not None:
                flush_buf()
                adv=faces.draw_glyph_image(p,ch,x,y,size)
                self.fonts.add("字形贴图");x+=adv*ux;y+=adv*uy
            elif ch in (' ','\t') or base_f.has_glyph(ord(ch),fallback=0):
                buf.append(ch)
            else:
                flush_buf()
                fb=faces.fallback_font(ch)
                if fb is not None:
                    fb_path,fb_face,fb_tag=fb
                    self.fonts.add('自动补字')
                    pt=pdf.Point(x,y)
                    kw={'morph':(pt,rot)} if tilted else {}
                    p.insert_text(pt,ch,fontsize=size,fontfile=fb_path,
                                  fontname=local_alias(p,fb_tag),color=rgb(ink),fill=rgb(ink),
                                  render_mode=mode,border_width=.032,**kw)
                    adv=fb_face.text_length(ch,fontsize=size)
                    x+=adv*ux;y+=adv*uy
                else:
                    buf.append(ch)
        flush_buf()
        return x,y

    def draw(self,p,line,x,y,size,color,resource=None,angle=0.,invisible=False,rule=None):
        import math
        from engine import FONTS,font,faces
        family=self.family
        tilted=abs(angle)>=1.8
        rad=math.radians(angle) if tilted else 0.
        ux,uy=(math.cos(rad),math.sin(rad)) if tilted else (1.,0.)
        rot=__import__('pymupdf').Matrix(-angle) if tilted else None
        import pymupdf as pdf
        from engine import rgb
        for run,flags,override in self.parts(line):
            ink=color if override is None else override
            bold=bool(flags&BOLD)
            italic=bool(flags&ITALIC)
            face=family
            if bold:
                candidate=family+(' Bold' if family.isascii() else ' 粗体')
                if candidate in FONTS and abs(font(candidate).text_length(run,fontsize=size)-font(family).text_length(run,fontsize=size))<.2:
                    face=candidate
            shear=italic and 'Italic' not in face
            if shear and face+' Italic' in FONTS:
                if abs(font(face+' Italic').text_length(run,fontsize=size)-font(face).text_length(run,fontsize=size))<.2:
                    face+=' Italic';shear=False
            matrix=rot
            if shear:
                matrix=pdf.Matrix(1,0,.20,1,0,0)*pdf.Matrix(-angle if tilted else 0)
            x0,y0=x,y
            for reuse,part in faces.runs(resource if (not bold and not italic and not tilted and not invisible) else None,run,font(face),size):
                if reuse and faces.draw_exact(p,resource,part,x,y,size,ink):
                    self.fonts.add('PDF 原字形')
                    advance=faces.exact_width(resource,part,size)
                    x+=advance*ux;y+=advance*uy
                elif part:
                    x,y=self._draw_fallback_run(p,part,x,y,size,ink,face,bold,tilted or shear,matrix,ux,uy,invisible)
            if not invisible:
                for flag,offset in ((UNDERLINE,.094),(STRIKE,-.29)):
                    if flags&flag:
                        thickness=max(.28,size*.052)
                        if rule and flag==UNDERLINE:
                            offset,weight=rule
                            thickness=weight*size
                        dx,dy=-uy*size*offset,ux*size*offset
                        p.draw_line((x0+dx,y0+dy),(x+dx,y+dy),color=rgb(ink),width=thickness)
