"""UI polish widgets and helpers: Toast pill, DropOverlay, visual FontCombo, PageCache."""
from collections import OrderedDict
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QRectF, Signal
from PySide6.QtGui import QFont, QColor, QPainter, QPen, QBrush
from PySide6.QtWidgets import (QLabel, QGraphicsOpacityEffect, QWidget, QDialog,
                               QVBoxLayout, QHBoxLayout, QTabWidget, QScrollArea,
                               QGridLayout, QPushButton, QFrame)

CHINESE_COMMON = ('微软雅黑', '微软雅黑 粗体', '微软雅黑 细体', '宋体', '黑体', '楷体', '仿宋',
                  '等线', '等线 粗体', '等线 细体', '华文细黑', '华文宋体', '华文中宋', '华文仿宋')
SCRIPT_CALLIGRAPHY = ('华文行楷', '华文楷体', '方正舒体', '方正姚体', '隶书', '幼圆',
                      'Segoe Print', 'Segoe Script', 'Ink Free', 'Bradley Hand', 'Comic Sans MS')

def ordered_fonts(fonts):
    """Order fonts into practical visual groups: common CN -> calligraphy/handwriting -> Latin."""
    keys = list(fonts.keys())
    seen = set()
    out = []
    for grp in (CHINESE_COMMON, SCRIPT_CALLIGRAPHY):
        for name in grp:
            if name in fonts and name not in seen:
                out.append(name); seen.add(name)
    for name in keys:
        if name not in seen:
            out.append(name); seen.add(name)
    return out

def style_font_combo(combo, fonts, font_loader):
    """Render each entry in the font dropdown using its own typeface for instant visual matching."""
    import local_fonts
    combo.clear()
    names = ordered_fonts(fonts)
    combo.addItems(names)
    for i, name in enumerate(names):
        try:
            private=local_fonts.entries.get(name)
            if private:
                qf=QFont(private.family,11)
                qf.setBold(private.bold)
                qf.setItalic(private.italic)
                combo.setItemData(i,qf,Qt.FontRole)
                combo.setItemData(i,'本地字体库 · '+name,Qt.ToolTipRole)
                continue
            real = font_loader(name).name
            base = real.removesuffix(' Regular').removesuffix(' Bold').removesuffix(' Italic').removesuffix(' Bold')
            qf = QFont(base)
            qf.setPointSize(11)
            if 'Bold' in real or '粗体' in name:
                qf.setBold(True)
            if 'Italic' in real:
                qf.setItalic(True)
            combo.setItemData(i, qf, Qt.FontRole)
        except Exception:
            pass

