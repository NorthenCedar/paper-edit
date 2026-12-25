"""Use an unambiguous page font, recover unmapped glyphs, and preserve original PDF glyphs."""
import io, re, struct, functools, hashlib
import pymupdf as pdf
from PIL import Image
import numpy as np

GLYPH_IMAGES = {}  # ch -> (png_bytes, width_ratio, height_ratio, ascent_ratio)
_QT_FONT_CACHE = {}  # sha1 -> qt_family or None


class FontResource(tuple):
    """2-tuple (alias, codes) carrying the PDF font xref so erase_text cannot orphan a unique page font."""
    def __new__(cls, alias, codes, xref):
        obj = super().__new__(cls, (alias, codes))
        obj.xref = xref
        return obj


def _ensure_page_font(page, alias, xref):
    """If apply_redactions pruned a font used only by the edited word (e.g. a brand logo), re-attach it."""
    if any(f[4] == alias and not f[6] for f in page.get_fonts(full=True)):
        return True
    if not xref:
        return False
    doc = page.parent
    try:
        if '/Font' not in doc.xref_object(xref):
            return False
        # Handle both direct and indirect /Resources and /Font dictionaries safely.
        res_type, res_val = doc.xref_get_key(page.xref, 'Resources')
        res_xref = page.xref
        prefix = 'Resources/'
        m = re.search(r'(\d+)\s+\d+\s+R', res_val)
        if res_type == 'xref' and m:
            res_xref = int(m[1])
            prefix = ''
        f_type, f_val = doc.xref_get_key(res_xref, f'{prefix}Font')
        fm = re.search(r'(\d+)\s+\d+\s+R', f_val)
        if f_type == 'xref' and fm:
            doc.xref_set_key(int(fm[1]), alias, f'{xref} 0 R')
        else:
            doc.xref_set_key(res_xref, f'{prefix}Font/{alias}', f'{xref} 0 R')
        return any(f[4] == alias and not f[6] for f in page.get_fonts(full=True))
    except Exception:
        return False
def norm(name):
    return re.sub(r'[\s_-]', '', name.split('+')[-1]).lower().removesuffix('mt').removesuffix('regular')


def _find_font_entry(page, block):
    if block.kind != 'text' or not block.source:
        return None
    # Several resource aliases can name the very same embedded subset.
    fonts = list({f[0]:f for f in page.get_fonts(full=True) if not f[6]}.values())
    exact = [f for f in fonts if f[3] == block.source]
    if len(exact) == 1:
        return exact[0]
    name = norm(block.source)
    matches = [f for f in fonts if norm(f[3]) == name]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # Disambiguate multiple subsets of the same base family by checking texttrace inside block.box.
        hit_names = []
        for span in page.get_texttrace():
            if span.get('type') != 0:
                continue
            sb = pdf.Rect(span['bbox'])
            if (sb & block.box).get_area() > 0:
                hit_names.append(span['font'])
        for hn in hit_names:
            sub = [f for f in matches if f[3] == hn or f[3].split('+')[-1] == hn.split('+')[-1]]
            if len(sub) == 1:
                return sub[0]
    return None


def _parse_cid_to_gid_map(doc, desc_xref):
    """Return ('identity', None) or ('map', {gid: cid}) for a Type0 descendant font."""
    key_type, val = doc.xref_get_key(desc_xref, 'CIDToGIDMap')
    if val in ('/Identity', 'null'):
        return 'identity', None
    m = re.search(r'(\d+)\s+\d+\s+R', val)
    if not m:
        return None, None
    try:
        stream = doc.xref_stream(int(m[1]))
    except Exception:
        return None, None
    if not stream or len(stream) < 2:
        return None, None
    gid_to_cid = {}
    n = len(stream) // 2
    gids = struct.unpack(f'>{n}H', stream[:n * 2])
    for cid, gid in enumerate(gids):
        if gid > 0 and gid not in gid_to_cid:
            gid_to_cid[gid] = cid
    return 'map', gid_to_cid


def _parse_differences_encoding(doc, font_xref):
    """Parse /Encoding /Differences into {unicode_char: byte_code} when present."""
    ktype, val = doc.xref_get_key(font_xref, 'Encoding')
    if val == '/WinAnsiEncoding':
        return 'winansi', None
    enc_text = val
    m = re.search(r'(\d+)\s+\d+\s+R', val)
    if m:
        try:
            enc_text = doc.xref_object(int(m[1]))
        except Exception:
            return None, None
    if '/Differences' not in enc_text:
        return None, None
    dm = re.search(r'/Differences\s*\[([^\]]+)\]', enc_text, re.S)
    if not dm:
        return None, None
    try:
        from fontTools import agl
    except Exception:
        return None, None
    # Start from WinAnsi base if specified, then overlay /Differences.
    char_to_code = {}
    if '/WinAnsiEncoding' in enc_text:
        for b in range(32, 256):
            try:
                ch = bytes([b]).decode('cp1252')
                char_to_code[ch] = b
            except Exception:
                pass
    code = 0
    for tok in re.findall(r'\d+|/[^\s/\[\]()<>]+', dm[1]):
        if tok.startswith('/'):
            gname = tok[1:]
            u = agl.toUnicode(gname)
            if u and len(u) == 1 and 0 <= code <= 255:
                char_to_code[u] = code
            code += 1
        else:
            code = int(tok)
    return ('diff', char_to_code) if char_to_code else (None, None)


