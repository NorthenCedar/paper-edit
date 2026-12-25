"""UI polish widgets and helpers: Toast pill, DropOverlay, visual FontCombo, PageCache."""
from collections import OrderedDict
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QRectF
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
    ('文档与查找', [
        ('Ctrl + O', '打开 PDF 或图片'),
        ('Ctrl + S', '另存 PDF 副本（保留原件）'),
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
    ('工具切换（空闲时直接按数字键）', [
        ('1 / 2', '改文字 / 框选多段'),
        ('3 / 4', '框选改字（含手写/倾斜/复杂底图）/ 加文字'),
        ('5 / 6', '换图 / 改表格'),
        ('7 / 8', '移动对象 / 擦除区域（无痕抹除水印、污点、日期）'),
    ]),
    ('编辑与无痕校对', [
        ('Enter / Ctrl + Enter', '单行应用 / 段落应用修改'),
        ('Shift + Enter', '强制换行'),
        ('Esc', '放弃编辑、取消拖动、退出吸色或关闭查找栏'),
        ('Ctrl + B / I', '加粗 / 斜体'),
        ('Ctrl + U / Ctrl + Shift + X', '下划线 / 删除线'),
        ('按住 \\ 键', '非输入焦点时快速对比原稿，松开恢复预览'),
        ('Tab / Shift + Tab', '改表格时切换下一格 / 上一格'),
        ('纸面右键菜单', '快速编辑、复制识别文字、无痕擦除或插入印章'),
    ]),
]

TIPS_ITEMS = [
    ('图片直接改字与全篇字形复用',
     '可直接打开 JPG / PNG / WebP 截图或扫描件修改文字，编辑时自动保留未改动原像素，并优先从本行、本页或文档其余页面借用真实原字迹；按 Ctrl+S 默认按原像素尺寸另存，未改动区域 0 像素变化。'),
    ('8 款内置免费商用字体与本地字体库',
     '已内置思源黑体/宋体及粗体、霞鹜文楷、马善政毛笔楷书、站酷快乐体与小薇体（SIL OFL 1.1 免费商用）；点击右侧「本地字体库」或直接把 TTF / OTF / TTC 字体文件拖进窗口即可免安装导入并自动匹配。'),
    ('无痕替换复杂背景、手写体与倾斜文字',
     '遇到复杂纹理、渐变照片、手写笔记或倾斜文字时，使用「框选改字」（快捷键 3）紧贴文字拖框即可自动检测角度并扶正识别；右侧栏支持「模糊度 / 粗细」微调、「角度微调（±45°）」与勾选「融入质感」。'),
    ('精准配色与一键擦除',
     '点击右侧栏文字颜色旁的吸管按钮，可直接在纸面任意位置吸取原稿墨色；想去掉水印、污点、日期或多余文字时，切到「擦除区域」（快捷键 8）直接拖框即可用本地 LaMa 无痕抹除。'),
    ('常用签名与透明印章库',
     '点击顶部「插图」→「导入签名 / 印章（自动去白底）」，可将手机拍的白纸签名或红章自动转为透明底 PNG，并存入本地图章库随时一键复用。'),
    ('多页批量管理与高清导出',
     '在左侧页面缩略图按住 Ctrl / Shift 可多选页面，右键支持批量顺/逆时针旋转 90°、提取所选页为新 PDF、批量删除，或将当前页导出为高清 PNG / JPG。'),
    ('隐私安全提示',
     '图片、扫描件与轮廓字的编辑基于局部背景修复与覆盖，底层原图或隐藏信息仍可能存在，请勿用于敏感内容的隐私涂黑。'),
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

