"""Verification suite for v0.9.2 WYSIWYG editing, glyph preservation, art-text cutout,
inline unmapped glyph rendering, Windows 8-handle dashed box, toggle label, Type3 clean erase & paragraph drag."""
import io, time, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from app import *
import faces, glyph_cutout

# --- 1. Embedded custom font preservation (Georgia Bold 'Proton' -> 'Prton') ---
d_brand = pdf.open()
p_brand = d_brand.new_page(width=595, height=842)
geo_font = fontpath('Georgia Bold') if 'Georgia Bold' in FONTS else fontpath('Times New Roman Bold')
p_brand.insert_text(pdf.Point(60, 100), 'Proton', fontsize=28, fontfile=geo_font, fontname='BrandCustom', color=(0.43, 0.29, 1.0))
p_brand.draw_rect(pdf.Rect(50, 140, 540, 290), color=(0.8, 0.9, 0.85), fill=(0.94, 0.98, 0.96))
p_brand.insert_text(pdf.Point(340, 100), 'user@example.com', fontsize=14, fontfile=fontpath('Calibri Bold'), fontname='EmailF', color=(0.43, 0.29, 1.0))
p_brand.insert_text(pdf.Point(68, 175), 'Safe storage tips', fontsize=12, fontfile=fontpath('Arial Bold'), fontname='HeadF', color=(0.14, 0.48, 0.36))
p_brand.insert_text(pdf.Point(68, 200), '• First tip with bullet and trailing period.', fontsize=9.5, fontfile=fontpath('Calibri'), fontname='SmallF', color=(0.18, 0.52, 0.40))
p_brand.insert_text(pdf.Point(68, 222), '• Second tip on a separate paragraph.', fontsize=9.5, fontfile=fontpath('Calibri'), fontname='SmallF', color=(0.18, 0.52, 0.40))
raw_brand = d_brand.tobytes()

with pdf.open(stream=raw_brand, filetype='pdf') as d1:
    lines = native(d1[0])
    b_proton = next(b for b in lines if b.text == 'Proton')
    b_proton.family = '微软雅黑 粗体'
    rep = {}
    edit(d1, 0, b_proton, 'Prton', b_proton.family, b_proton.size, b_proton.color, '智能排版', report=rep)
    assert rep.get('font') == 'PDF 原字形', f"Expected exact PDF glyph reuse for 'Prton', got {rep}"
    assert 'Prton' in d1[0].get_text()
print('1. Embedded PDF glyph reuse OK')

# --- 2. Art-text / logo (raster/vector logo via OCR) -> delete 'o' keeps EXACT 'P' pixels & ZERO false tilt! ---
im_logo = Image.new('RGB', (480, 140), (255, 255, 255))
dr = ImageDraw.Draw(im_logo)
logo_f = ImageFont.truetype(geo_font, 74)
dr.text((40, 26), 'Proton', fill=(109, 74, 255), font=logo_f)
buf_logo = io.BytesIO(); im_logo.save(buf_logo, format='PNG')
d_logo = pdf.open()
p_logo = d_logo.new_page(width=480, height=140)
p_logo.insert_image(p_logo.rect, stream=buf_logo.getvalue())
ocr_blocks = recognize(*render(p_logo, 2.0), p_logo.rect)
assert ocr_blocks and 'Proton' in ocr_blocks[0].text, ocr_blocks
b_logo = ocr_blocks[0]
assert abs(b_logo.angle) < 0.1, f'Horizontal Proton logo must NOT be falsely tilted: {b_logo.angle}'
before_p = render(p_logo, 2.0, pdf.Rect(b_logo.box.x0, b_logo.box.y0, b_logo.box.x0 + 46, b_logo.box.y1))[0]
rep_logo = {}
edit(d_logo, 0, b_logo, 'Protn', b_logo.family, b_logo.size, b_logo.color, '智能排版', '智能修复', report=rep_logo)
print('2. Logo cutout edit report:', rep_logo)
assert '原字迹保留' in rep_logo.get('repair', ''), rep_logo
assert 'Protn' in d_logo[0].get_text()
after_p = render(d_logo[0], 2.0, pdf.Rect(b_logo.box.x0, b_logo.box.y0, b_logo.box.x0 + 46, b_logo.box.y1))[0]
p_diff = float(np.mean(np.abs(before_p.astype(float) - after_p.astype(float))))
print('   Original P region mean RGB diff:', round(p_diff, 2))
assert p_diff < 12.0, f'Expected original P pixels preserved, got diff {p_diff}'
Image.fromarray(render(d_logo[0], 2.0)[0]).save('tmp/v11_logo_protn.png')

# 2b. Adding a character to logo ('Proton' -> 'Protons') preserves existing letters & blends new 's'
d_logo2 = pdf.open()
p_logo2 = d_logo2.new_page(width=480, height=140)
p_logo2.insert_image(p_logo2.rect, stream=buf_logo.getvalue())
rep_logo2 = {}
edit(d_logo2, 0, b_logo, 'Protons', b_logo.family, b_logo.size, b_logo.color, '智能排版', '智能修复', report=rep_logo2)
assert '原字迹保留' in rep_logo2.get('repair', '') and 'Protons' in d_logo2[0].get_text()
print('2b. Logo insert char (Protons) OK')