class _DocumentCodes(dict):
    """Defer cross-page work until a glyph is actually missing on this page."""
    def __init__(self,chars,doc,ref,name,mode,aux):
        super().__init__(chars)
        self.lookup=(doc,ref,name,mode,aux)

    def __contains__(self,ch):
        if super().__contains__(ch):return True
        if self.lookup and ch and ch.isprintable() and not ch.isspace():
            doc,ref,name,mode,aux=self.lookup
            self.lookup=None
            if not doc.is_closed:
                for uni,(gid,width) in _shared_glyphs(doc,ref,name).items():
                    cid=gid if mode=='identity' else aux.get(gid)
                    if cid is not None and 0<cid<=65535:
                        self.setdefault(chr(uni),(f'{cid:04x}',width))
        return super().__contains__(ch)

    def __missing__(self,ch):
        if ch in self:return self[ch]
        raise KeyError(ch)

    def get(self,ch,default=None):
        return self[ch] if ch in self else default


def _shared_glyphs(doc,ref,name):
    """Index visible glyphs once per shared font object, never by family alone."""
    cache=doc.__dict__.setdefault('_paper_glyphs',{})
    if ref in cache:return cache[ref]
    found={};ambiguous=set()
    for number in range(len(doc)):
        try:
            entries=doc.get_page_fonts(number,full=True)
            if not any(f[0]==ref and not f[6] for f in entries):continue
            if any(f[0]!=ref and norm(f[3])==name for f in entries):continue
            for span in doc[number].get_texttrace():
                sz=span.get('size',0.)
                if (norm(span['font'])!=name or span['type']!=0 or span['dir'][0]<.999
                        or sz<=0 or span.get('opacity',1)<.9):continue
                for uni,gid,_,box in span['chars']:
                    if not 32<=uni<=0x10ffff or uni==0xfffd or not 0<gid<=65535:continue
                    if uni in found and found[uni][0]!=gid:ambiguous.add(uni)
                    width=(box[2]-box[0])/sz
                    if 0<width<4:found.setdefault(uni,(gid,width))
        except (ValueError,RuntimeError,KeyError):continue
    for u in ambiguous:found.pop(u,None)
    cache[ref]=found
    return found


def original_codes(page, block):
    entry = _find_font_entry(page, block)
    if not entry:
        return None
    ref, ext, kind, base, alias, enc, _ = entry
    if not re.fullmatch('[A-Za-z0-9_.-]+', alias):
        return None
    doc = page.parent
    name = norm(base)
    mode = None
    aux = None
    if enc == 'Identity-H' and kind == 'Type0' and ext in ('ttf', 'otf', 'cff', 'pfb', ''):
        desc = re.search(r'(\d+)\s+\d+\s+R', doc.xref_get_key(ref, 'DescendantFonts')[1])
        if not desc:
            return None
        mode, aux = _parse_cid_to_gid_map(doc, int(desc[1]))
        if not mode:
            return None
    elif kind in ('TrueType', 'Type1'):
        mode, aux = _parse_differences_encoding(doc, ref)
        if not mode:
            return None
    else:
        return None

    chars = {}
    for span in page.get_texttrace():
        if norm(span['font']) != name or span.get('type') != 0 or span['dir'][0] < .999:
            continue
        sz = float(span.get('size') or 0)
        if sz <= 0:
            continue
        in_block = (pdf.Rect(span['bbox']) & block.box).get_area() > 0
        for uni, gid, xy, box in span['chars']:
            if uni == 0xFFFD:
                if not in_block:
                    continue
                if mode == 'identity' and 0 <= gid <= 65535:
                    code = f'{gid:04x}'
                elif mode == 'map' and gid in aux:
                    code = f'{aux[gid]:04x}'
                elif mode == 'map' and gid == 0:
                    code = '0000'
                else:
                    continue
                ch = '\ufffd'
                if ch not in chars:
                    chars[ch] = (code, max(0.2, (box[2] - box[0]) / sz))
                continue
            if uni < 32 or uni > 0x10ffff or gid <= 0 or gid > 65535:
                continue
            ch = chr(uni)
            if mode == 'identity':
                code = f'{gid:04x}'
            elif mode == 'map':
                cid = aux.get(gid)
                if cid is None:
                    continue
                code = f'{cid:04x}'
            elif mode == 'winansi':
                try:
                    raw_b = ch.encode('cp1252')
                    if len(raw_b) != 1:
                        continue
                    code = f'{raw_b[0]:02x}'
                except UnicodeEncodeError:
                    continue
            elif mode == 'diff':
                b = aux.get(ch)
                if b is None:
                    continue
                code = f'{b:02x}'
            else:
                continue
            if ch in chars and chars[ch][0] != code:
                # Prefer the glyph code actually used inside the edited block.
                if in_block:
                    chars[ch] = (code, max(0.0, (box[2] - box[0]) / sz))
                continue
            chars[ch] = (code, max(0.0, (box[2] - box[0]) / sz))
    if mode in ('identity','map'):
        # One-page preview copies can renumber xrefs. Resolve the original
        # resource via the unchanged page alias before looking up other pages.
        source=getattr(doc,'_paper_origin',None)
        parent,original=doc,ref
        if source:
            parent,refs=source
            original=refs.get((alias,base))
        if chars and original and len(parent)>1:
            chars=_DocumentCodes(chars,parent,original,name,mode,aux)
    if chr(160) in chars:chars.setdefault(chr(32),chars[chr(160)])
    return FontResource(alias, chars, ref) if chars else None


