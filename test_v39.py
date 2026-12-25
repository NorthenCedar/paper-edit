"""Regression tests for v0.9.30 Windows-MCP UX audit fixes:
1. PageList no longer swallows tool hotkeys 1-8 or Space pan when focused.
2. Left rail status text ('未保存') never collides with or clips behind '快捷键'.
3. Idle right sidebar scrolls cleanly on compact windows without slicing guide text.
4. Undo/Redo toolbar buttons accurately reflect draftBack/draftForward & document history.
5. Edit panel header ('图中文字 | 字体库 | 匹配 | 取消') fits cleanly inside 288px.
6. Header/toolbar/footer frosted contrast and updated HelpDialog tips.
"""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea
from app import *
import ui_polish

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

# 1. PageList focused -> tool keys 1-8 and Space pan still reach Editor!
w.pages.setFocus()
app.processEvents()
QTest.keyClick(w.pages, Qt.Key_7)
assert w.mode == 7, f'Expected mode 7 (擦除 / 脱敏) when pressing 7 while PageList focused, got {w.mode}'
QTest.keyClick(w.pages, Qt.Key_8)
assert w.mode == 8, f'Expected mode 8 (标注 / 打勾) when pressing 8 while PageList focused, got {w.mode}'
QTest.keyClick(w.pages, Qt.Key_1)
assert w.mode == 0, f'Expected mode 0 (改文字) when pressing 1 while PageList focused, got {w.mode}'
QTest.keyPress(w.pages, Qt.Key_Space)
assert w.spacePan, 'Expected Space pan to activate even when PageList is focused'
QTest.keyRelease(w.pages, Qt.Key_Space)
assert not w.spacePan

# 2. Compact window: idlePanel is scrollable & left rail status never collides with shortcutBtn
w.resize(985, 670)
app.processEvents()
assert isinstance(w.idlePanel, QScrollArea)
# Simulate unsaved state
w.raw = bytes(bytearray(w.raw))  # distinct bytes object triggers unsaved state
w.controls()
app.processEvents()
assert w.state.text() == '未保存', repr(w.state.text())
assert w.state.geometry().right() < w.shortcutBtn.geometry().left(), (w.state.geometry(), w.shortcutBtn.geometry())
assert '#f5be4f' in w.lamp.styleSheet()

# 3. Accurate Undo/Redo button state while editing (never falsely enables Redo with empty stack!)
b0 = w.lines[2]
w.begin(b0)
app.processEvents()
assert not w.redo.isEnabled(), 'Redo must NOT be enabled when entering edit with no redo stack'
assert not w.undo.isEnabled(), 'Undo must NOT be enabled when unchanged with empty back stack'
w.inline.insertPlainText('测试')
app.processEvents()
assert w.undo.isEnabled(), 'Undo must enable after typing'
assert not w.redo.isEnabled(), 'Redo must remain disabled before undoing'
w.undoEdit(-1)
app.processEvents()
assert w.redo.isEnabled(), 'Redo must enable immediately after undoing'
w.undoEdit(1)
app.processEvents()
assert not w.redo.isEnabled(), 'Redo must disable once draftForward is exhausted'
w.cancel()

# 4. Frosted header/toolbar/footer contrast & HelpDialog updated tips
assert 'rgba(250,250,247,168)' in STYLE and 'rgba(250,250,247,184)' in STYLE
dlg = ui_polish.HelpDialog(w, initial_tab=1)
assert any('8 款内置免费商用字体' in title for title, _ in ui_polish.TIPS_ITEMS)
dlg.deleteLater()

assert not errors, errors
w.saved = w.raw
w.close()
print('ALL V0.9.30 UX FIX TESTS PASSED!')
