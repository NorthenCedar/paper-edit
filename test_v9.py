"""v0.9 regression & visual verification: complex background, tilted text, and handwriting."""
import io, math
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf
from engine import *
import document_ops as ops
import visual_search as vs

def make_textured_canvas(w, h, seed=42):
    rng = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    # Warm sunlit gradient + fine weave + realistic camera/paper grain
    r = 212 - 28 * (x / w) + 12 * np.sin(y / 5.5 + x / 60) + 7 * np.cos((x + 2 * y) / 38)
    g = 204 - 16 * (y / h) + 10 * np.sin(y / 6.0 - x / 52) + 6 * np.cos((x - y) / 42)
    b = 186 + 22 * (x / w) + 9 * np.cos(y / 5.0 + x / 48)
    grain = cv2.GaussianBlur(rng.normal(0, 4.5, (h, w)).astype(np.float32), (3, 3), 0.6)
    img = np.stack([r + grain, g + grain, b + grain], axis=2)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)

def draw_rotated_text(base_arr, text, font_name, font_size, center, angle_deg, color_hex):
    """Draw rotated text onto RGB numpy array (angle_deg > 0 slopes downward to the right)."""
    h, w = base_arr.shape[:2]
    f = ImageFont.truetype(fontpath(font_name), font_size)
    l, t, r, b = f.getbbox(text)
    tw, th = r - l + 24, b - t + 24
    layer = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((12 - l, 12 - t), text, fill=color_hex, font=f)
    # PIL rotate is CCW for positive degrees, so pass -angle_deg for clockwise (Y-down +dy).
    rot = layer.rotate(-angle_deg, resample=Image.BICUBIC, expand=True)
    out = Image.fromarray(base_arr).convert('RGBA')
    ox = int(round(center[0] - rot.width / 2))
    oy = int(round(center[1] - rot.height / 2))
    out.alpha_composite(rot, (ox, oy))
    return np.array(out.convert('RGB'))

# --- Case 1: Tilted Chinese text on grainy textured background (+12 deg & -11 deg) ---
clean1 = make_textured_canvas(960, 540, seed=7)
img1 = draw_rotated_text(clean1, '湖畔漫步指南', '微软雅黑 粗体', 46, (480, 175), -12.0, '#1e3a34')
img1 = draw_rotated_text(img1, '夏日风物记', '宋体', 44, (480, 385), 11.0, '#2a2420')
buf = io.BytesIO(); Image.fromarray(img1).save(buf, format='PNG')
d1 = pdf.open(); p1 = d1.new_page(width=960, height=540)
p1.insert_image(p1.rect, stream=buf.getvalue())

blocks1 = recognize(*render(p1, 1.5), p1.rect)
print('Case 1 detected:', [(b.text, b.angle, b.family, round(b.size, 1), round(b.score, 2)) for b in blocks1])
top_b = next(b for b in blocks1 if '湖畔' in b.text)
bot_b = next(b for b in blocks1 if '夏日' in b.text)
assert -15.5 <= top_b.angle <= -8.5, f'Expected ~-12 deg, got {top_b.angle}'
assert 7.5 <= bot_b.angle <= 14.5, f'Expected ~+11 deg, got {bot_b.angle}'
assert len(top_b.quad) == 4 and len(bot_b.quad) == 4

# Replace both tilted lines and verify selectable text + visual orientation
rep1, rep2 = {}, {}
edit(d1, 0, top_b, '山间漫步指南', top_b.family, top_b.size, top_b.color, '智能排版', '智能修复', report=rep1)
edit(d1, 0, bot_b, '秋日风物记', bot_b.family, bot_b.size, bot_b.color, '智能排版', '智能修复', report=rep2)
print('Case 1 reports:', rep1, rep2)
txt_out = p1.get_text()
assert '山间漫步指南' in txt_out and '秋日风物记' in txt_out
# Verify rotated PDF text actually has tilted dir vector!
dirs = [l['dir'] for blk in p1.get_text('dict')['blocks'] for l in blk.get('lines', [])]
print('Case 1 PDF line dirs:', dirs)
assert any(d[1] < -0.14 for d in dirs), 'Expected upward-tilted replacement line (~-12 deg)'
assert any(d[1] > 0.14 for d in dirs), 'Expected downward-tilted replacement line (~+11 deg)'

after1 = render(p1, 1)[0]
Image.fromarray(np.vstack([img1, after1])).save('tmp/v9_tilted.png')

# --- Case 1b: Sub-word search & replace on tilted line ---
d1b = pdf.open(); p1b = d1b.new_page(width=960, height=540)
p1b.insert_image(p1b.rect, stream=buf.getvalue())
raw1b = d1b.tobytes()
vis1b = vs.filter_lines(p1b, blocks1)
hits1b = ops.locate(p1b, '湖畔', False, vis1b)
assert len(hits1b) == 1, f'Expected 1 tilted hit, got {len(hits1b)}'
raw1b_after = ops.replace_hits(raw1b, hits1b, '林间', {0: vis1b})
with pdf.open(stream=raw1b_after, filetype='pdf') as chk:
    assert '林间' in chk[0].get_text()
    Image.fromarray(render(chk[0], 1)[0][70:280, 200:760]).save('tmp/v9_tilted_subword.png')