# ---- Automatic System Fallback Fonts (symbols, bullets, CJK, math) ----

@functools.lru_cache(1)
def _fallback_pool():
    import os
    from pathlib import Path
    windir = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    candidates = [
        'msyh.ttc', 'seguisym.ttf', 'arial.ttf', 'simsun.ttc',
        'cambria.ttc', 'segoeui.ttf', 'calibri.ttf', 'simhei.ttf',
    ]
    pool = []
    for i, fn in enumerate(candidates):
        p = windir / fn
        if p.is_file():
            try:
                pool.append((str(p), pdf.Font(fontfile=str(p)), f'FB{i}'))
            except Exception:
                pass
    return tuple(pool)


@functools.lru_cache(512)
def fallback_font(ch):
    """Find an installed Windows font that has a glyph for `ch` (e.g. •, —, ✓, →)."""
    if not ch or ch == '\ufffd':
        return None
    cp = ord(ch)
    for path, face, tag in _fallback_pool():
        try:
            if face.has_glyph(cp, fallback=0):
                return (path, face, tag)
        except Exception:
            pass
    return None


def glyph_image(ch):
    return GLYPH_IMAGES.get(ch)


def capture_glyph_image(page, box, size, baseline_y=None):
    """Crop an unmapped glyph from the PDF page into a crisp transparent-background PNG."""
    from engine import render, ink_mask
    clip = pdf.Rect(box) & page.rect
    if clip.is_empty or clip.width < 0.5 or clip.height < 0.5:
        return None
    pad = max(1.5, min(12.0, size * 0.36))
    expanded = (clip + (-pad, -pad, pad, pad)) & page.rect
    z = min(12.0, max(4., 120.0 / max(4.0, clip.height)))
    try:
        arr, rz, ox, oy = render(page, z, expanded)
    except Exception:
        return None
    if min(arr.shape[:2]) < 3:
        return None
    # A wide solid stripe may be wider than the morphological filter.
    # Recover its coverage against the border rather than narrowing every stroke.
    edges=np.vstack([arr[0],arr[-1],arr[:,0],arr[:,-1]])
    bg=np.median(edges,axis=0)
    if np.percentile(np.abs(edges-bg),65)<9:
        combined=np.max(np.abs(arr.astype(float)-bg),axis=2)
    else:
        _,combined=ink_mask(arr)
    # Font metrics describe the advance, not the ink. A missing-glyph stripe
    # can extend above or below the em box. Keep those strokes in the stamp.
    # Do not widen horizontally into adjacent letters.
    x0 = max(0, int(round(clip.x0 * rz - ox)))
    y0 = max(0, int(round(clip.y0 * rz - oy)))
    x1 = min(arr.shape[1], max(x0 + 1, int(round(clip.x1 * rz - ox))))
    y1 = min(arr.shape[0], max(y0 + 1, int(round(clip.y1 * rz - oy))))
    if baseline_y is not None and x1>x0:
        density=np.mean(combined[:,x0:x1]>18,axis=1)
        occupied=np.flatnonzero(density>.12)
        reach=max(2,int(size*rz*.105))
        for row in occupied[occupied<y0][::-1]:
            if y0-row>reach:break
            y0=int(row)
        for row in occupied[occupied>=y1]:
            if row-y1>reach:break
            y1=int(row)+1
    sub_rgb = arr[y0:y1, x0:x1]
    sub_comb = combined[y0:y1, x0:x1]
    if min(sub_rgb.shape[:2]) < 2:
        return None
    peak = float(np.percentile(sub_comb, 98)) if sub_comb.size else 0.0
    if peak < 8.0:
        return None
    alpha = np.clip((sub_comb - peak * 0.14) / max(1.0, peak * 0.62) * 255.0, 0, 255).astype(np.uint8)
    rgba = np.dstack([sub_rgb, alpha])
    buf = io.BytesIO()
    Image.fromarray(rgba, mode='RGBA').save(buf, format='PNG')
    sz = max(1.0, float(size))
    w_ratio = max(0.04, clip.width / sz)
    h_ratio = max(0.04, (y1-y0) / (rz*sz))
    asc_ratio = ((baseline_y - (oy+y0)/rz) / sz) if baseline_y is not None else (h_ratio * 0.82)
    asc_ratio = max(-.5, min(2., asc_ratio))
    return (buf.getvalue(), w_ratio, h_ratio, asc_ratio)


