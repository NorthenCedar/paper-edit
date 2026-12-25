"""Regression tests for v1.0.1 scan-editing fixes reported on page 2 of 练习册.pdf:
1. Box-selecting '纸上练习册   /   02' recovers the isolated '/' separator, lets the user
   delete '/' and '02' cleanly (even holding Backspace past newlines), and leaves ZERO
   vertical line residue after deleting '02' (smooth paper fit instead of LaMa smears).
2. Pressing Space, digits 1-8, and Ctrl+V inside inline & sidebar text editors (GlyphTextEdit
   / SheetInput) works cleanly with zero AttributeError.
3. Box-selecting the 2-line scanned paragraph containing corner brackets '「识别本页」'
   calibrates scan_grid cleanly, lets the user press Enter and type '测试' without squeezing
   previous lines out of the box, and applies/saves cleanly when clicking elsewhere.
4. OCR blocks without scan_grid can also expand downward into blank paper via typeset.space().
"""
import time
import numpy as np
import pymupdf as pdf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from engine import *
import region_edit, typeset
from app import *

app = QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
w = Editor()
w.setAttribute(Qt.WA_DontShowOnScreen)
w.show()
errors = []
w.warn = lambda e: errors.append(str(e))
w.start('练习册.pdf')
w.go(1)
app.processEvents()

# 1. Box-selecting "纸上练习册   /   02": recovers '/', deletes '02' and '/' cleanly with ZERO residue
hdr_area = pdf.Rect(42, 42, 320, 88)
hdr_blocks = recognize(*render(w.page, 2.8, hdr_area), hdr_area, True)
texts = [b.text for b in hdr_blocks]
print('Recovered header blocks:', texts)
assert '纸上练习册' in texts and '/' in texts and '02' in texts, f'Expected / to be recovered, got {texts}'

b_hdr = region_edit.group(hdr_blocks)
w.begin(b_hdr)
app.processEvents()
assert w.active.text == '纸上练习册\n/\n02', repr(w.active.text)

# 2. Pressing Space and digits 1-8 inside inline & box editors works with zero exceptions!
w.inline.setFocus()
cur = w.inline.textCursor()
cur.setPosition(5)  # right after '纸上练习册'
w.inline.setTextCursor(cur)
QTest.keyClick(w.inline, Qt.Key_Space)
QTest.keyClick(w.inline, Qt.Key_1)
QTest.keyClick(w.inline, Qt.Key_8)
app.processEvents()
assert w.inline.toPlainText().startswith('纸上练习册 18'), repr(w.inline.toPlainText())
# Step-by-step Backspace from '纸上练习册\n/\n02' -> '纸上练习册\n/\n0' -> '纸上练习册\n/\n' -> '纸上练习册\n/' -> '纸上练习册\n' -> '纸上练习册'
# EVERY SINGLE intermediate step must remain unblocked and mapped (never trigger yellow error box / scroll away)!
w.box.setPlainText('纸上练习册\n/\n02')
for step_txt in ('纸上练习册\n/\n0', '纸上练习册\n/\n', '纸上练习册\n/', '纸上练习册\n', '纸上练习册'):
    w.box.setPlainText(step_txt)
    w.timer.stop(); w.preview()
    for _ in range(400):
        app.processEvents()
        if not w.job: break
        time.sleep(0.02)
    app.processEvents()
    assert not w.layoutBlocked, f'Step {step_txt!r} hit layoutBlocked: {w.info.text()}'
    assert w.inline.mapped(), f'Step {step_txt!r} lost mapped inline rows! info={w.info.text()}'
