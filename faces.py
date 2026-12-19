"""Use an unambiguous page font and already observed character codes where possible."""
import re
import pymupdf as pdf

def norm(name):
    return re.sub(r'[\s_-]','',name.split('+')[-1]).lower().removesuffix('regular')

def original_codes(page,block):
    if block.kind!='text' or not block.source:return None
    name=norm(block.source)
    matches=[f for f in page.get_fonts(full=True) if not f[6] and norm(f[3])==name]
    if len(matches)!=1:return None
    ref,ext,kind,base,alias,enc,_=matches[0]
    if not re.fullmatch('[A-Za-z0-9_.-]+',alias):return None
    doc=page.parent
    identity=enc=='Identity-H' and kind=='Type0' and ext=='ttf'
    if identity:
        desc=re.search(r'(\d+)\s+\d+\s+R',doc.xref_get_key(ref,'DescendantFonts')[1])
        if not desc:return None
        mapping=doc.xref_get_key(int(desc[1]),'CIDToGIDMap')[1]
        if mapping not in ('/Identity','null'):return None
    elif not (enc=='WinAnsiEncoding' and kind in ('TrueType','Type1') and doc.xref_get_key(ref,'Encoding')[1]=='/WinAnsiEncoding'):return None
    chars={}
    for span in page.get_texttrace():
        if norm(span['font'])!=name or span.get('type')!=0 or span['dir'][0]<.999:continue
        for uni,gid,xy,box in span['chars']:
            if uni<32 or uni>0x10ffff or gid<=0 or gid>65535:continue
            ch=chr(uni)
            if not identity and not (32<=uni<=126):continue
            code=f'{gid:04x}' if identity else f'{uni:02x}'
            if ch in chars and chars[ch][0]!=code:return None
            chars[ch]=(code,(box[2]-box[0])/span['size'])
    return (alias,chars) if chars else None

def runs(source,line,face,size):
    """Preserve runs of existing glyphs even if a subset lacks the new characters."""
    if not source or len(line)>1500:return [(False,line)]
    codes=source[1]
    result=[]
    start=0;prev=None
    for i,c in enumerate(line):
        reuse=c in codes and abs(codes[c][1]*size-face.text_length(c,fontsize=size))<=.12
        if i and reuse!=prev:
            result.append((prev,line[start:i]))
            if len(result)>60:return [(False,line)]
            start=i
        prev=reuse
    return result+[(prev,line[start:])]

def draw_exact(page,source,line,x,y,size,color,measure):
    if not source or not line:return False
    alias,codes=source
    if any(c not in codes for c in line):return False
    if not any(f[4]==alias and not f[6] for f in page.get_fonts(full=True)):return False
    lengths=[codes[c][1]*size for c in line]
    if abs(sum(lengths)-measure)>max(.4,.008*measure):return False
    # Keep PDF text selectable. Reuse the font resource and glyphs already present.
    if abs(page.transformation_matrix.a-1)>.001 or abs(page.transformation_matrix.d+1)>.001:return False
    pt=pdf.Point(x,y)*~page.transformation_matrix
    rgb=' '.join(f'{((color>>s)&255)/255:.6f}' for s in (16,8,0))
    data=''.join(codes[c][0] for c in line)
    stream=f'\nq BT /{alias} {size:.5f} Tf {rgb} rg 1 0 0 1 {pt.x:.6f} {pt.y:.6f} Tm <{data}> Tj ET Q\n'
    page.wrap_contents()
    pdf.TOOLS._insert_contents(page,stream.encode('ascii'),1)
    return True

def fit_scan(crop,text,family,z,initial):
    """Estimate true ink height and baseline instead of using the padded OCR box."""
    import numpy as np,cv2
    from engine import specimen_font
    h,w=crop.shape[:2]
    if not text.strip() or min(h,w)<8:return initial,0.,0.
    gray=cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
    if np.median(gray)<120:gray=255-gray
    _,mask=cv2.threshold(gray,0,255,cv2.THRESH_OTSU|cv2.THRESH_BINARY_INV)
    yy,xx=np.where(mask)
    if len(xx)<12:return initial,0.,0.
    # Reject isolated specks without dropping the thin ends of 一 or a serif.
    columns=np.flatnonzero(np.bincount(xx)>=max(1,int(h*.018)))
    if not len(columns):return initial,0.,0.
    l,t=columns[0],np.percentile(yy,.25)
    r,b=columns[-1]+1,np.percentile(yy,99.75)+1
    f=specimen_font(family)
    left,top,right,bot=f.getbbox(text,anchor='ls')
    if bot<=top or right<=left:return initial,0.,0.
    ink=f.getmask(text[0],mode='L').getbbox()
    if ink:left+=ink[0]
    measured=(b-t)*48/(bot-top)/z
    width=(r-l)*48/max(1,right-left)/z
    size=min(w*48/max(1,f.getlength(text))/z,h/z,initial*1.12,max(initial*.87,.65*measured+.35*width))
    baseline=t/z-top*size/48
    if not .68*size<=baseline<=h/z-.04*size:return initial,0.,0.
    return size,baseline,max(0,l/z-left*size/48)