def _insert_stamp_font(page, entry):
    """An inline PDF character with a bitmap CharProc, not a loose page image."""
    png, width, height, asc = entry
    name = 'PaperGlyph' + hashlib.sha256(png+repr(entry[1:]).encode()).hexdigest()[:16]
    for ref,_,kind,base,alias,_,parent in page.get_fonts(full=True):
        if kind == 'Type3' and not parent and alias == name:
            return alias, ref
    doc = page.parent
    def obj(body, stream=None):
        ref=doc.get_new_xref()
        doc.update_object(ref, body)
        if stream is not None:
            doc.update_stream(ref,stream,compress=True)
        return ref
    with Image.open(io.BytesIO(png)) as im:
        rgba=im.convert('RGBA')
        fields=f'/Type/XObject/Subtype/Image/Width {im.width}/Height {im.height}/BitsPerComponent 8'
        mask=obj(f'<<{fields}/ColorSpace/DeviceGray>>',rgba.getchannel('A').tobytes())
        bitmap=obj(f'<<{fields}/ColorSpace/DeviceRGB/SMask {mask} 0 R>>',rgba.convert('RGB').tobytes())
    w,h,top=round(width*1000,3),round(height*1000,3),round(asc*1000,3)
    bottom=round(top-h,3)
    proc=obj('<<>>',f'{w} 0 d0 q {w} 0 0 {h} 0 {bottom} cm /Im Do Q'.encode())
    cmap=obj('<<>>',b'''begincmap
/CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
1 beginbfchar
<41> <FFFD>
endbfchar
endcmap''')
    ref=obj(f'''<</Type/Font/Subtype/Type3/Name/{name}
        /FontBBox [0 {bottom} {w} {top}]/FontMatrix [.001 0 0 .001 0 0]
        /CharProcs <</paperSymbol {proc} 0 R>> /FirstChar 65/LastChar 65/Widths [{w}]
        /Encoding <</Type/Encoding/Differences [65 /paperSymbol]>>
        /Resources <</XObject <</Im {bitmap} 0 R>>>> /ToUnicode {cmap} 0 R>>''')
    if not _ensure_page_font(page,name,ref):
        raise ValueError('无法写入行内字形，请保留原文。')
    return name,ref


def _read_stamp_font(doc, ref, box, size, baseline):
    """Recover the original RGBA bytes on re-edit instead of sampling screen pixels again."""
    try:
        kind,x=doc.xref_get_key(ref,'Resources/XObject/Im')
        if kind!='xref':return None
        obj=int(x.split()[0])
        pix=pdf.Pixmap(doc,obj)
        if pix.width*pix.height>4000000 or pix.n!=3:return None
        mask=int(doc.xref_get_key(obj,'SMask')[1].split()[0])
        alpha=pdf.Pixmap(doc,mask)
        if alpha.n!=1 or pix.width!=alpha.width or pix.height!=alpha.height:return None
        image=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        image.putalpha(Image.frombytes('L',image.size,alpha.samples))
        stream=io.BytesIO();image.save(stream,'PNG')
        bounds=[float(v) for v in doc.xref_get_key(ref,'FontBBox')[1].strip('[]').split()]
        if len(bounds)==4 and bounds[3]>bounds[1]:
            return stream.getvalue(),box.width/size,(bounds[3]-bounds[1])/1000,bounds[3]/1000
        return stream.getvalue(),box.width/size,box.height/size,(baseline-box.y0)/size
    except (RuntimeError,ValueError,IndexError,ZeroDivisionError):
        return None


def draw_glyph_image(page, ch, x, y, size):
    """Draw a captured glyph PNG inline at baseline (x, y) and return its horizontal advance."""
    entry = GLYPH_IMAGES.get(ch)
    if not entry:
        return 0.0
    if ch!='\ufffd':
        alias,ref=_insert_stamp_font(page,entry)
        source=FontResource(alias,{ch:('41',entry[1])},ref)
        if not draw_exact(page,source,ch,x,y,size,0):
            raise ValueError('无法按原位置绘制符号。')
        return size*entry[1]
    png_bytes, w_ratio, h_ratio, asc_ratio = entry
    w = w_ratio * size
    h = h_ratio * size
    rect = pdf.Rect(x, y - asc_ratio * size, x + w, y - asc_ratio * size + h)
    if not rect.is_empty:
        page.insert_image(rect, stream=png_bytes, keep_proportion=False)
    return w


# ---- Metric-Aware Face Wrapper (Exact PDF widths + Fallback + Glyph Images) ----

class MetricFace:
    """Drop-in pdf.Font metric adapter: exact original PDF advances + system fallback + glyph stamps."""
    def __init__(self, base_face, source=None):
        self.base = base_face
        self.codes = source[1] if source else {}
        self.kern = getattr(source,'kern',{})

    def has_glyph(self, cp, fallback=0):
        ch = chr(cp)
        if ch in self.codes:
            return True
        if self.base.has_glyph(cp, fallback=0):
            return True
        if fallback_font(ch) is not None:
            return True
        if ch in GLYPH_IMAGES:
            return True
        return False

    def text_length(self, text, fontsize=12):
        if not text:
            return 0.0
        codes = self.codes
        base = self.base
        # Fast path when no special glyph overrides are involved.
        if not codes and not any(c in GLYPH_IMAGES for c in text) and all(c in (' ', '\n', '\t') or base.has_glyph(ord(c), fallback=0) for c in text):
            return base.text_length(text, fontsize=fontsize)
        total = pair_adjust(self.kern,text)*fontsize
        buf = []
        def flush():
            nonlocal total
            if buf:
                total += base.text_length(''.join(buf), fontsize=fontsize)
                buf.clear()
        for c in text:
            if c in GLYPH_IMAGES:
                flush()
                total += GLYPH_IMAGES[c][1] * fontsize
            elif c in codes:
                flush()
                total += codes[c][1] * fontsize
            elif c in (' ', '\n', '\t') or base.has_glyph(ord(c), fallback=0):
                buf.append(c)
            else:
                flush()
                fb = fallback_font(c)
                if fb is not None:
                    total += fb[1].text_length(c, fontsize=fontsize)
                elif c in GLYPH_IMAGES:
                    total += GLYPH_IMAGES[c][1] * fontsize
                else:
                    total += base.text_length(c, fontsize=fontsize)
        flush()
        return total


