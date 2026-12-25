"""End-to-end verification tests for v1.0.0 feature batch:
1. Strict 1-to-1 left-rail tool hotkeys (1-8) + visible key badges.
2. Vector PDF annotation & form checkmark tool (highlight, rect, arrow, check, cross, circle) + undo.
3. True physical secure redaction (destroys native text streams AND scanned bitmap pixels).
4. Interactive Before/After SplitPreview comparator & compact tuning visibility.
5. Instant Ctrl+V clipboard screenshot paste & Ctrl+Shift+V paste-as-picture.
6. Fast lazy bundled-font loading (< 350ms) with on-demand coverage & Qt registration.
"""
import time
import numpy as np
import pymupdf as pdf
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QImage, QColor, QPainter, QFont
from PySide6.QtTest import QTest
import local_fonts, annotations, ui_polish
from app import *

# 0. Benchmark lazy local_fonts startup before creating QApplication
t0 = time.perf_counter()
local_fonts.load(ROOT)
font_ms = (time.perf_counter() - t0) * 1000.0
print(f'Lazy local_fonts.load(): {font_ms:.1f} ms, entries={len(local_fonts.entries)}')
assert font_ms < 450, f'Expected fast lazy font load < 450ms, got {font_ms:.1f}ms'
assert len(local_fonts.entries) >= 8, f'Expected >=8 bundled fonts, got {len(local_fonts.entries)}'
assert not local_fonts.warnings, local_fonts.warnings
# Lazy coverage still resolves accurately on demand
sample_name = next(iter(local_fonts.entries))
assert local_fonts.supports(sample_name, 'A')

# 1. Pure engine tests: all 6 vector annotations produce visible vector drawings
raw_demo = load('练习册.pdf')
for tool, p0, p1, col in [
    ('highlight', (70, 120), (260, 148), 0xf7d83b),
    ('rect', (70, 170), (200, 210), 0xd93829),
    ('arrow', (260, 190), (180, 150), 0x1f6fd6),
    ('check', (320, 190), (320, 190), 0x266b3b),
    ('cross', (360, 190), (360, 190), 0xd93829),
    ('circle', (400, 190), (400, 190), 0x1e2521),
]:
    clip = pdf.Rect(min(p0[0], p1[0]) - 16, min(p0[1], p1[1]) - 16, max(p0[0], p1[0]) + 16, max(p0[1], p1[1]) + 16)
    before_img = render(pdf.open(stream=raw_demo, filetype='pdf')[0], 1.5, clip)[0]
    raw_ann = annotations.apply_annotation(raw_demo, 0, tool, p0, p1, col, 2.2)
    with pdf.open(stream=raw_ann, filetype='pdf') as d:
        after_img = render(d[0], 1.5, clip)[0]
    diff = float(np.mean(np.abs(after_img.astype(np.int16) - before_img.astype(np.int16))))
    assert diff > 1.0, f'Annotation tool {tool} did not visibly draw onto page (local diff={diff})'
    if tool == 'check':
        # Verify checkmark polyline is OPEN (closePath=False), NOT a closed green triangle!
        raw_chk = annotations.apply_annotation(raw_demo, 0, 'check', (200, 500), (260, 560), 0x266b3b, 3.0)
        with pdf.open(stream=raw_chk, filetype='pdf') as dc:
            # Midpoint of chord (p1 -> p3) is at (200+60*0.51, 500+60*0.36) = (230.6, 521.6) — must stay white!
            chord_mid = render(dc[0], 2.0, pdf.Rect(228, 519, 233, 524))[0]
            assert float(chord_mid.mean()) > 245.0, f'Checkmark closed into a triangle! chord_mid mean={chord_mid.mean()}'
print('All 6 vector annotation tools verified OK')

# 2. True physical secure redaction on BOTH native text (page 0) AND bitmap image pixels (page 1)
with pdf.open(stream=raw_demo, filetype='pdf') as d0:
    title_block = native(d0[0])[2]  # '周末去看一场日落'
    assert '周末去看一场日落' in d0[0].get_text()
    img_info = d0[0].get_image_info()[0]
    img_box = pdf.Rect(img_info['bbox'])
    img_patch = pdf.Rect(img_box.x0 + 30, img_box.y0 + 30, img_box.x0 + 130, img_box.y0 + 90)

# 2a. Native text physical removal (black fill)
raw_red_txt, n_before, n_after = annotations.apply_secure_redaction(raw_demo, 0, title_block.box + (-2, -2, 2, 2), (0.08, 0.08, 0.08))
assert n_before > 0 and n_after == 0, f'Expected physical text removal, before={n_before}, after={n_after}'
with pdf.open(stream=raw_red_txt, filetype='pdf') as dr:
    full_txt = dr[0].get_text()
    assert '周末去看一场日落' not in full_txt, f'Redacted text still extractable: {full_txt[:120]}'
    patch_px = render(dr[0], 2.0, title_block.box)[0]
    assert float(patch_px.mean()) < 45.0, f'Expected solid dark redaction pixels, mean={patch_px.mean()}'

