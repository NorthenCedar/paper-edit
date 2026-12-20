"""Optical scan/photo text compositing so replaced OCR text matches original blur & paper grain."""
import io, math
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

def estimate_blur_sigma(crop):
    """Estimate optical softness (Gaussian blur sigma in patch pixels) of original text strokes."""
    if crop is None or min(crop.shape[:2]) < 12:
        return 0.55
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.hypot(gx, gy)
    peak = float(np.percentile(grad, 99.5))
    lap = float(np.percentile(np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3)), 99.5))
    if peak < 1e-3:
        return 0.6
    # Crisp digital renders have lap/grad ~ 1.4-2.2; scanned/photo text has ~ 0.6-1.2.
    ratio = lap / peak
    sigma = float(np.clip(1.35 - 0.55 * ratio, 0.35, 1.35))
    return sigma

def composite_text(patch_png, orig_crop, box, rows, family, size, color, leading, top, align,
                   ink_offset=0., angle=0., quad=(), styles=(), latin=None):
    """Render replacement text into the restored patch PNG with matched blur, grain, and blend."""
    from engine import font, fontpath
    bg = np.array(Image.open(io.BytesIO(patch_png)).convert('RGB'))
    h_px, w_px = bg.shape[:2]
    if w_px < 4 or h_px < 4 or not rows:
        return patch_png
    sx = w_px / max(1e-3, box.width)
    sy = h_px / max(1e-3, box.height)
    scale = (sx + sy) * 0.5
    tilted = abs(angle) >= 1.8 and len(quad) == 4
    rot_w = box.width
    if tilted:
        tl, tr, br, bl = quad
        rot_w = max(2.0, (math.hypot(tr[0] - tl[0], tr[1] - tl[1]) + math.hypot(br[0] - bl[0], br[1] - bl[1])) * 0.5)

    # Render supersampled text layer (2x) for crisp sub-pixel rotation & antialiasing.
    ss = 2
    lw, lh = max(8, w_px * ss), max(8, h_px * ss)
    layer = Image.new('RGBA', (lw, lh), (0, 0, 0, 0))
    px_size = max(6, round(size * scale * ss))
    f_reg = ImageFont.truetype(fontpath(family), px_size)
    ink_rgb = ((color >> 16) & 255, (color >> 8) & 255, color & 255)

    def draw_lines_on(target_img, origin_x, origin_y, span_w):
        draw = ImageDraw.Draw(target_img)
        for i, line in enumerate(rows):
            if not line.strip():
                continue
            length = font(family).text_length(line, fontsize=size)
            shift = 0.0
            if align != 'left':
                space = max(0.0, span_w - length)
                shift = space * 0.5 if align == 'center' else space
            else:
                shift = max(0.0, min(ink_offset, max(0.0, span_w - length)))
            lx = origin_x + shift * scale * ss
            ly = origin_y + i * size * leading * scale * ss
            if latin:
                _, _, aspect = latin
                if aspect < 0.99:
                    tmp = Image.new('RGBA', (max(8, int(length * scale * ss) + 20), max(8, px_size * 2)), (0, 0, 0, 0))
                    ImageDraw.Draw(tmp).text((0, px_size), line, fill=(*ink_rgb, 255), font=f_reg, anchor='ls')
                    tmp = tmp.resize((max(1, round(tmp.width * aspect)), tmp.height), Image.BICUBIC)
                    target_img.alpha_composite(tmp, (int(round(lx)), int(round(ly - px_size))))
                    continue
            draw.text((lx, ly), line, fill=(*ink_rgb, 255), font=f_reg, anchor='ls')

    if tilted:
        tl = quad[0]
        # Draw upright in a temp canvas, then affine-warp onto the rotated quad anchor.
        pad = max(16, px_size)
        uw = max(16, int(round(rot_w * scale * ss)) + pad * 2)
        uh = max(16, int(round(max(box.height, size * leading * len(rows) + size) * scale * ss)) + pad * 2)
        upright = Image.new('RGBA', (uw, uh), (0, 0, 0, 0))
        draw_lines_on(upright, pad, pad + top * scale * ss, rot_w)
        rad = math.radians(angle)
        ux, uy = math.cos(rad), math.sin(rad)
        vx, vy = -uy, ux
        # Map upright (pad, pad) -> tl in ss-pixel patch coords
        tx = (tl[0] - box.x0) * sx * ss
        ty = (tl[1] - box.y0) * sy * ss
        M = np.array([
            [ux, vx, tx - pad * ux - pad * vx],
            [uy, vy, ty - pad * uy - pad * vy],
        ], dtype=np.float32)
        up_arr = np.array(upright)
        warped = cv2.warpAffine(up_arr, M, (lw, lh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        layer_arr = cv2.resize(warped, (w_px, h_px), interpolation=cv2.INTER_AREA)
    else:
        draw_lines_on(layer, 0.0, top * scale * ss, box.width)
        layer_arr = np.array(layer.resize((w_px, h_px), Image.LANCZOS))

    # Apply matched optical blur (PSF) to text alpha & color so edges match scan/photo softness.
    sigma = estimate_blur_sigma(orig_crop)
    alpha = layer_arr[:, :, 3].astype(np.float32) / 255.0
    if sigma > 0.3:
        k = max(3, int(round(sigma * 3.2)) | 1)
        alpha = cv2.GaussianBlur(alpha, (k, k), sigma)
    # Match paper ink absorption (subtle multiply on light backgrounds; direct blend on dark backgrounds).
    bg_f = bg.astype(np.float32)
    ink_f = np.array(ink_rgb, dtype=np.float32).reshape(1, 1, 3)
    bg_luma = float(np.median(0.299 * bg_f[:, :, 0] + 0.587 * bg_f[:, :, 1] + 0.114 * bg_f[:, :, 2]))
    ink_luma = 0.299 * ink_rgb[0] + 0.587 * ink_rgb[1] + 0.114 * ink_rgb[2]
    if bg_luma > ink_luma + 35:
        # Realistic ink-on-paper multiply blend keeps paper fiber modulation inside strokes!
        mult = (bg_f * ink_f) / 255.0
        target_col = 0.55 * ink_f + 0.45 * mult
    else:
        target_col = ink_f
    # Preserve slight high-frequency paper grain through ink strokes.
    bg_y = 0.299 * bg_f[:, :, 0] + 0.587 * bg_f[:, :, 1] + 0.114 * bg_f[:, :, 2]
    grain = (bg_y - cv2.GaussianBlur(bg_y, (5, 5), 1.0)) * 0.35
    a3 = np.clip(alpha * 0.96, 0.0, 1.0)[:, :, None]
    out = bg_f * (1.0 - a3) + (target_col + grain[:, :, None]) * a3
    out_u8 = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode('.png', out_u8[:, :, ::-1])
    return enc.tobytes() if ok else patch_png