def measure_face(base_face, source=None):
    return MetricFace(base_face, source)


def pair_adjust(pairs,line):
    if not pairs:return 0.
    return sum(pairs.get((a,b),0.) for a,b in zip(line,line[1:]))

def exact_width(source, line, size):
    if not source or not line:
        return 0.0
    codes = source[1]
    return (sum(codes[c][1] for c in line)+pair_adjust(getattr(source,'kern',{}),line))*size


def runs(source, line, face, size):
    """Preserve runs of existing PDF glyphs without rejecting them against fallback font widths."""
    if not source or len(line) > 1500:
        return [(False, line)]
    codes = source[1]
    result = []
    start = 0
    prev = None
    for i, c in enumerate(line):
        reuse = c in codes and c not in GLYPH_IMAGES
        if i and reuse != prev:
            result.append((prev, line[start:i]))
            if len(result) > 80:
                return [(False, line)]
            start = i
        prev = reuse
    return result + [(prev, line[start:])]


def draw_exact(page, source, line, x, y, size, color, measure=None):
    if not source or not line:
        return False
    alias, codes = source
    if any(c not in codes for c in line):
        return False
    if not _ensure_page_font(page, alias, getattr(source, 'xref', 0)):
        return False
    # Keep PDF text selectable. Reuse the font resource and glyphs already present.
    if abs(page.transformation_matrix.a - 1) > .001 or abs(page.transformation_matrix.d + 1) > .001:
        return False
    pt = pdf.Point(x, y) * ~page.transformation_matrix
    rgb = ' '.join(f'{((color >> s) & 255) / 255:.6f}' for s in (16, 8, 0))
    data = ''.join(codes[c][0] for c in line)
    draw=f'<{data}> Tj'
    if getattr(source,'kern',None):
        parts=[]
        for i,c in enumerate(line):
            adjust=source.kern.get((line[i-1],c),0.) if i else 0.
            if adjust:parts.append(f'{-adjust*1000:.5f}')
            parts.append('<'+codes[c][0]+'>')
        draw='['+' '.join(parts)+'] TJ'
    stream = f'\nq BT /{alias} {size:.5f} Tf {rgb} rg 1 0 0 1 {pt.x:.6f} {pt.y:.6f} Tm {draw} ET Q\n'
    page.wrap_contents()
    pdf.TOOLS._insert_contents(page, stream.encode('ascii'), 1)
    return True


# ---- Recover Unmapped (\uFFFD) Characters from Embedded Fonts & Geometry ----

def _font_gid_unicode_map(doc, xref):
    """Build {gid: unicode_char} from an embedded TTF/OTF font's cmap and glyph names."""
    mapping = {}
    try:
        _, ext, _, buf = doc.extract_font(xref)
        if not buf or ext not in ('ttf', 'otf', 'cff'):
            return mapping
        from fontTools.ttLib import TTFont
        from fontTools import agl
        tt = TTFont(io.BytesIO(buf), lazy=True)
        try:
            glyph_order = tt.getGlyphOrder()
            name_to_uni = {}
            cmap = tt.getBestCmap() or {}
            for cp, gname in cmap.items():
                if cp >= 32 and cp != 0xFFFD and gname not in name_to_uni:
                    name_to_uni[gname] = chr(cp)
            for gid, gname in enumerate(glyph_order):
                if gid == 0:
                    continue
                if gname in name_to_uni:
                    mapping[gid] = name_to_uni[gname]
                else:
                    u = agl.toUnicode(gname)
                    if u and len(u) == 1 and ord(u) >= 32 and u != '\ufffd':
                        mapping[gid] = u
        finally:
            tt.close()
    except Exception:
        pass
    return mapping


def _type3_gid_unicode_map(doc, xref):
    """Inspect a Type3 font's /Encoding /Differences to recover glyph names like /bullet or /period."""
    mapping = {}
    try:
        from fontTools import agl
        mode, diff_map = _parse_differences_encoding(doc, xref)
        if mode == 'diff' and diff_map:
            for ch, code in diff_map.items():
                if ch and ch != '\ufffd':
                    mapping[code] = ch
        # Also inspect /CharProcs keys directly if /Differences was inline or non-standard.
        obj = doc.xref_object(xref)
        dm = re.search(r'/Differences\s*\[([^\]]+)\]', obj, re.S)
        if dm:
            code = 0
            for tok in re.findall(r'\d+|/[^\s/\[\]()<>]+', dm[1]):
                if tok.startswith('/'):
                    u = agl.toUnicode(tok[1:])
                    if u and len(u) == 1 and ord(u) >= 32 and u != '\ufffd':
                        mapping[code] = u
                    code += 1
                else:
                    code = int(tok)
    except Exception:
        pass
    return mapping


