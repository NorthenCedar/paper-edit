"""Preserve original character pixels when deleting, reordering, or inserting glyphs
in logos, stylized art text, and handwriting (OCR/vector-outline blocks)."""
import io, difflib
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter


def _extract_rgba_glyph(orig_rgb, combined, x0, y0, x1, y1, bg_rgb=None):
    """Extract a crisp anti-aliased RGBA cutout of one glyph from the original crop."""
    sub_rgb = orig_rgb[y0:y1, x0:x1]
    sub_comb = combined[y0:y1, x0:x1]
    if bg_rgb is not None:
        cdist = np.linalg.norm(sub_rgb.astype(np.float32) - bg_rgb[None, None, :], axis=2)
        strength = np.maximum(sub_comb, cdist)
    else:
        strength = sub_comb
    peak = float(np.percentile(strength, 96)) if strength.size else 0.0
    if peak < 8.0:
        return None
    alpha = np.clip((strength - peak * 0.12) / max(1.0, peak * 0.50) * 255.0, 0, 255).astype(np.uint8)
    # Suppress stray low-alpha border haze
    alpha[alpha < 18] = 0
    return np.dstack([sub_rgb, alpha])


def segment_glyphs(orig_rgb, old_text, limit=40):
    """Segment a single-line high-res crop into 1-to-1 RGBA cutouts for each non-space char.
    Returns (glyph_list, median_gap, word_left, baseline_y, median_h) or None if not cleanly segmentable."""
    import cv2
    from engine import ink_mask

    chars = [c for c in old_text if not c.isspace()]
    n = len(chars)
    if n < 2 or n > limit:
        return None
    h, w = orig_rgb.shape[:2]
    if min(h, w) < 10:
        return None

    mask, combined = ink_mask(orig_rgb)
    # Remove tiny dust specks while preserving dots on i/j and punctuation
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    raw_boxes = []
    min_area = max(3, int(h * 0.03))
    for i in range(1, num):
        x, y, sw, sh, area = stats[i]
        if area < min_area or (sw >= w * 0.96 and sh >= h * 0.96):
            continue
        raw_boxes.append([int(x), int(y), int(x + sw), int(y + sh)])
    if not raw_boxes:
        return None

    # Step 1: Merge vertically stacked / horizontally overlapping components (e.g. i/j dots, CJK stacked parts).
    raw_boxes.sort(key=lambda b: (b[0], b[1]))
    clusters = []
    for b in raw_boxes:
        merged = False
        for c in clusters:
            ov = min(c[2], b[2]) - max(c[0], b[0])
            min_w = max(1, min(c[2] - c[0], b[2] - b[0]))
            if ov >= 0.30 * min_w:
                c[0] = min(c[0], b[0]); c[1] = min(c[1], b[1])
                c[2] = max(c[2], b[2]); c[3] = max(c[3], b[3])
                merged = True
                break
        if not merged:
            clusters.append(list(b))
    clusters.sort(key=lambda b: b[0])

    # Step 2: If there are more clusters than chars (e.g. CJK left-right radicals like 你/湖),
    # iteratively merge the closest pair that stays within reasonable single-char width.
    if len(clusters) > n:
        total_span = clusters[-1][2] - clusters[0][0]
        max_char_w = (total_span / max(1, n)) * 1.45
        while len(clusters) > n:
            best_i = -1
            best_gap = 1e9
            for i in range(len(clusters) - 1):
                comb_w = clusters[i + 1][2] - clusters[i][0]
                gap = clusters[i + 1][0] - clusters[i][2]
                if comb_w <= max_char_w and gap < best_gap:
                    best_gap = gap
                    best_i = i
            if best_i < 0:
                return None
            a, b = clusters[best_i], clusters[best_i + 1]
            clusters[best_i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
            clusters.pop(best_i + 1)

    # Step 3: If slightly fewer clusters than chars (one touching pair like 'to' or 'ri'),
    # split widest cluster ONLY at a clear vertical ink valley.
    if len(clusters) < n and n - len(clusters) <= max(2, n // 3):
        col_ink = (mask > 0).sum(axis=0)
        while len(clusters) < n:
            # Pick widest cluster
            idx = max(range(len(clusters)), key=lambda i: clusters[i][2] - clusters[i][0])
            x0, y0, x1, y1 = clusters[idx]
            cw = x1 - x0
            if cw < 8:
                return None
            # Search middle 50% for a clean ink valley
            s0 = x0 + max(2, int(cw * 0.25))
            s1 = x1 - max(2, int(cw * 0.25))
            if s1 <= s0:
                return None
            seg = col_ink[s0:s1]
            peak = int(col_ink[x0:x1].max()) if x1 > x0 else 1
            v_pos = int(np.argmin(seg))
            if int(seg[v_pos]) > max(1, int(peak * 0.22)):
                return None
            split_x = s0 + v_pos
            # Tighten vertical bounds of left and right halves
            def tighten(lx0, lx1):
                sub = mask[y0:y1, lx0:lx1]
                ys = np.where(sub.any(axis=1))[0]
                if not len(ys):
                    return [lx0, y0, lx1, y1]
                return [lx0, y0 + int(ys[0]), lx1, y0 + int(ys[-1]) + 1]
            left_b = tighten(x0, split_x)
            right_b = tighten(split_x, x1)
            clusters[idx:idx + 1] = [left_b, right_b]

    if len(clusters) != n:
        return None

    # Estimate clean background color from crop border so thick strokes stay 100% opaque
    border = np.vstack([orig_rgb[0], orig_rgb[-1], orig_rgb[:, 0], orig_rgb[:, -1]])
    bg_spread = float(np.ptp(np.percentile(border, [10, 90], axis=0), axis=0).max())
    bg_rgb = np.median(border, axis=0).astype(np.float32) if bg_spread < 36.0 else None

    # Validate clusters and build RGBA cutouts
    glyphs = []
    for ch, (x0, y0, x1, y1) in zip(chars, clusters):
        px0 = max(0, x0 - 1); py0 = max(0, y0 - 1)
        px1 = min(w, x1 + 1); py1 = min(h, y1 + 1)
        rgba = _extract_rgba_glyph(orig_rgb, combined, px0, py0, px1, py1, bg_rgb=bg_rgb)
        if rgba is None:
            return None
        glyphs.append({
            'char': ch,
            'rgba': rgba,
            'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1,
            'w': x1 - x0, 'h': y1 - y0,
        })

    # Sanity check: repeated identical chars should have comparable widths
    by_ch = {}
    for g in glyphs:
        by_ch.setdefault(g['char'], []).append(g['w'])
    for ch, ws in by_ch.items():
        if len(ws) >= 2 and max(ws) > max(4, min(ws) * 2.1):
            return None

    gaps = [clusters[i + 1][0] - clusters[i][2] for i in range(len(clusters) - 1)]
    pos_gaps = [g for g in gaps if g >= -2]
    med_gap = float(np.median(pos_gaps)) if pos_gaps else max(1.0, h * 0.06)
    # Estimate common baseline (median y1 of non-descender letters)
    descenders = set('gjpqyQ,;()')
    base_ys = [g['y1'] for g in glyphs if g['char'] not in descenders] or [g['y1'] for g in glyphs]
    baseline_y = float(np.median(base_ys))
    med_h = float(np.median([g['h'] for g in glyphs]))
    return glyphs, med_gap, clusters[0][0], baseline_y, med_h


def _render_synth_glyph(ch, family, target_h, color_rgb, baseline_y, stroke_blur=0.4):
    """Synthesize a single newly-inserted character matched to the original cutouts' scale and ink."""
    from engine import fontpath
    try:
        fpath = fontpath(family)
    except Exception:
        fpath = fontpath('微软雅黑')
    # Measure at 96px reference to map exact cap/glyph height to target_h
    ref = ImageFont.truetype(fpath, 96)
    lb = ref.getbbox('H' if ch.isascii() else '永', anchor='ls')
    ref_h = max(10, lb[3] - lb[1])
    px_size = max(8, int(round(96.0 * target_h / ref_h)))
    f = ImageFont.truetype(fpath, px_size)
    x0, y0, x1, y1 = f.getbbox(ch, anchor='ls')
    if x1 <= x0 or y1 <= y0:
        return None
    pad = 2
    cw = (x1 - x0) + pad * 2
    ch_h = (y1 - y0) + pad * 2
    im = Image.new('RGBA', (cw, ch_h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.text((pad - x0, pad - y0), ch, fill=(int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2]), 255), font=f, anchor='ls')
    if stroke_blur > 0.15:
        im = im.filter(ImageFilter.GaussianBlur(radius=min(0.8, stroke_blur)))
    rgba = np.array(im)
    # baseline_y from segment_glyphs is the ink bottom of non-descender chars.
    desc_shift = max(0, y1) if ch in 'gjpqyQ,;()' else 0
    top_y = int(round(baseline_y - (y1 - y0) - pad + desc_shift))
    return {'char': ch, 'rgba': rgba, 'y0': top_y, 'w': cw - pad * 2, 'h': ch_h - pad * 2}


def compose_cutout(orig_rgb, patch_png, old_text, new_text, family, color_int):
    """If old_text and new_text share characters and orig_rgb segments cleanly, preserve
    original glyph cutouts for every kept/cloned char and blend only newly inserted chars.
    Returns composited PNG bytes, or None if standard typesetting should be used."""
    old_clean = old_text.strip()
    new_clean = new_text.strip()
    if not old_clean or not new_clean or '\n' in old_clean or '\n' in new_clean:
        return None
    old_chars = [c for c in old_clean if not c.isspace()]
    new_chars = [c for c in new_clean if not c.isspace()]
    if not old_chars or not new_chars:
        return None

    # Only activate when at least half of the new characters come from the original word
    # (e.g. deleting a letter from 'Proton' -> 'Protn', reordering, or adding 1-2 letters).
    matcher = difflib.SequenceMatcher(None, old_chars, new_chars)
    matched_new = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for k in range(i2 - i1):
                matched_new[j1 + k] = i1 + k
    shared_ratio = len(matched_new) / max(1, len(new_chars))
    if len(old_chars) < 3 or len(matched_new) < 2 or shared_ratio < 0.45:
        return None

    seg = segment_glyphs(orig_rgb, old_clean)
    if seg is None:
        return None
    orig_glyphs, med_gap, word_left, baseline_y, med_h = seg

    # Lookup map for cloning already-seen original characters when user duplicates a letter
    clone_bank = {}
    for g in orig_glyphs:
        clone_bank.setdefault(g['char'], g)

    # Sample true ink color from the original cutouts (more accurate than OCR average)
    ink_pixels = np.vstack([g['rgba'][g['rgba'][:, :, 3] > 180, :3] for g in orig_glyphs if np.any(g['rgba'][:, :, 3] > 180)])
    if len(ink_pixels):
        color_rgb = np.median(ink_pixels, axis=0)
    else:
        color_rgb = np.array([(color_int >> 16) & 255, (color_int >> 8) & 255, color_int & 255], dtype=float)

    # Estimate typical cap/body height for any newly synthesized glyph
    cap_hs = [g['h'] for g in orig_glyphs if g['char'].isupper() or not g['char'].isascii()]
    ref_target_h = float(np.median(cap_hs)) if cap_hs else med_h * 1.25

    # Build ordered sequence of pieces (glyph dicts or space width)
    pieces = []
    non_space_idx = 0
    space_w = max(4.0, med_h * 0.45)
    for ch in new_clean:
        if ch.isspace():
            pieces.append(('space', space_w))
            continue
        if non_space_idx in matched_new:
            pieces.append(('glyph', orig_glyphs[matched_new[non_space_idx]]))
        elif ch in clone_bank:
            pieces.append(('glyph', clone_bank[ch]))
        else:
            synth = _render_synth_glyph(ch, family, ref_target_h, color_rgb, baseline_y)
            if synth is None:
                return None
            pieces.append(('glyph', synth))
        non_space_idx += 1

    # Load repaired background patch at orig_rgb resolution
    h_out, w_out = orig_rgb.shape[:2]
    bg = Image.open(io.BytesIO(patch_png)).convert('RGBA')
    if bg.size != (w_out, h_out):
        bg = bg.resize((w_out, h_out), Image.Resampling.LANCZOS)

    # On a regular Han grid use the original character cells. A synthesized
    # glyph already includes its side bearings, so adding the measured ink
    # gap again would shift every following character farther to the right.
    if (len(new_clean)<=len(old_clean) and
            all('一'<=c<='鿿' for c in old_clean+new_clean)):
        centers=np.array([(g['x0']+g['x1'])/2 for g in orig_glyphs])
        pitch=float(np.median(np.diff(centers)))
        if .78*med_h<pitch<1.42*med_h and np.max(abs(np.diff(centers)-pitch))<.16*pitch:
            for idx,(_,item) in enumerate(pieces):
                glyph=Image.fromarray(item['rgba'])
                if 'x0' in item:
                    dx=round(item['x0']-1+centers[idx]-(item['x0']+item['x1'])/2)
                    dy=item['y0']-1
                else:
                    dx=round(centers[idx]-glyph.width/2)
                    dy=item['y0']
                bg.alpha_composite(glyph,(dx,dy))
            out_buf=io.BytesIO()
            bg.convert('RGB').save(out_buf,format='PNG')
            return out_buf.getvalue()

    # Compute horizontal placement with original kerning/gaps
    total_w = 0.0
    prev_was_glyph = False
    for kind, item in pieces:
        if kind == 'space':
            total_w += item
            prev_was_glyph = False
        else:
            if prev_was_glyph:
                total_w += med_gap
            total_w += item['w']
            prev_was_glyph = True

    avail_w = max(8.0, w_out - max(2.0, word_left) - 2.0)
    scale = 1.0
    gap = med_gap
    if total_w > avail_w:
        # First gently tighten gap, then scale uniformly if still wider
        gap = max(1.0, med_gap * 0.55)
        total_w2 = sum(it if k == 'space' else it['w'] for k, it in pieces) + gap * max(0, sum(1 for k, _ in pieces if k == 'glyph') - 1)
        if total_w2 > avail_w:
            scale = max(0.72, avail_w / max(1.0, total_w2))

    # Composite each glyph cleanly onto the repaired background
    cur_x = float(max(1, word_left))
    prev_was_glyph = False
    for kind, item in pieces:
        if kind == 'space':
            cur_x += item * scale
            prev_was_glyph = False
            continue
        if prev_was_glyph:
            cur_x += gap * scale
        rgba = item['rgba']
        gim = Image.fromarray(rgba, mode='RGBA')
        gw, gh = gim.size
        if abs(scale - 1.0) > 0.01:
            nw = max(1, int(round(gw * scale)))
            nh = max(1, int(round(gh * scale)))
            gim = gim.resize((nw, nh), Image.Resampling.LANCZOS)
            dy = int(round(baseline_y - (baseline_y - item['y0']) * scale))
        else:
            dy = int(round(item['y0']))
        dx = int(round(cur_x)) - 1
        bg.alpha_composite(gim, (max(0, min(w_out - 1, dx)), max(0, min(h_out - 1, dy))))
        cur_x += item['w'] * scale
        prev_was_glyph = True

    out_buf = io.BytesIO()
    bg.convert('RGB').save(out_buf, format='PNG')
    return out_buf.getvalue()