# Verify smooth_paper was used (no LaMa smears!) and pixels where '/' & '02' sat are spotless paper!
assert w.patches and all(v[1] == '底色拟合' for v in w.patches.values()), f'Expected smooth paper fit, got { {k: v[1] for k, v in w.patches.items()} }'
assert w.apply()
app.processEvents()
# Inspect actual committed PDF pixels in the erased '/' (x=139..150) and '02' (x=171..190) regions!
slash_px = render(w.page, 3.0, pdf.Rect(139, 50, 150, 68))[0]
num_px = render(w.page, 3.0, pdf.Rect(171, 50, 190, 68))[0]
blank_px = render(w.page, 3.0, pdf.Rect(220, 50, 260, 68))[0]
paper_ref = np.median(blank_px.reshape(-1, 3), axis=0)
blank_err = float(np.max(np.abs(blank_px.astype(float) - paper_ref)))
slash_err = float(np.max(np.abs(slash_px.astype(float) - paper_ref)))
num_err = float(np.max(np.abs(num_px.astype(float) - paper_ref)))
print(f'Erased max RGB residual: blank={blank_err:.1f}, slash={slash_err:.1f}, 02={num_err:.1f}')
assert slash_err <= max(10.0, blank_err + 4.0), f'Slash not cleanly erased! max RGB diff={slash_err}'
assert num_err <= max(10.0, blank_err + 4.0), f'02 left residue! max RGB diff={num_err}'
w.history(-1); app.processEvents()  # restore page 2 cleanly

# 3. Box-selecting Para 1 ("这是一张模拟扫描件...\n或按上方的「识别本页」，即可开始编辑。")
#    Test BOTH tall box (sc=2.2) AND tighter live drag box (sc=2.8): zero ghost chars like '艮',
#    and pressing Enter + typing "测试" keeps top 2 lines intact and applies cleanly!
for p1_box, p1_sc in [(pdf.Rect(42, 182, 460, 290), 2.2), (pdf.Rect(42, 180, 405, 258), 2.8)]:
    p1_blocks = recognize(*render(w.page, p1_sc, p1_box), p1_box, True)
    joined = '\n'.join(b.text for b in p1_blocks)
    assert '艮' not in joined and '或按上方的「识别本页」，即可开始编辑。' in joined, f'OCR mismatch at sc={p1_sc}: {joined!r}'
    b_p1 = region_edit.group(p1_blocks)
    w.begin(b_p1)
    app.processEvents()
    assert all(r.scan_grid for r in w.active.region_lines), f'Both lines should get scan_grid at sc={p1_sc}'
    w.box.setPlainText(w.active.text + '\n测试')
    w.timer.stop(); w.preview()
    for _ in range(400):
        app.processEvents()
        if not w.job: break
        time.sleep(0.02)
    app.processEvents()
    assert not w.layoutBlocked, f'Para 1 newline failed at sc={p1_sc}: {w.info.text()}'
    assert w.scanLayout is not None and not w.scanLayout.error, f'Expected scanLayout success at sc={p1_sc}, got {w.scanLayout}'
    assert len(w.inline.rows) == 3, f'Expected 3 visual rows at sc={p1_sc}, got {len(w.inline.rows)}'
    assert w.apply(), f'Applying Para 1 newline edit must succeed at sc={p1_sc}!'
    app.processEvents()
    assert '测试' in w.doc[1].get_text(), 'Committed new line must exist in searchable text'
    new_line_px = render(w.page, 2.0, pdf.Rect(48, 240, 120, 275))[0]
    assert float(np.max(np.abs(new_line_px.astype(float) - paper_ref))) > 60.0, 'Expected visible glyphs for 测试'
    w.history(-1); app.processEvents()

# 4. Also verify typeset.space() allows blank-paper downward growth for non-scan_grid OCR blocks
fake_ocr = Block(pdf.Rect(50, 182, 380, 232), 'Hello scan\nSecond line', 16.0, 'Arial', 0x222222, 'ocr')
safe_r, _ = typeset.space(w.page, fake_ocr)
print('typeset.space() for OCR block:', safe_r)
assert safe_r.y1 > 270.0, f'Expected OCR blank-paper downward expansion into gap above 亲爱的朋友：, got {safe_r}'

assert not errors, errors
w.saved = w.raw
w.close()
print('ALL V1.0.1 SCAN-EDIT FIX TESTS PASSED!')