print('Case 1b tilted sub-word replace OK')

# --- Case 2: Complex photo/grain background erasure accuracy ---
clean2 = make_textured_canvas(900, 320, seed=19)
# Add a bright-to-dark diagonal split (like a photo scene)
yy, xx = np.mgrid[0:320, 0:900]
shade = np.clip((xx - 450) / 140.0, -1, 1) * 45
clean2 = np.clip(clean2.astype(np.float32) - shade[:, :, None], 0, 255).astype(np.uint8)
img2 = clean2.copy()
pil2 = Image.fromarray(img2)
ImageDraw.Draw(pil2).text((130, 122), '穿过芦苇荡的小桥', fill='#1a2e2b', font=ImageFont.truetype(fontpath('微软雅黑 粗体'), 54))
img2 = np.array(pil2)
buf2 = io.BytesIO(); Image.fromarray(img2).save(buf2, format='PNG')
d2 = pdf.open(); p2 = d2.new_page(width=900, height=320)
p2.insert_image(p2.rect, stream=buf2.getvalue())
b2 = recognize(*render(p2, 1.5), p2.rect)[0]
print('Case 2 detected:', b2.text, b2.family, hex(b2.color), round(b2.score, 2))
assert '芦苇' in b2.text
edit(d2, 0, b2, '', b2.family, b2.size, b2.color, '智能排版', '智能修复')
erased2 = render(p2, 1)[0]
r2 = b2.box
err2 = np.abs(erased2.astype(float) - clean2)[int(r2.y0):int(r2.y1), int(r2.x0):int(r2.x1)].mean()
print(f'Case 2 complex-bg mean RGB error: {err2:.2f}')
assert err2 < 10.5, f'Complex background error too high: {err2}'
Image.fromarray(np.vstack([img2, erased2, clean2])).save('tmp/v9_complex_bg.png')

# --- Case 3: Handwritten / calligraphy style & faint low-contrast box-select OCR ---
clean3 = make_textured_canvas(820, 300, seed=99)
# Draw light notebook horizontal rules
for yline in range(60, 280, 44):
    clean3[yline:yline+2, :, :] = np.clip(clean3[yline:yline+2, :, :].astype(int) - 18, 0, 255).astype(np.uint8)
pil3 = Image.fromarray(clean3)
hand_font = '华文行楷' if '华文行楷' in FONTS else '楷体'
en_hand = 'Segoe Print' if 'Segoe Print' in FONTS else 'Arial'
# Faint pencil-like ink color on textured lined notebook paper
ImageDraw.Draw(pil3).text((120, 74), '手写笔记样例', fill='#6d7470', font=ImageFont.truetype(fontpath(hand_font), 48))
ImageDraw.Draw(pil3).text((120, 174), 'Morning Note', fill='#5d6468', font=ImageFont.truetype(fontpath(en_hand), 38))
img3 = np.array(pil3)
buf3 = io.BytesIO(); Image.fromarray(img3).save(buf3, format='PNG')
d3 = pdf.open(); p3 = d3.new_page(width=820, height=300)
p3.insert_image(p3.rect, stream=buf3.getvalue())

area_cn = pdf.Rect(110, 66, 440, 134)
area_en = pdf.Rect(110, 166, 440, 232)
res_cn = recognize(*render(p3, 2, area_cn), area_cn, focused=True)
res_en = recognize(*render(p3, 2, area_en), area_en, focused=True)
print('Case 3 CN handwriting:', [(b.text, b.family, hex(b.color), round(b.score, 2)) for b in res_cn])
print('Case 3 EN handwriting:', [(b.text, b.family, hex(b.color), round(b.score, 2)) for b in res_en])
assert res_cn and ('手写' in res_cn[0].text or '笔记' in res_cn[0].text), f'CN handwriting missed: {res_cn}'
assert res_en and ('Morning' in res_en[0].text or 'Note' in res_en[0].text), f'EN handwriting missed: {res_en}'
if '华文行楷' in FONTS:
    assert res_cn[0].family in ('华文行楷', '楷体', '华文楷体', '方正舒体'), f'Expected calligraphic font, got {res_cn[0].family}'
if 'Segoe Print' in FONTS:
    assert res_en[0].family in ('Segoe Print', 'Ink Free', 'Segoe Script', 'Bradley Hand'), f'Expected script font, got {res_en[0].family}'

edit(d3, 0, res_cn[0], '手写批注样例', res_cn[0].family, res_cn[0].size, res_cn[0].color, '智能排版', '智能修复')
edit(d3, 0, res_en[0], 'Evening Note', res_en[0].family, res_en[0].size, res_en[0].color, '智能排版', '智能修复')
after3 = render(p3, 1)[0]
Image.fromarray(np.vstack([img3, after3])).save('tmp/v9_handwriting.png')

print('ALL V0.9 TESTS PASSED!')