def _dot_ink(page, box, size):
    """Use visible ink, not the em box. Reject stripes, rings and disconnected strokes."""
    from engine import render
    import cv2
    clip = pdf.Rect(box) & page.rect
    if clip.is_empty or size < .5 or clip.width > 1.4 * size:
        return None
    arr, z, x, y = render(page, min(12., 100./size), clip)
    if min(arr.shape[:2]) < 3:
        return None
    diff = np.abs(arr.astype(np.float32) - np.median(arr, axis=(0,1))).max(axis=2)
    if diff.max() < 10:
        return None
    mask = (diff > .45*diff.max()).astype(np.uint8)
    _,_,stats,_ = cv2.connectedComponentsWithStats(mask)
    if len(stats) < 2:
        return None
    left,top,w,h,n = max(stats[1:], key=lambda v:v[4])
    if n < .88*mask.sum() or not .63 <= w/h <= 1.55 or n < .60*w*h:
        return None
    if not mask[top+h//2,left+w//2] or min(w,h) < .038 * size * z:
        return None
    return pdf.Rect((x+left)/z,(y+top)/z,(x+left+w)/z,(y+top+h)/z)


def _stamp_key(stamp, reserved):
    # A distinct one-unit Qt index per unknown shape. Avoid assigning actual source characters.
    start = int.from_bytes(hashlib.sha256(stamp[0]).digest()[:2], 'big')
    for n in range(6400):
        ch = chr(0xe000 + (start+n)%6400)
        if ch not in reserved and (ch not in GLYPH_IMAGES or (GLYPH_IMAGES[ch][0]==stamp[0] and
                all(abs(a-b)<.0001 for a,b in zip(GLYPH_IMAGES[ch][1:],stamp[1:])))):
            GLYPH_IMAGES[ch] = stamp
            return ch
    return '\ufffd'


def _guess_dot_glyph(box, size, baseline_y, text, pos):
    """High-precision geometric recovery for common broken-ToUnicode period (.) and bullet (•)."""
    w, h = box.width, box.height
    if size <= 0 or w <= 0 or h <= 0:
        return None
    aspect = w / max(0.1, h)
    if not (0.45 <= aspect <= 1.9):
        return None
    # Leading centered bullet dot at start of line (or after newline).
    at_line_start = (pos == 0 or (pos > 0 and text[pos - 1] == '\n'))
    if at_line_start and 0.10 * size <= h <= 0.50 * size and 0.10 * size <= w <= 0.50 * size:
        cy = (box.y0 + box.y1) * 0.5
        above_base = baseline_y - cy
        if 0.14 * size <= above_base <= 0.65 * size:
            return '•'
    # Tiny baseline period dot after a letter/digit/closing bracket.
    if pos > 0 and h <= 0.34 * size and w <= 0.34 * size:
        prev = text[pos - 1]
        if prev.isalnum() or prev in ')]}”’"\'':
            if abs(box.y1 - baseline_y) <= 0.28 * size:
                return '.'
    return None


def type3_names(page):
    names=set()
    for ref,_,kind,base,*_ in page.get_fonts(full=True):
        if kind=='Type3':
            names.update((base, f'Type3 ({ref} 0 R)'))
    return names


def recover_unmapped(page, blocks):
    """Recover real Unicode (•, ., etc.) for \ufffd spans and capture raster stamps for truly unmapped glyphs."""
    ambiguous = set('\ufffd•·')
    reserved = set(''.join(b.text for b in blocks))
    if not reserved.intersection(ambiguous):
        return
    doc = page.parent
    t3_names = type3_names(page)
    fonts_by_norm = {}
    type3_xrefs = {}
    for f in page.get_fonts(full=True):
        if not f[6]:
            if f[2] == 'Type3':
                type3_xrefs[f[0]] = f[0]
                fonts_by_norm.setdefault(norm(f[3]), []).append(f[0])
                fonts_by_norm.setdefault(norm(f'Type3 ({f[0]} 0 R)'), []).append(f[0])
            else:
                fonts_by_norm.setdefault(norm(f[3]), []).append(f[0])

    # Collect all trace chars with uni == 0xFFFD on this page.
    bad_traces = []
    gid_maps = {}
    for span in page.get_texttrace():
        raw_fn = span['font']
        is_type3 = raw_fn.startswith('Type3') or raw_fn in t3_names
        # MuPDF exposes painted Type3 CharProcs as ignored text, even when visible.
        if span.get('type') != 0 and not (is_type3 and span.get('type') == 3):
            continue
        fn = norm(raw_fn)
        sz = float(span.get('size') or 12.0)
        for uni, gid, xy, box in span['chars']:
            if uni in (0xFFFD, 0x2022, 0xb7):
                if uni == 0xFFFD and fn not in gid_maps:
                    m = {}
                    for xref in (fonts_by_norm[fn] if len(fonts_by_norm.get(fn, ()))==1 else ()):
                        if xref in type3_xrefs or is_type3:
                            m.update(_type3_gid_unicode_map(doc, xref))
                        else:
                            m.update(_font_gid_unicode_map(doc, xref))
                    gid_maps[fn] = m
                bad_traces.append((pdf.Rect(box), fn, gid, sz, float(xy[1]), is_type3, chr(uni)))

    if not bad_traces:
        return

    for b in blocks:
        if not ambiguous.intersection(b.text):
            continue
        chars = list(b.text)
        for ch in ambiguous.intersection(b.text):
            local = sorted((t for t in bad_traces if t[-1] == ch
                            and (t[0].tl+t[0].br)*.5 in b.box), key=lambda t:t[0].x0)
            indices = [i for i,c in enumerate(b.text) if c == ch]
            if len(local) != len(indices):
                continue
            for pos,(tbox,fn,gid,sz,by,is_type3,_) in zip(indices,local):
                mapped = gid_maps.get(fn,{}).get(gid) if ch == '\ufffd' else ch
                if mapped and mapped not in ambiguous and mapped != '.':
                    chars[pos] = mapped
                    continue
                if fn.startswith('paperglyph') and len(fonts_by_norm.get(fn,()))==1:
                    stamp=_read_stamp_font(doc,fonts_by_norm[fn][0],tbox,sz,by)
                    if stamp:
                        chars[pos]=_stamp_key(stamp,reserved)
                        continue
                ink = _dot_ink(page,tbox,sz)
                if ink:
                    guess = _guess_dot_glyph(ink,sz,by,b.text,pos)
                    near_base = abs(ink.y1-by) < sz*.11 and by-(ink.y0+ink.y1)/2 < sz*.19
                    if near_base and (guess == '.' or (pos and not b.text[pos-1].isspace())):
                        chars[pos] = '.'
                        continue
                    if guess == '•' or mapped in ('•','·','.'):
                        chars[pos] = guess if guess == '•' else mapped
                        continue
                if ch == '\ufffd':
                    stamp = capture_glyph_image(page,tbox,sz,by)
                    if stamp is not None:
                        chars[pos] = _stamp_key(stamp,reserved)
        b.text = ''.join(chars)


# ---- Embedded PDF Font Registration for Qt WYSIWYG Inline Editor ----

def extract_qt_font(page, block):
    """Extract embedded TTF/OTF from PDF into Qt so inline editing matches the original typeface."""
    entry = _find_font_entry(page, block)
    if not entry:
        return None
    ref, ext = entry[0], entry[1]
    if ext not in ('ttf', 'otf'):
        return None
    try:
        _, _, _, buf = page.parent.extract_font(ref)
        if not buf or len(buf) < 64:
            return None
        key = hashlib.sha1(buf).hexdigest()
        if key in _QT_FONT_CACHE:
            return _QT_FONT_CACHE[key]
        # Verify the embedded font actually has a Unicode cmap covering at least half of block.text.
        from fontTools.ttLib import TTFont
        tt = TTFont(io.BytesIO(buf), lazy=True)
        try:
            cmap = tt.getBestCmap() or {}
        finally:
            tt.close()
        sample_chars = [c for c in block.text if not c.isspace() and c != '\ufffd']
        if not cmap or (sample_chars and sum(1 for c in sample_chars if ord(c) in cmap) < max(1, len(sample_chars) * 0.5)):
            _QT_FONT_CACHE[key] = None
            return None
        from PySide6.QtGui import QFontDatabase
        fid = QFontDatabase.addApplicationFontFromData(buf)
        if fid < 0:
            _QT_FONT_CACHE[key] = None
            return None
        fams = QFontDatabase.applicationFontFamilies(fid)
        fam = fams[0] if fams else None
        _QT_FONT_CACHE[key] = fam
        return fam
    except Exception:
        return None


def fit_scan(crop, text, family, z, initial):
    """Estimate true ink height and baseline instead of using the padded OCR box."""
    from engine import specimen_font, ink_mask
    h, w = crop.shape[:2]
    if not text.strip() or min(h, w) < 8:
        return initial, 0., 0.
    mask, _ = ink_mask(crop)
    yy, xx = np.where(mask > 0)
    if len(xx) < 12 or len(xx) > .62 * h * w:
        return initial, 0., 0.
    # Reject isolated specks without dropping the thin ends of 一 or a serif.
    columns = np.flatnonzero(np.bincount(xx) >= max(1, int(h * .018)))
    if not len(columns):
        return initial, 0., 0.
    l, t = columns[0], np.percentile(yy, .25)
    r, b = columns[-1] + 1, np.percentile(yy, 99.75) + 1
    f = specimen_font(family)
    left, top, right, bot = f.getbbox(text, anchor='ls')
    if bot <= top or right <= left:
        return initial, 0., 0.
    ink = f.getmask(text[0], mode='L').getbbox()
    if ink:
        left += ink[0]
    measured = (b - t) * 48 / (bot - top) / z
    width = (r - l) * 48 / max(1, right - left) / z
    size = min(w * 48 / max(1, f.getlength(text)) / z, h / z, initial * 1.12, max(initial * .87, .65 * measured + .35 * width))
    baseline = t / z - top * size / 48
    if not .68 * size <= baseline <= h / z - .04 * size:
        return initial, 0., 0.
    return size, baseline, max(0, l / z - left * size / 48)


def join_symbol_runs(blocks):
    """Join just the touching runs split by standalone symbol drawing commands."""
    if not any(any(c in GLYPH_IMAGES for c in b.text) for b in blocks):
        return blocks
    out=[]
    for b in sorted(blocks,key=lambda b:(round(b.box.y0+b.baseline,1),b.box.x0)):
        prev=out[-1] if out else None
        if (prev and abs(prev.box.y0+prev.baseline-b.box.y0-b.baseline)<.45
                and abs(prev.size-b.size)<.55 and -.5<=b.box.x0-prev.box.x1<=.65
                and (prev.text[-1:] in GLYPH_IMAGES or b.text[:1] in GLYPH_IMAGES)):
            from dataclasses import replace
            r=prev.box|b.box
            base=b if all(c in GLYPH_IMAGES for c in prev.text) else prev
            n=len(prev.text)
            styles=prev.styles+tuple((l+n,h+n,f,c) for l,h,f,c in b.styles)
            out[-1]=replace(base,text=prev.text+b.text,box=r,areas=(r,),
                            baseline=base.box.y0+base.baseline-r.y0,styles=styles)
        else:
            out.append(b)
    return sorted(out,key=lambda b:(round(b.box.y0,1),b.box.x0))


def upgrade_legacy_stamps(page):
    """Wrap old PaperEdit inline image stamps in text, only within a working copy."""
    # Older builds produced contiguous q/BT/.../ET/Q and q/cm/Do/Q streams.
    # Avoid touching arbitrary inline illustrations, reused streams or non-PaperEdit PDFs.
    doc=page.parent
    fonts={f[4] for f in page.get_fonts(full=True) if not f[6] and re.fullmatch(r'Ink[a-fA-F0-9]{10}\d+',f[4])}
    if not fonts:return
    images={f[7]:f for f in page.get_images(full=True)
            if not f[-1] and f[1] and f[2]<=512 and f[3]<=512 and f[7].startswith('fzImg')}
    if not images:return
    seq=page.get_contents()
    if len(seq)<4:return
    num=rb'(-?[0-9.]+)'
    pat=rb'\s*q\s+'+num+rb'\s+0\s+0\s+'+num+rb'\s+'+num+rb'\s+'+num+rb'\s+cm\s+/([\w.-]+)\s+Do\s+Q\s*'
    def raw(ref):
        return doc.xref_stream(ref) or b''
    def preceding(ref):
        m=re.match(rb'\s*q\s+BT\s+1 0 0 1\s+'+num+rb'\s+'+num+rb'\s+Tm\s+/(\w+)\s+'+num+rb'\s+Tf\b',raw(ref))
        if not m or m[3].decode() not in fonts:return None
        return float(m[1]),float(m[2]),float(m[4])
    edits=[]
    chars=None
    for i,ref in enumerate(seq):
        if not i:continue
        m=re.fullmatch(pat,raw(ref))
        if not m or m[5].decode() not in images:continue
        prev=preceding(seq[i-1])
        if not prev and edits and edits[-1][0]==i-1:
            _,_,_,prev=edits[-1]
        if not prev:continue
        w,h,x,y=map(float,m.groups()[:4])
        left,base,size=prev
        if not (1<=size<=144 and .06*size<=w<=1.4*size and .7*size<=h<=1.4*size
                and y-.05*size<=base<=y+.46*size and x>left):continue
        if chars is None:
            chars=[(box[2],(pdf.Point(pt)*~page.transformation_matrix).y)
                   for tr in page.get_texttrace() if tr['type']==0 for _,_,pt,box in tr['chars']]
        if not any(abs(end-x)<.27 and abs(by-base)<.1 for end,by in chars):
            if not edits or edits[-1][0]!=i-1 or abs(edits[-1][1]-x)>.27:continue
        img=images[m[5].decode()]
        if not (.95<=img[2]*h/(img[3]*w)<=1.05):continue
        edits.append((i,x+w,(img[0],img[1],w,h,x,y),prev))
    if len(edits)<2:return
    for index,_,(ref,mask,w,h,x,y),(_,baseline,size) in edits:
        image=pdf.Pixmap(doc,ref)
        alpha=pdf.Pixmap(doc,mask)
        if (image.n!=3 or alpha.n!=1 or image.width!=alpha.width or image.height!=alpha.height):continue
        rgba=Image.frombytes('RGB',(image.width,image.height),image.samples)
        rgba.putalpha(Image.frombytes('L',rgba.size,alpha.samples))
        buf=io.BytesIO();rgba.save(buf,format='PNG')
        alias,_=_insert_stamp_font(page,(buf.getvalue(),w/size,h/size,(y+h-baseline)/size))
        stream=f'q BT /{alias} {size:.6f} Tf 1 0 0 1 {x:.6f} {baseline:.6f} Tm <41> Tj ET Q\n'
        fresh=doc.get_new_xref()
        doc.update_object(fresh,'<<>>');doc.update_stream(fresh,stream.encode())
        seq[index]=fresh
    doc.xref_set_key(page.xref,'Contents','['+' '.join(f'{n} 0 R' for n in seq)+']')