class Toast(QLabel):
    """Non-blocking bottom-center capsule notification (pure QPainter fade, zero QGraphicsEffect)."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAlignment(Qt.AlignCenter)
        self._alpha = 0.0
        self._target = 0.0
        self._fadeTimer = QTimer(self)
        self._fadeTimer.setInterval(20)
        self._fadeTimer.timeout.connect(self._step)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade_out)
        self.setFont(QFont('Microsoft YaHei UI', 10))
        self.hide()

    def popup(self, text, ms=2200):
        if not text:
            return
        self.setText(text)
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(text) + 34
        h = fm.height() + 14
        self.resize(w, h)
        self.reposition()
        self._target = 1.0
        self.show(); self.raise_()
        self._fadeTimer.start()
        self.timer.start(ms)

    def stop(self):
        self.timer.stop()
        self._fadeTimer.stop()
        self._alpha = self._target = 0.0
        self.hide()

    def reposition(self):
        p = self.parentWidget()
        if not p:
            return
        w = min(self.width(), max(120, p.width() - 40))
        x = (p.width() - w) // 2
        y = max(12, p.height() - self.height() - 18)
        self.setGeometry(x, y, w, self.height())

    def _fade_out(self):
        self._target = 0.0
        self._fadeTimer.start()

    def _step(self):
        if self._target > self._alpha:
            self._alpha = min(1.0, self._alpha + 0.18)
        else:
            self._alpha = max(0.0, self._alpha - 0.14)
        self.update()
        if abs(self._alpha - self._target) < 0.01:
            self._alpha = self._target
            self._fadeTimer.stop()
            if self._alpha <= 0.01:
                self.hide()

    def paintEvent(self, e):
        if self._alpha <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self._alpha)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QBrush(QColor(24, 42, 31, 228)))
        p.setPen(QPen(QColor(173, 226, 172, 75), 1.0))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        p.setPen(QColor('#f7faf6'))
        p.setFont(self.font())
        p.drawText(self.rect(), Qt.AlignCenter, self.text())
        p.end()

class DropOverlay(QWidget):
    """Translucent green dashed guide displayed when dragging PDF or image files onto the window."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shift_mode = False
        self.hide()

    def activate(self, shift_mode=False):
        self.shift_mode = bool(shift_mode)
        if self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
        self.show(); self.raise_(); self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        p.fillRect(self.rect(), QColor(242, 248, 243, 188))
        pen = QPen(QColor('#266b3b'), 2.2, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QBrush(QColor(38, 107, 59, 22)))
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QColor('#184829'))
        title = '松开鼠标，将 PDF 插入到当前页后' if self.shift_mode else '松开鼠标打开 PDF 或图片'
        sub = '也可按住 Shift 拖入 PDF，将其全部页面插入到当前页后' if not self.shift_mode else '松开 Shift 可改为直接打开文档'
        f1 = QFont('Microsoft YaHei UI', 16); f1.setBold(True); p.setFont(f1)
        p.drawText(r.adjusted(0, -18, 0, -18), Qt.AlignCenter, title)
        f2 = QFont('Microsoft YaHei UI', 11); p.setFont(f2)
        p.setPen(QColor('#3e5b47'))
        p.drawText(r.adjusted(0, 22, 0, 22), Qt.AlignCenter, sub)
        p.end()

def attach_key_badge(button, text):
    """Attach a subtle right-aligned monospace hotkey hint inside a left-rail tool button."""
    lay = QHBoxLayout(button)
    lay.setContentsMargins(0, 0, 8, 0)
    lay.addStretch(1)
    tag = QLabel(str(text), button)
    tag.setAttribute(Qt.WA_TransparentForMouseEvents)
    tag.setStyleSheet('color:rgba(222,235,223,125);font:11px Consolas;background:transparent;border:none;padding:0')
    lay.addWidget(tag)
    button._keyBadge = tag
    return button


