"""Local stamp/signature library (with white-background removal) and recent-files list."""
import io, json, re, time
from pathlib import Path
import numpy as np
import cv2
from PIL import Image, ImageOps

def extract_stamp(path):
    """Load an image or photographed signature/seal and convert bright paper background to transparent alpha."""
    with Image.open(path) as im:
        if im.width * im.height > 40000000:
            raise ValueError('图片过大，请先缩小后再导入。')
        im = ImageOps.exif_transpose(im)
        has_alpha = 'A' in im.getbands()
        if has_alpha:
            rgba = im.convert('RGBA')
            arr = np.array(rgba)
            # If already meaningfully transparent, preserve original alpha directly.
            if np.mean(arr[:, :, 3] < 245) > 0.05:
                out = _trim_alpha(rgba)
                buf = io.BytesIO(); out.save(buf, format='PNG')
                return buf.getvalue(), out.width, out.height
        rgb = np.array(im.convert('RGB'))
    h, w = rgb.shape[:2]
    # Estimate paper tone from outer border pixels in Lab space.
    edge = np.vstack([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    paper_rgb = np.median(edge, axis=0).astype(np.uint8)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    paper_lab = cv2.cvtColor(paper_rgb.reshape(1, 1, 3), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
    # Distance from paper color + luminance darkness (handles shadows on paper cleanly).
    k = max(11, min(81, int(min(h, w) * 0.28) | 1))
    local_bg = cv2.morphologyEx(rgb, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    local_lab = cv2.cvtColor(local_bg, cv2.COLOR_RGB2LAB).astype(np.float32)
    d_local = np.linalg.norm(lab - local_lab, axis=2)
    d_global = np.linalg.norm(lab - paper_lab, axis=2)
    score = np.maximum(d_local * 1.15, d_global * 0.72)
    hi = float(np.percentile(score, 98.5))
    if hi < 12.0:
        raise ValueError('未检测到清晰的签名或印章笔画。')
    lo_t = max(8.0, min(28.0, hi * 0.22))
    hi_t = max(lo_t + 10.0, min(68.0, hi * 0.58))
    alpha = np.clip((score - lo_t) / (hi_t - lo_t), 0.0, 1.0)
    # Suppress tiny specks while keeping smooth antialiased edges.
    binary = (alpha > 0.18).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    if n > 2:
        min_area = max(3, int(min(h, w) * 0.008))
        keep = np.zeros(n, dtype=bool)
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= min_area:
                keep[i] = True
        alpha = np.where(keep[labels], alpha, 0.0)
    alpha_u8 = np.clip(np.rint(alpha * 255.0), 0, 255).astype(np.uint8)
    rgba_arr = np.dstack([rgb, alpha_u8])
    out = _trim_alpha(Image.fromarray(rgba_arr, 'RGBA'))
    buf = io.BytesIO(); out.save(buf, format='PNG')
    return buf.getvalue(), out.width, out.height

def _trim_alpha(rgba):
    arr = np.array(rgba)
    ys, xs = np.where(arr[:, :, 3] > 12)
    if not len(xs):
        return rgba
    pad = 4
    y0 = max(0, int(ys.min()) - pad); y1 = min(arr.shape[0], int(ys.max()) + pad + 1)
    x0 = max(0, int(xs.min()) - pad); x1 = min(arr.shape[1], int(xs.max()) + pad + 1)
    return rgba.crop((x0, y0, x1, y1))

def stamps_dir(base):
    d = Path(base) / 'stamps'
    d.mkdir(parents=True, exist_ok=True)
    return d

def list_stamps(base):
    d = stamps_dir(base)
    return sorted(d.glob('*.png'), key=lambda p: p.stat().st_mtime, reverse=True)

def save_stamp(base, name, png_bytes):
    clean = re.sub(r'[\\/:*?"<>|]+', '_', (name or '').strip())[:36] or f'图章_{int(time.time())}'
    dest = stamps_dir(base) / f'{clean}.png'
    dest.write_bytes(png_bytes)
    return dest

def delete_stamp(path):
    p = Path(path)
    if p.is_file():
        p.unlink()

def recent_path(base):
    return Path(base) / 'recent.json'

def load_recent(base, limit=8):
    p = recent_path(base)
    if not p.is_file():
        return []
    try:
        items = json.loads(p.read_text(encoding='utf8'))
        return [s for s in items if isinstance(s, str) and Path(s).is_file()][:limit]
    except Exception:
        return []

def record_recent(base, file_path, limit=8):
    try:
        resolved = str(Path(file_path).resolve())
        items = [s for s in load_recent(base, limit=limit * 2) if s.lower() != resolved.lower()]
        items.insert(0, resolved)
        recent_path(base).write_text(json.dumps(items[:limit], ensure_ascii=False, indent=2), encoding='utf8')
    except Exception:
        pass