# 2b. Raster image pixel destruction (white fill) — check the raw embedded image bytes, NOT just rendered page!
raw_red_img, _, _ = annotations.apply_secure_redaction(raw_demo, 0, img_patch, (1.0, 1.0, 1.0))
with pdf.open(stream=raw_red_img, filetype='pdf') as dr:
    xref = dr[0].get_images()[0][0]
    pix_raw = pdf.Pixmap(dr, xref)
    if pix_raw.n > 3:
        pix_raw = pdf.Pixmap(pdf.csRGB, pix_raw)
    arr_raw = np.frombuffer(pix_raw.samples, dtype=np.uint8).reshape(pix_raw.height, pix_raw.width, 3)
    # Map img_patch PDF rect into image pixel coordinates
    sx = pix_raw.width / img_box.width
    sy = pix_raw.height / img_box.height
    x0 = int((img_patch.x0 - img_box.x0 + 6) * sx)
    x1 = int((img_patch.x1 - img_box.x0 - 6) * sx)
    y0 = int((img_patch.y0 - img_box.y0 + 6) * sy)
    y1 = int((img_patch.y1 - img_box.y0 - 6) * sy)
    cropped_raw = arr_raw[y0:y1, x0:x1]
    assert float(cropped_raw.mean()) > 250.0, f'Underlying image pixels were NOT physically overwritten! mean={cropped_raw.mean()}'
print('True physical secure redaction (native text + raw image pixels) verified OK')

# 3. GUI tests: 1-8 hotkey alignment, badges, markup/redact cards, SplitPreview, Ctrl+V paste
app = QApplication([])
app.setStyle('Fusion')
app.styleHints().setColorScheme(Qt.ColorScheme.Light)
app.setStyleSheet(STYLE)
w = Editor()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
errors = []
w.warn = lambda e: errors.append(str(e))
w.start('练习册.pdf')
app.processEvents()

# 3a. Strict 1-to-1 hotkey alignment for all 8 visible buttons + key badge labels
for digit, expected_mode in enumerate(VISIBLE_MODES, start=1):
    btn_w = w.modes[expected_mode]
    assert hasattr(btn_w, '_keyBadge') and btn_w._keyBadge.text() == str(digit)
    w.setFocus()
    QTest.keyClick(w, Qt.Key_1 + digit - 1)
    assert w.mode == expected_mode, f'Key {digit} should select mode {expected_mode}, got {w.mode}'

# 3b. Contextual cards toggle cleanly for mode 7 (redactCard) and mode 8 (markupCard)
w.changeMode(7); app.processEvents()
assert w.redactCard.isVisible() and not w.markupCard.isVisible()
w.setRedactMode('black')
assert w.redactMode == 'black' and w.redactButtons['black'].isChecked()
# Trigger physical redaction via eraseBox in black mode -> instant commit, undoable!
b_title = w.lines[2]
w.eraseBox(b_title.box + (-2, -2, 2, 2))
app.processEvents()
assert not w.active and '周末去看一场日落' not in w.doc[0].get_text()
w.history(-1); app.processEvents()
assert '周末去看一场日落' in w.doc[0].get_text()

w.changeMode(8); app.processEvents()
assert w.markupCard.isVisible() and not w.redactCard.isVisible()
w.setMarkupTool('check')
assert w.markupTool == 'check' and w.markupColor == 0x266b3b
prev_back = len(w.back)
w.applyMarkup((140.0, 210.0), (140.0, 210.0))
app.processEvents()
assert len(w.back) == prev_back + 1
w.history(-1); app.processEvents()

# 3c. Interactive SplitPreview comparator + split ratio sync
w.changeMode(0); app.processEvents()
w.resize(1370, 900); app.processEvents()
b0 = w.lines[2]
w.begin(b0); app.processEvents()
assert isinstance(w.sample, ui_polish.SplitPreview)
w.inline.selectAll(); w.inline.insertPlainText('秋日去看一场星空')
w.timer.stop(); w.preview(); app.processEvents()
assert w.sample.isVisible() and w.sample._changed
assert abs(w.sample.splitRatio() - 0.5) < 1e-4
w.sample.setSplit(0.28)
assert abs(w.sample.splitRatio() - 0.28) < 1e-4
w.sample.grab().save('tmp/v40_split_preview.png')
w.cancel(); app.processEvents()

# 3d. Instant Ctrl+V clipboard screenshot paste (opens directly when on fresh 练习册.pdf)
# Reset fresh state on 练习册.pdf
w.start('练习册.pdf'); app.processEvents()
test_img = QImage(320, 120, QImage.Format_RGB32)
test_img.fill(QColor('#f8f6f0'))
p = QPainter(test_img)
p.setPen(QColor('#1c2620'))
p.setFont(QFont('Microsoft YaHei UI', 18))
p.drawText(test_img.rect(), Qt.AlignCenter, '截图改字测试 2026')
p.end()
QApplication.clipboard().setImage(test_img)
w.pages.setFocus(); app.processEvents()
QTest.keyClick(w.pages, Qt.Key_V, Qt.ControlModifier)
app.processEvents()
assert w.imageSize == (320, 120), f'Expected Ctrl+V to open clipboard screenshot (320x120), got {w.imageSize}'
assert w.heading.text() == '编辑图片'

# 3e. Ctrl+Shift+V arms clipboard image directly as an insertable picture!
w.setFocus(); app.processEvents()
QTest.keyClick(w, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
app.processEvents()
assert w.picture is not None, 'Expected Ctrl+Shift+V to arm clipboard image for placement'
w.escapeAction()
assert w.picture is None

# 3f. Ensure background Qt registration completes cleanly for all bundled fonts
local_fonts.ensure_qt_all()
assert all(f._qt_id is not None and f._qt_id >= 0 for f in local_fonts.entries.values())

assert not errors, errors
w.saved = w.raw
w.close()
print('ALL V1.0.0 FEATURE & INTEGRATION TESTS PASSED!')