class SplitPreview(QWidget):
    """Interactive Before / After split-swipe preview widget for live typography & scan tuning."""
    clicked = Signal()

    def __init__(self, parent=None, interactive=True):
        super().__init__(parent)
        self._before = None
        self._after = None
        self._changed = False
        self._split = 0.5
        self._interactive = interactive
        self._dragged = False
        self._downX = None
        self.setMouseTracking(True)
        if interactive:
            self.setCursor(Qt.SplitHCursor)

    def setPixmap(self, pm):
        self._before = pm
        self._after = pm
        self._changed = False
        self.update()

    def setPair(self, before_pm, after_pm, changed=True, split=None):
        was_changed = self._changed
        self._before = before_pm
        self._after = after_pm
        self._changed = bool(changed and before_pm is not None and after_pm is not None)
        if split is not None:
            self._split = max(0.0, min(1.0, float(split)))
        elif not self._changed:
            self._split = 0.0
        elif not was_changed and self._changed:
            self._split = 0.5
        self.update()

    def setSplit(self, ratio):
        self._split = max(0.0, min(1.0, float(ratio)))
        self.update()

    def splitRatio(self):
        return self._split

    def _update_split_from_x(self, x):
        w = max(1, self.width() - 8)
        self._split = max(0.02, min(0.98, (x - 4) / w))
        self.update()

    def mouseMoveEvent(self, e):
        if self._interactive and self._changed:
            if self._downX is not None and abs(e.position().x() - self._downX) > 4:
                self._dragged = True
            self._update_split_from_x(e.position().x())
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if self._interactive and e.button() == Qt.LeftButton:
            self._downX = e.position().x()
            self._dragged = False
            if self._changed:
                self._update_split_from_x(self._downX)
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._interactive and e.button() == Qt.LeftButton:
            was_click = not self._dragged
            self._downX = None
            self._dragged = False
            if was_click:
                self.clicked.emit()
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor('#ffffff'))
        p.setPen(QPen(QColor('#d2dbd0' if self._interactive else '#6fa27e'), 1.0))
        p.drawRoundedRect(r, 5, 5)
        pm = self._after or self._before
        if pm is None or pm.isNull():
            p.end()
            return
        inner = self.rect().adjusted(4, 3, -4, -3)
        dpr = pm.devicePixelRatioF() or 1.0
        lw = max(1.0, pm.width() / dpr)
        lh = max(1.0, pm.height() / dpr)
        sc = min(inner.width() / lw, inner.height() / lh)
        dw, dh = lw * sc, lh * sc
        dx = inner.left() + (inner.width() - dw) * 0.5
        dy = inner.top() + (inner.height() - dh) * 0.5
        target = QRectF(dx, dy, dw, dh)

        if not self._changed or self._before is None or self._before.isNull():
            p.drawPixmap(target, pm, QRectF(pm.rect()))
            p.end()
            return

        sx = self.rect().left() + 4 + (self.rect().width() - 8) * self._split
        # Left clip: original ("原稿")
        p.save()
        p.setClipRect(QRectF(inner.left(), inner.top(), max(0.0, sx - inner.left()), inner.height()))
        p.drawPixmap(target, self._before, QRectF(self._before.rect()))
        p.restore()
        # Right clip: live edited preview ("改后")
        p.save()
        p.setClipRect(QRectF(sx, inner.top(), max(0.0, inner.right() - sx + 1), inner.height()))
        p.drawPixmap(target, self._after, QRectF(self._after.rect()))
        p.restore()

        # Crisp emerald vertical swipe divider & center grip dot
        p.setPen(QPen(QColor('#266b3b'), 1.5))
        p.drawLine(int(round(sx)), inner.top(), int(round(sx)), inner.bottom())
        cy = inner.center().y()
        p.setBrush(QColor('#266b3b'))
        p.setPen(QPen(QColor('#ffffff'), 1.2))
        p.drawEllipse(QRectF(sx - 5.5, cy - 5.5, 11, 11))

        # Subtle corner tags so user immediately knows left=原稿, right=改后
        if inner.height() >= 34:
            tag_f = QFont('Microsoft YaHei UI', 8)
            p.setFont(tag_f)
            if sx - inner.left() > 34:
                tr = QRectF(inner.left() + 2, inner.top() + 2, 30, 15)
                p.setPen(Qt.NoPen); p.setBrush(QColor(28, 42, 34, 155))
                p.drawRoundedRect(tr, 3, 3)
                p.setPen(QColor('#ffffff')); p.drawText(tr, Qt.AlignCenter, '原稿')
            if inner.right() - sx > 34:
                tr = QRectF(inner.right() - 32, inner.top() + 2, 30, 15)
                p.setPen(Qt.NoPen); p.setBrush(QColor(38, 107, 59, 175))
                p.drawRoundedRect(tr, 3, 3)
                p.setPen(QColor('#ffffff')); p.drawText(tr, Qt.AlignCenter, '改后')
        p.end()


class PageCache:
    """Bounded LRU cache for rendered QPixmap pages."""
    def __init__(self, capacity=8):
        self.capacity = capacity
        self._store = OrderedDict()

    def get(self, key):
        val = self._store.get(key)
        if val is not None:
            self._store.move_to_end(key)
        return val

    def put(self, key, value):
        self._store[key] = value
        self._store.move_to_end(key)
        while len(self._store) > self.capacity:
            self._store.popitem(last=False)

    def clear(self):
        self._store.clear()