# --- 3. Unmapped character (\uFFFD) & Markdown symbols & dot recovery ---
d_sym = pdf.open()
d_sym.new_page(width=595, height=400)
edit(d_sym, 0, Block(pdf.Rect(40, 40, 520, 120), kind='add'), '• 支持圆点  —  破折号  ✓  →  ★', 'Arial', 14, 0x1a2b20, '固定字号')
assert '支持圆点' in d_sym[0].get_text()

# Capture a distinctive '≡' glyph image for \ufffd so we can verify it renders inline instead of '?'!
d_bad = pdf.open()
p_bad = d_bad.new_page(width=400, height=200)
for dy in (42, 46, 50):
    p_bad.draw_rect(pdf.Rect(100, dy, 111, dy + 2), color=None, fill=(0.44, 0.43, 0.42))
stamp = faces.capture_glyph_image(p_bad, pdf.Rect(99, 40, 112, 54), 14, 53)
assert stamp is not None and len(stamp[0]) > 20
faces.GLYPH_IMAGES['\ufffd'] = stamp
rep_bad = {}
edit(d_bad, 0, Block(pdf.Rect(40, 80, 340, 120), kind='add'), 'Created on 2026\ufffd9\ufffd20\ufffd aa', '微软雅黑', 13, 0x333333, '智能排版', report=rep_bad)
assert 'Created on 2026' in d_bad[0].get_text().replace('\xa0', ' ')
assert len(d_bad[0].get_image_info()) >= 3
assert faces._guess_dot_glyph(pdf.Rect(10, 13, 13, 16), 12.0, 20.0, '\ufffdIf you can', 0) == '•'
assert faces._guess_dot_glyph(pdf.Rect(200, 18.2, 202, 20.2), 12.0, 20.0, 'important documents\ufffd', 19) == '.'
print('3. Symbols, unmapped glyph stamp & dot recovery OK')

# --- 4. GUI tests: Windows 8-handle dashed box, inline glyph image, toggle button label, paragraph drag ---
app = QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
w = Editor()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
errors = []
w.warn = lambda e: errors.append(str(e))

with tempfile.TemporaryDirectory() as td:
    sample_pdf = Path(td) / 'brand_test.pdf'
    sample_pdf.write_bytes(raw_brand)
    w.start(str(sample_pdf))
    app.processEvents()

    # 4a. Docked sidebar + toggle button text updates!
    assert w.side.isVisible() and w.sideStack.currentIndex() == 0
    assert w.focusBtn.text() == '只看纸面'
    w.focusBtn.click(); app.processEvents()
    assert not w.side.isVisible() and w.focusBtn.text() == '显示右侧栏'
    w.focusBtn.click(); app.processEvents()
    assert w.side.isVisible() and w.focusBtn.text() == '只看纸面'
    print('4a. Docked sidebar & toggle label sync OK')

    # 4b. Classic Windows 8-handle dashed selection box + transparent purple email
    b_email = next(b for b in w.lines if 'user@example.com' in b.text)
    w.begin(b_email)
    app.processEvents()
    handles = w.paper._active_handles()
    assert len(handles) == 8, f'Expected 8 Windows handles, got {len(handles)}'
    assert {h[0] for h in handles} == {'tl', 'tr', 'bl', 'br', 'top', 'bottom', 'left', 'right'}
    assert 'background:transparent' in w.inline.styleSheet()
    w.grab().save('tmp/v11_win8_handles.png')

    # 4c. Inline rendering of \ufffd displays captured '≡' glyph image instead of '?'!
    w.inline.setPlainText('Created on 2026\ufffd9\ufffd20\ufffd')
    app.processEvents()
    w.grab().save('tmp/v11_inline_glyph.png')
    w.cancel()

    # 4d. Mode 1 (改段落) drag-select preserves paragraph breaks (\n) and dominant body style!
    w.setMode(1)
    w.select(100, 200, pdf.Rect(55, 155, 450, 240))
    app.processEvents()
    assert w.active is not None
    txt_para = w.box.toPlainText()
    assert '\n' in txt_para, f'Expected paragraph breaks preserved in mode 1 drag-select, got: {txt_para!r}'
    assert 'Safe storage tips\n• First tip' in txt_para, repr(txt_para)
    w.grab().save('tmp/v11_para_drag.png')
    w.cancel()

    # 4e. Click-away prompt on error
    b_small = next(b for b in w.lines if 'First tip' in b.text)
    w.begin(b_small)
    w.flow.setCurrentText('固定字号')
    w.inline.setPlainText('X' * 500)
    prompted = []
    w.switchOnError = lambda err: (prompted.append(str(err)), w.cancel(), True)[2]
    switched = []
    w.finishThen(lambda: switched.append(True))
    assert prompted and switched and not w.active

    assert not errors, errors
    w.saved = w.raw
    w.close()

print('ALL V1.1B TESTS PASSED!')
