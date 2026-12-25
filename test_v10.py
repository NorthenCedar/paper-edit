"""End-to-end tests for v0.9/v1.0 feature batches: scan-blend, angle tune, stamps,
page ops, eyedropper, eraser mode, pan/anchor zoom, shortcuts, visual font combo, toast, cache."""
import io, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from app import *
import document_ops as ops
import stamps

# 1. Optical scan-blend (must preserve selectable text!) + manual angle override
d = pdf.open('练习册.pdf')
blocks = recognize(*render(d[1], 2), d[1].rect)
b = next(x for x in blocks if '来自湖边' in x.text)
rep = {}
edit(d, 1, b, '一封山间来信', b.family, b.size, b.color, '智能排版', '智能修复', report=rep, blend=True)
print('Scan-blend report:', rep)
assert '质感融合' in rep.get('repair', ''), rep
assert '一封山间来信' in d[1].get_text(), 'Hidden selectable text must remain searchable'
traces = [t for t in d[1].get_texttrace() if t.get('type') == 3]
assert traces, 'Expected invisible selectable text layer for scan-blended OCR edit'
Image.fromarray(render(d[1], 1.5, b.box + (-20, -20, 20, 20))[0]).save('tmp/v10_scan_blend.png')

# 1b. Manual angle override on OCR block
d_ang = pdf.open('练习册.pdf')
rep_ang = {}
edit(d_ang, 1, b, '一封斜角来信', b.family, b.size, b.color, '智能排版', '智能修复', report=rep_ang, angle=-6.5)
assert rep_ang.get('reason') == '倾斜原位' and '一封斜角来信' in d_ang[1].get_text()

# 2. Signature / red seal white-background removal & stamp library + recent files
with tempfile.TemporaryDirectory() as td:
    td_path = Path(td)
    seal = Image.new('RGB', (220, 220), (248, 246, 240))
    dr = ImageDraw.Draw(seal)
    dr.ellipse((24, 24, 196, 196), outline=(196, 36, 32), width=10)
    dr.text((58, 86), '北杉印', fill=(196, 36, 32), font=ImageFont.truetype(fontpath('宋体'), 34))
    src_seal = td_path / 'seal_raw.jpg'
    seal.save(src_seal, quality=92)
    png_bytes, sw, sh = stamps.extract_stamp(src_seal)
    out_im = Image.open(io.BytesIO(png_bytes))
    arr = np.array(out_im)
    assert out_im.mode == 'RGBA' and sw > 120 and sh > 120
    # Background corners must be transparent; ring pixels must be opaque
    assert arr[0, 0, 3] < 20, f'Corner not transparent: {arr[0,0,3]}'
    assert np.mean(arr[:, :, 3] > 200) > 0.05
    saved_p = stamps.save_stamp(td_path, '北杉红章', png_bytes)
    assert saved_p in stamps.list_stamps(td_path)
    stamps.delete_stamp(saved_p)
    assert not stamps.list_stamps(td_path)
    stamps.record_recent(td_path, src_seal)
    assert str(src_seal.resolve()) in stamps.load_recent(td_path)
print('Stamps & recent files OK')

# 3. Document page operations: rotate, export image, extract pages, batch delete
raw0 = load('练习册.pdf')
raw_3, _ = ops.page_edit(raw0, 1, 'after')
raw_rot, dest = ops.rotate_pages(raw_3, [0, 2], 90)
with pdf.open(stream=raw_rot, filetype='pdf') as dr:
    assert dr[0].rect.width > dr[0].rect.height, 'Page 0 should be landscape after 90 deg rotation'
    assert dr[1].rect.height > dr[1].rect.width, 'Page 1 should stay portrait'
    assert dr[2].rect.width > dr[2].rect.height, 'Page 2 should be landscape'
with tempfile.TemporaryDirectory() as td:
    png_out = Path(td) / 'p1.png'
    jpg_out = Path(td) / 'p1.jpg'
    pdf_out = Path(td) / 'sub.pdf'
    ops.export_page_image(raw_3, 0, png_out, scale=2.0)
    ops.export_page_image(raw_3, 0, jpg_out, scale=2.0)
    ops.extract_pages(raw_3, [0, 2], pdf_out)
    assert png_out.is_file() and png_out.stat().st_size > 10000
    assert jpg_out.is_file() and jpg_out.stat().st_size > 5000
    with pdf.open(pdf_out) as sub:
        assert len(sub) == 2
raw_del, dest = ops.delete_pages(raw_3, [0, 2])
with pdf.open(stream=raw_del, filetype='pdf') as dd:
    assert len(dd) == 1
try:
    ops.delete_pages(raw_del, [0])
    raise AssertionError('Should refuse deleting last page')
except ValueError:
    pass
print('Rotate, export PNG/JPG, extract, batch delete OK')

# 4. GUI interactions: visual font combo, eyedropper, eraser mode, anchor zoom, shortcuts, cache
app = QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
w = Editor()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
errors = []
w.warn = lambda e: errors.append(str(e))
w.start('练习册.pdf')
app.processEvents()

# Visual font combo has FontRole set and grouped ordering
assert w.family.count() == len(FONTS)
assert w.family.itemData(0, Qt.FontRole) is not None
assert w.family.itemText(0) == '微软雅黑'

# Mode 7 eraser & Mode 8 annotate exist and number keys 1-8 map 1-to-1 to visible tools
assert len(w.modes) == 9
w.setFocus()
QTest.keyClick(w, Qt.Key_7)
assert w.mode == 7
QTest.keyClick(w, Qt.Key_8)
assert w.mode == 8
QTest.keyClick(w, Qt.Key_1)
assert w.mode == 0

# Pointer-anchored zoom & fitPage
old_z = w.z
w.scale(1.25, anchor=QPoint(300, 250))
assert abs(w.z - old_z * 1.25) < 1e-4
w.fitPage()
assert 0.2 < w.z < 3.0

# PageCache hits on navigating back
w.go(1); app.processEvents()
assert len(w.pageCache._store) >= 2
w.go(0); app.processEvents()

# Copy text & Eyedropper pick + Esc cancel
b0 = native(w.doc[0])[2]
w.begin(b0)
w.copyText(b0.text)
assert QApplication.clipboard().text() == b0.text.strip()
w.startColorPick()
assert w.pickingColor
w.applyPickedColor(0x123456)
assert not w.pickingColor and w.color == 0x123456
w.startColorPick()
w.escapeAction()
assert not w.pickingColor
w.cancel()

# Eraser mode UI workflow on page 0
import time
w.changeMode(7)
w.eraseBox(pdf.Rect(50, 50, 150, 90))
assert w.active and w._eraseMode and w.bg.currentText() == 'AI 整框'
for _ in range(600):
    app.processEvents()
    if not w.job: break
    time.sleep(0.02)
assert not w.job
w.cancel()
assert not w.active and not w._eraseMode

# Toast, DropOverlay & HelpDialog construct & render cleanly
w.toast.popup('测试提示', 200)
w.dropOverlay.activate(True)
w.dropOverlay.hide()
dlg = ui_polish.HelpDialog(w)
dlg.grab().save('tmp/v10_help_dialog.png')
dlg.deleteLater()

assert not errors, errors
w.saved = w.raw
w.close()
print('ALL V1.0 GUI & FEATURE TESTS PASSED!')