SHORTCUT_GROUPS = [
    ('文档、剪贴板与查找', [
        ('Ctrl + O', '打开 PDF 或图片'),
        ('Ctrl + V', '粘贴剪贴板截图直接改字（或选择插入当前页）'),
        ('Ctrl + Shift + V', '将剪贴板图片直接作为插图贴到当前页'),
        ('Ctrl + S', '另存 PDF / 原尺寸图片副本（保留原件）'),
        ('Ctrl + Z / Ctrl + Y', '撤销 / 重做'),
        ('Ctrl + F / Ctrl + H', '查找 / 查找并替换（含扫描件、图片、倾斜字）'),
        ('F3 / Shift + F3', '跳到下一处 / 上一处匹配'),
        ('PgUp / PgDn', '翻到上一页 / 下一页（编辑时用 Ctrl + PgUp/PgDn）'),
        ('Shift + 拖入 PDF', '将拖入的 PDF 全部页面插入到当前页后'),
        ('F1', '打开本快捷键与使用指南'),
    ]),
    ('画布与视图', [
        ('Ctrl + 滚轮', '以鼠标指针为中心无级缩放'),
        ('Ctrl + = / Ctrl + -', '放大 / 缩小页面'),
        ('Space + 左键拖动', '抓手平移画布（非输入状态下）'),
        ('鼠标中键拖动', '任意时刻拖动画布平移'),
        ('点击缩放百分比', '弹出适宽 / 适页 / 50%–200% 快捷菜单'),
    ]),
    ('工具切换（与左侧栏 1–8 严格一一对应）', [
        ('1 / 2', '改文字 / 框选改字（含手写、倾斜、复杂底图）'),
        ('3 / 4', '加文字 / 换图'),
        ('5 / 6', '改表格 / 移动对象'),
        ('7 / 8', '擦除与安全脱敏 / 标注与表单打勾（高亮、框注、箭头、✓/✗/○）'),
    ]),
    ('编辑与无痕校对', [
        ('Enter / Ctrl + Enter', '单行应用 / 段落应用修改'),
        ('Shift + Enter', '强制换行'),
        ('Esc', '放弃编辑、取消拖动、退出吸色或关闭查找栏'),
        ('Ctrl + B / I', '加粗 / 斜体'),
        ('Ctrl + U / Ctrl + Shift + X', '下划线 / 删除线'),
        ('按住 \\ 键 / 滑块对比', '对比原稿；在右侧预览图左右滑移可实时分屏对比原稿与改后'),
        ('Tab / Shift + Tab', '改表格时切换下一格 / 上一格'),
        ('纸面右键菜单', '快速编辑、复制识别文字、无痕擦除或插入印章'),
    ]),
]

TIPS_ITEMS = [
    ('剪贴板截图 Ctrl+V 一键改字',
     '微信、QQ 或系统截图后切回「纸上」直接按 Ctrl+V，即可立即打开截图改字并按原像素尺寸另存；按 Ctrl+Shift+V 可直接将截图作为插图贴到当前页。'),
    ('实时原稿 / 改后分屏对比',
     '编辑文字或调节「模糊度 / 粗细」时，在右侧预览窗左右移动鼠标即可滑动分屏线，实时对比「原稿」与「改后」笔画边缘差异。'),
    ('无痕擦除 vs 彻底涂黑脱敏（快捷键 7）',
     '「擦除 / 脱敏」提供两种模式：① 无痕视觉擦除（LaMa 纹理修补，适合去水印、污点）；② 安全涂黑脱敏（物理销毁选区内的 PDF 文本流与底层图片像素，适合隐藏身份证号、手机号与金额）。'),
    ('轻量标注与表单打勾（快捷键 8）',
     '切到「标注 / 打勾」后，可在右侧选择荧光高亮、矩形框注、矢量箭头，或单击表单方框直接打勾 ✓、打叉 ✗、画圈 ○，全部导出为高清矢量路径。'),
    ('8 款内置免费商用字体与本地字体库',
     '已内置思源黑体/宋体及粗体、霞鹜文楷、马善政毛笔楷书、站酷快乐体与小薇体（SIL OFL 1.1 免费商用）；点击右侧「本地字体库」或直接拖入 TTF / OTF / TTC 即可免安装导入并自动匹配。'),
    ('常用签名与透明印章库',
     '点击顶部「插图」→「导入签名 / 印章（自动去白底）」，可将手机拍的白纸签名或红章自动转为透明底 PNG，并存入本地图章库随时一键复用。'),
]

class HelpDialog(QDialog):
    """Clean tabbed shortcuts cheat-sheet & quick tips dialog in NorthCedar warm-paper style."""
    def __init__(self, parent=None, initial_tab=0):
        super().__init__(parent)
        self.setWindowTitle('快捷键与使用指南  ·  纸上 PDF 编辑器')
        self.resize(650, 540)
        self.setStyleSheet('''
            QDialog { background: #f6f5f0; color: #1a1a1a; font: 13px "Microsoft YaHei UI"; }
            QTabWidget::pane { border: 1px solid #d8dcd4; border-radius: 8px; background: #fafaf7; }
            QTabBar::tab { background: transparent; color: #545a52; padding: 8px 18px; margin-right: 4px;
                           border-top-left-radius: 6px; border-top-right-radius: 6px; font-weight: 600; }
            QTabBar::tab:selected { background: #fafaf7; color: #1c5f32; border: 1px solid #d8dcd4; border-bottom: none; }
            QScrollArea { background: transparent; border: none; }
            QLabel#groupTitle { color: #1c5f32; font-weight: 700; font-size: 13px; padding-top: 6px; }
            QLabel#keycap { background: #eef3ee; color: #1a4b2a; border: 1px solid #c9d8cb;
                            border-radius: 5px; padding: 3px 8px; font: 12px Consolas; font-weight: 600; }
            QLabel#desc { color: #2b302b; font-size: 13px; }
            QFrame#tipCard { background: #ffffff; border: 1px solid #e2e5dd; border-radius: 8px; }
            QLabel#tipTitle { color: #1c5f32; font-weight: 700; font-size: 13px; }
            QLabel#tipBody { color: #3c423b; font-size: 13px; }
        ''')
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        tabs = QTabWidget()
        tabs.addTab(self._build_shortcuts_tab(), '快捷键速查')
        tabs.addTab(self._build_tips_tab(), '功能与无痕技巧')
        tabs.setCurrentIndex(initial_tab)
        root.addWidget(tabs, 1)

        footer = QHBoxLayout()
        hint = QLabel('提示：把鼠标停留在任意按钮上也可查看对应快捷键。')
        hint.setStyleSheet('color:#5d645b;font-size:12px')
        ok = QPushButton('知道了')
        ok.setObjectName('primary')
        ok.setCursor(Qt.PointingHandCursor)
        ok.setStyleSheet('QPushButton{background:#266b3b;color:white;border:none;border-radius:7px;padding:6px 20px;font-weight:600} QPushButton:hover{background:#1b5830}')
        ok.clicked.connect(self.accept)
        footer.addWidget(hint, 1)
        footer.addWidget(ok)
        root.addLayout(footer)

    def _build_shortcuts_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)
        for title, pairs in SHORTCUT_GROUPS:
            hdr = QLabel(title); hdr.setObjectName('groupTitle')
            lay.addWidget(hdr)
            grid = QGridLayout()
            grid.setHorizontalSpacing(14); grid.setVerticalSpacing(6)
            grid.setColumnStretch(1, 1)
            for row_idx, (keys, desc) in enumerate(pairs):
                k = QLabel(keys); k.setObjectName('keycap'); k.setAlignment(Qt.AlignCenter)
                k.setMinimumWidth(148)
                d = QLabel(desc); d.setObjectName('desc'); d.setWordWrap(True)
                grid.addWidget(k, row_idx, 0, Qt.AlignLeft | Qt.AlignVCenter)
                grid.addWidget(d, row_idx, 1, Qt.AlignVCenter)
            lay.addLayout(grid)
        lay.addStretch()
        scroll.setWidget(body)
        return scroll

    def _build_tips_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        for title, text in TIPS_ITEMS:
            card = QFrame(); card.setObjectName('tipCard')
            cl = QVBoxLayout(card); cl.setContentsMargins(13, 10, 13, 10); cl.setSpacing(4)
            t = QLabel(title); t.setObjectName('tipTitle')
            b = QLabel(text); b.setObjectName('tipBody'); b.setWordWrap(True)
            cl.addWidget(t); cl.addWidget(b)
            lay.addWidget(card)
        lay.addStretch()
        scroll.setWidget(body)
        return scroll

