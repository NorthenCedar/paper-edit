"""Northcedar window frame, native Windows 11 acrylic and keyboard-accessible controls."""
import ctypes as ct, sys, winreg
from ctypes import wintypes as wt
from PySide6.QtCore import QPointF,QVariantAnimation,QEasingCurve,Qt, QSize, QEvent, QRectF, QPoint, QTimer
from PySide6.QtGui import QColor,QPainter,QPen,QIcon,QPixmap,QLinearGradient
from PySide6.QtWidgets import QWidget,QPushButton,QLabel,QFrame,QHBoxLayout,QVBoxLayout,QApplication
from PySide6.QtSvg import QSvgRenderer

STYLE="""
QWidget {color:#1a1a1a;font:14px 'Microsoft YaHei UI';selection-background-color:#266b3b;selection-color:white}
QMainWindow, QWidget#mat, QWidget#pane, QScrollArea, QListWidget, QScrollArea > QWidget > QWidget{background:transparent;border:0}
QFrame#header,QFrame#footer {background:rgba(250,250,247,168);border:none;border-bottom:1px solid rgba(80,85,72,42)}
QFrame#footer {border:0;border-top:1px solid rgba(80,85,72,42)}
QFrame#toolbar{background:rgba(250,250,247,184);border:none;border-bottom:1px solid rgba(80,85,72,38)}
QFrame#side{background:rgba(250,250,247,188);border:0;border-left:1px solid #d8d5ce}
QDialog, QMessageBox, QInputDialog, QColorDialog {background-color:#f8f8f4;color:#19231c}
QMessageBox QLabel, QInputDialog QLabel, QColorDialog QLabel {background:transparent;color:#19231c}
QDialog QLineEdit, QDialog QTextEdit, QDialog QAbstractItemView {background:#fff;color:#19231c;border:1px solid #cdd6cc}
QDialogButtonBox QPushButton, QMessageBox QPushButton {background:#fff;color:#18231c;border:1px solid #becabe;min-width:62px;padding:6px 12px}
QDialogButtonBox QPushButton:default, QMessageBox QPushButton:default {background:#266b3b;color:white;border-color:#236136}
QDialogButtonBox QPushButton:hover, QMessageBox QPushButton:hover {background:#dcf0e1;color:#164b28;border-color:#468356}
QDialogButtonBox QPushButton:disabled, QMessageBox QPushButton:disabled {background:#eee;color:#717971}
QMenu {background-color:#faf9f5;color:#1a241e;border:1px solid #cbd4cd;padding:5px}
QMenu::item {background:transparent;color:#1a241e;padding:6px 23px;border-radius:4px}
QMenu::item:selected {background:#dcefe0;color:#164c2a}
QMenu::item:disabled {color:#808880}
QMenu::separator {height:1px;background:#d6ddd5;margin:4px 7px}
QLabel{background:transparent}
QLabel#title{font-weight:700;font-size:21px}
QLabel#muted {color:#464a42;font-size:13px}
QLabel#message {font-size:13px;color:#1e5c32}
QLabel#saveState{font-size:12px;color:#266b3b}
QLabel#mono {font:13px Consolas;color:#464a42}
QLabel#info {color:#1f5d32;background:#edf3ec;padding:8px;border-radius:6px;font-size:13px}
QPushButton {background:transparent;border:1px solid transparent;border-radius:8px;padding:6px 10px;min-height:20px}
QPushButton:hover{background:rgba(53,100,60,24)}
QPushButton:focus{border-color:#558e5d}
QPushButton:pressed,QPushButton:checked {background:#ddebde;color:#175a2d}
QPushButton:disabled{color:#7c8278}
QPushButton#border{border:1px solid rgba(36,40,30,30);background:rgba(250,250,247,186)}
QPushButton#border:hover {background:#fff;border-color:#9ebd9f}
QPushButton#primary {background:#266b3b;color:white;font-weight:600;border:1px solid #246737;padding:7px 15px}
QPushButton#primary:hover{background:#1b5830}
QPushButton#primary:disabled{background:#8ca08f;border:1px solid #8ca08f}
QPushButton#danger{color:#ac402e}
QPushButton#danger:hover{background:#fae8e4}
QComboBox,QDoubleSpinBox,QSpinBox,QPlainTextEdit {background:#fafaf7;border:1px solid #d8d5ce;border-radius:7px;padding:6px}
QComboBox:focus,QDoubleSpinBox:focus,QSpinBox:focus,QPlainTextEdit:focus{border-color:#39874b}
QComboBox QAbstractItemView{background:#fafaf7;color:#1a1a1a;selection-background-color:#266b3b}
QPlainTextEdit{font-size:16px;padding:8px}
QWidget#rail QLabel{color:#d6dfd6;font-size:13px}
QWidget#rail QLabel#brand{color:white;font-size:19px;font-weight:700}
QWidget#rail QLabel#subtitle{font:11px Consolas;color:#deebdf}
QWidget#rail QLabel#tag{max-height:17px;font:11px Consolas;color:#e6f1e9;border-radius:10px;padding:2px 9px;background:rgba(213,241,220,35);border:1px solid rgba(255,255,255,30)}
QWidget#rail QLabel#state{color:#fafaf7;font-weight:600;font-size:14px}
QWidget#rail QPushButton#mode{color:#f3f6f2;text-align:left;border:1px solid transparent;padding:7px 11px;border-radius:8px}
QWidget#rail QPushButton#mode:hover{background:rgba(236,244,236,30)}
QWidget#rail QPushButton#mode:checked{background:rgba(213,241,220,57);color:#c1f5bd;font-weight:600}
QWidget#rail QPushButton#mode:disabled{color:#d6e0d6}
QWidget#rail QPushButton#mode:focus{border:1px solid rgba(173,226,172,95)}
QListWidget {background:transparent;outline:none;border:0}
QListWidget::item{color:#f1f5ee;border:2px solid transparent;border-radius:6px;padding:3px}
QListWidget::item:selected{border-color:#99d89d;background:rgba(213,241,220,36);color:white}
QListWidget::item:hover{background:rgba(213,241,220,28)}
QScrollBar:vertical{width:10px;background:transparent}
QScrollBar::handle:vertical{background:rgba(78,85,78,75);min-height:30px;border-radius:4px}
QListWidget QScrollBar::handle:vertical{background:rgba(255,255,255,75)}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent}
QToolTip{background:#18281c;color:white;border:none;padding:6px}
"""
PATHS={
'search':'M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0 M15 15L21 21',
'sheets':'M7 3H20V17H7Z M4 7V21H16 M10 7H17 M10 11H16',
'move':'M12 2V22 M2 12H22 M8 6L12 2L16 6 M8 18L12 22L16 18 M6 8L2 12L6 16 M18 8L22 12L18 16',
'grid':'M3 4H21V20H3Z M3 10H21 M3 15H21 M10 4V20',
'text':'M4 7V4H20V7 M12 4V20 M8 20H16',
'paragraph':'M14 4V20 M18 4V20 M20 4H10a5 5 0 0 0 0 10H14',
'box':'M3 8V3H8 M16 3H21V8 M3 16V21H8 M16 21H21V16 M8 9V8H16V9 M12 8V16 M10 16H14',
'add':'M3 7V4H15V7 M9 4V20 M5 20H13 M18 11V19 M14 15H22',
'image':'M5 3H19Q21 3 21 5V19Q21 21 19 21H5Q3 21 3 19V5Q3 3 5 3 M3 17L9 11L14 16L17 13L21 17 M15 8a1.3 1.3 0 1 0 0 .1',
'ocr':'M3 8V4H8 M16 4H21V8 M3 16V20H8 M16 20H21V16 M2 12H22 M8 8H16 M8 16H16',
'folder':'M2 18V5Q2 4 3 4H9L11 7H20V10 M2 19L5 10H22L19 20H3Z',
'save':'M4 3H16L21 8V20H4Z M8 3V10H16V3 M8 20V14H17V20',
'undo':'M9 5L3 11L9 17 M3 11H14Q21 11 21 19',
'redo':'M15 5L21 11L15 17 M21 11H10Q3 11 3 19',
'help':'M12 21a9 9 0 1 1 .01 0 M9.4 9a2.6 2.6 0 1 1 4 2.2Q12 12 12 14 M12 17h.01',
'fit':'M3 4V20 M21 4V20 M6 12H18 M9 9L6 12L9 15 M15 9L18 12L15 15',
'left':'M15 6L9 12L15 18','right':'M9 6L15 12L9 18',
'minus':'M5 12H19','plus':'M5 12H19 M12 5V19',
'check':'M4 12L10 18L20 6','eye':'M2 12Q12 -3 22 12Q12 27 2 12 M12 15A3 3 0 1 0 12 9A3 3 0 1 0 12 15',
'eraser':'M16 4L21 9L11 19H6L3 16Z M12 8L17 13 M12 19H21',
'dropper':'M14 5L19 10 M16 3L21 8L19 10L17 8L9 16L6 17L5 19L7 18L8 15L16 7Z',
'copy':'M9 9H19V19H9Z M5 15V5H15',
'stamp':'M5 20H19 M7 17H17V15Q17 13 14 13H10Q7 13 7 15Z M10 13L11 8A2 2 0 1 1 13 8L14 13',
'rotate':'M20 12A8 8 0 1 1 17 5.8 M20 4V9H15',
'recent':'M12 7V12L15 14 M12 3A9 9 0 1 0 21 12',
'annotate':'M4 20L8.5 18.8L19.2 8.1A2.1 2.1 0 0 0 16.2 5.1L5.5 15.8Z M13.5 7.8L16.5 10.8 M14 19H21',
'shield':'M12 3L19 6V12C19 16.5 16 19.5 12 21C8 19.5 5 16.5 5 12V6Z M9.5 12L11.2 13.7L14.8 10.1',
'paste':'M9 4H15V7H9Z M7 5H5Q4 5 4 6V20Q4 21 5 21H19Q20 21 20 20V6Q20 5 19 5H17',
}
def icon(key,color='#30372e'):
    ico=QIcon()
    for mode,col in [(QIcon.Normal,color),(QIcon.Active,color),(QIcon.Disabled,'#878f84')]:
        data=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[key]}" fill="none" stroke="{col}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/></svg>'
        p=QPixmap(48,48);p.fill(Qt.transparent)
        a=QPainter(p);QSvgRenderer(data.encode()).render(a);a.end()
        ico.addPixmap(p,mode)
    return ico

def decorate(b,key,color='#30372e'):
    b.setIcon(icon(key,color));b.setIconSize(QSize(17,17))
    if not b.text():b.setAccessibleName(b.toolTip())
    return b

def acrylic(w):
    if sys.platform!='win32' or sys.getwindowsversion().build<22621:return False
    try:
        handle=wt.HWND(int(w.winId()))
        api=ct.WinDLL('dwmapi')
        def setval(attr,value):
            return api.DwmSetWindowAttribute(handle,attr,ct.byref(ct.c_int(value)),4)==0
        setval(33,2)
        class Contrast(ct.Structure):
            _fields_=[('size',wt.UINT),('flags',wt.DWORD),('scheme',wt.LPWSTR)]
        hc=Contrast();hc.size=ct.sizeof(hc)
        if ct.windll.user32.SystemParametersInfoW(0x42,hc.size,ct.byref(hc),0) and hc.flags&1:return False
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as k:
            if not winreg.QueryValueEx(k,'EnableTransparency')[0]:return False
        margins=(ct.c_int*4)(-1,-1,-1,-1)
        setval(20,0)
        # A translucent Qt raster window uses WS_EX_LAYERED. On this surface
        # DWMSBT_TRANSIENTWINDOW alone can show only the fallback solid tint.
        if ct.windll.user32.GetWindowLongW(handle,-20)&0x80000:
            class Composition(ct.Structure):
                _fields_=[('attribute',ct.c_int),('data',ct.c_void_p),('size',ct.c_size_t)]
            try:
                # ACCENT_ENABLE_BLURBEHIND (3) with zero tint avoids the extra dark gray wash
                # and Windows 11 resize flicker/tearing seen with ACCENT_ENABLE_ACRYLICBLURBEHIND (4).
                accent=(ct.c_int*4)(3,0,0x00000000,0)
                policy=Composition(19,ct.addressof(accent),ct.sizeof(accent))
                setval(38,1)
                if ct.windll.user32.SetWindowCompositionAttribute(handle,ct.byref(policy)):return True
            except (AttributeError,OSError):pass
        return setval(38,3) and api.DwmExtendFrameIntoClientArea(handle,ct.byref(margins))==0
    except (AttributeError,OSError):return False

class Drag(QFrame):
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:self.window().windowHandle().startSystemMove()
    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.LeftButton:self.window().maximize()

class Light(QPushButton):
    def __init__(self,col,title,fn):
        super().__init__()
        self.setToolTip(title);self.setAccessibleName(title);self.setFixedSize(20,26);self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor);self.clicked.connect(fn);self.col=col
        self.scaleMotion=QVariantAnimation(self)
        self.lightMotion=QVariantAnimation(self)
        for motion,duration in [(self.scaleMotion,80),(self.lightMotion,120)]:
            ease=QEasingCurve(QEasingCurve.BezierSpline)
            ease.addCubicBezierSegment(QPointF(.25,.1),QPointF(.25,1),QPointF(1,1))
            motion.setEasingCurve(ease)
            motion.setDuration(duration)
            motion.setStartValue(0.)
            motion.setEndValue(0.)
            motion.valueChanged.connect(lambda _:self.update())
    def enterEvent(self,e):
        super().enterEvent(e)
        self.animateTo(1.)
    def leaveEvent(self,e):
        super().leaveEvent(e)
        self.animateTo(0.)
    def animateTo(self,end):
        for motion in (self.scaleMotion,self.lightMotion):
            motion.stop()
            motion.setStartValue(motion.currentValue() or 0.)
            motion.setEndValue(end)
            motion.start()
    def paintEvent(self,e):
        a=QPainter(self);a.setRenderHint(QPainter.Antialiasing);a.setPen(Qt.NoPen)
        k=1+.08*(self.lightMotion.currentValue() or 0.)
        radius=6*(1+.06*(self.scaleMotion.currentValue() or 0.))
        color=QColor(self.col)
        a.setBrush(QColor(*(min(255,round(v*k)) for v in color.getRgb()[:3])))
        a.drawEllipse(QPointF(10,13),radius,radius)
        a.end()

def set_win_cursor(idc):
    u32=ct.windll.user32
    u32.LoadCursorW.argtypes=[wt.HANDLE,wt.HANDLE]
    u32.LoadCursorW.restype=wt.HANDLE
    u32.SetCursor.argtypes=[wt.HANDLE]
    u32.SetCursor.restype=wt.HANDLE
    u32.SetCursor(u32.LoadCursorW(None,idc))

class _MonitorInfo(ct.Structure):
    _fields_=[('size',wt.DWORD),('monitor',wt.RECT),('work',wt.RECT),('flags',wt.DWORD)]

class _MinMaxInfo(ct.Structure):
    _fields_=[(name,wt.POINT) for name in ('reserved','size','position','minimum','maximum')]

class _NcCalcSizeParams(ct.Structure):
    _fields_=[('rgrc',wt.RECT*3),('lppos',ct.c_void_p)]

def install_native_frame(w):
    """Align window styles & subclass with blog-desk / auto-typer / PhoneHub so DWM plays native
    minimize/restore/maximize animations, Aero Snap, Win11 Snap Layouts, rounded corners, and
    native edge resize cursors while keeping the frameless custom title bar."""
    if sys.platform!='win32':return None
    hwnd=wt.HWND(int(w.winId()))
    user=ct.WinDLL('user32',use_last_error=True)
    controls=ct.WinDLL('comctl32',use_last_error=True)
    dwm=ct.WinDLL('dwmapi',use_last_error=True)
    is_64=ct.sizeof(ct.c_void_p)==8
    long_ptr=ct.c_ssize_t if is_64 else ct.c_long
    get_wl=user.GetWindowLongPtrW if is_64 else user.GetWindowLongW
    set_wl=user.SetWindowLongPtrW if is_64 else user.SetWindowLongW
    get_wl.argtypes=(wt.HWND,ct.c_int); get_wl.restype=long_ptr
    set_wl.argtypes=(wt.HWND,ct.c_int,long_ptr); set_wl.restype=long_ptr
    user.SetWindowPos.argtypes=(wt.HWND,wt.HWND,ct.c_int,ct.c_int,ct.c_int,ct.c_int,wt.UINT)
    user.SetWindowPos.restype=wt.BOOL
    user.MonitorFromWindow.argtypes=(wt.HWND,wt.DWORD); user.MonitorFromWindow.restype=wt.HMONITOR
    user.GetMonitorInfoW.argtypes=(wt.HMONITOR,ct.POINTER(_MonitorInfo)); user.GetMonitorInfoW.restype=wt.BOOL
    user.IsZoomed.argtypes=(wt.HWND,); user.IsZoomed.restype=wt.BOOL
    user.GetWindowRect.argtypes=(wt.HWND,ct.POINTER(wt.RECT)); user.GetWindowRect.restype=wt.BOOL
    dwm.DwmSetWindowAttribute.argtypes=(wt.HWND,wt.DWORD,ct.c_void_p,wt.DWORD); dwm.DwmSetWindowAttribute.restype=ct.c_long

    # Match sibling apps: restore WS_CAPTION|WS_THICKFRAME|WS_MINIMIZEBOX|WS_MAXIMIZEBOX,
    # clear WS_POPUP (added by Qt.FramelessWindowHint) and WS_SYSMENU (hides native caption buttons).
    wanted=0x00C00000|0x00040000|0x00020000|0x00010000
    drop=0x00080000|0x80000000
    style=get_wl(hwnd,-16)
    next_style=(style|wanted)&~drop
    if style!=next_style:
        set_wl(hwnd,-16,next_style)

    if sys.getwindowsversion().build>=22000:
        pref=ct.c_int(2) # DWMWCP_ROUND
        dwm.DwmSetWindowAttribute(hwnd,33,ct.byref(pref),ct.sizeof(pref))
        try:
            class Contrast(ct.Structure):
                _fields_=[('size',wt.UINT),('flags',wt.DWORD),('scheme',wt.LPWSTR)]
            hc=Contrast(); hc.size=ct.sizeof(hc)
            is_hc=bool(user.SystemParametersInfoW(0x42,hc.size,ct.byref(hc),0) and hc.flags&1)
            border=ct.c_int(-1 if is_hc else -2) # -2 == 0xFFFFFFFE (DWMWA_COLOR_NONE)
            dwm.DwmSetWindowAttribute(hwnd,34,ct.byref(border),ct.sizeof(border))
        except (AttributeError,OSError):pass

    subclass=ct.WINFUNCTYPE(ct.c_ssize_t,wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM,ct.c_size_t,ct.c_size_t)
    controls.SetWindowSubclass.argtypes=(wt.HWND,subclass,ct.c_size_t,ct.c_size_t)
    controls.SetWindowSubclass.restype=wt.BOOL
    controls.RemoveWindowSubclass.argtypes=(wt.HWND,subclass,ct.c_size_t)
    controls.RemoveWindowSubclass.restype=wt.BOOL
    controls.DefSubclassProc.argtypes=(wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
    controls.DefSubclassProc.restype=ct.c_ssize_t

    @subclass
    def on_message(handle,message,wparam,lparam,identifier,_):
        if message==0x0082: # WM_NCDESTROY
            controls.RemoveWindowSubclass(handle,on_message,identifier)
            return controls.DefSubclassProc(handle,message,wparam,lparam)
        if message==0x0083 and wparam and lparam: # WM_NCCALCSIZE
            # On Qt WS_EX_LAYERED windows, clamping rgrc[0] inside IsZoomed causes UpdateLayeredWindow
            # to clip painting to the previous normal size. Always return 0 and pad contentsMargins instead.
            return 0
        if message==0x0084 and not user.IsZoomed(handle): # WM_NCHITTEST
            rect=wt.RECT()
            if user.GetWindowRect(handle,ct.byref(rect)):
                x=ct.c_short(lparam&0xFFFF).value
                y=ct.c_short((lparam>>16)&0xFFFF).value
                try:
                    dpi=user.GetDpiForWindow(handle)
                    scale=dpi/96.0 if dpi else w.devicePixelRatioF()
                except (AttributeError,OSError):
                    scale=w.devicePixelRatioF()
                bw=max(5,round(5*scale))
                cw=max(9,round(9*scale))
                dl=x-rect.left; dr=rect.right-x
                dt=y-rect.top;  db=rect.bottom-y
                if 0<=dl<rect.right-rect.left and 0<=dt<rect.bottom-rect.top:
                    lc=dl<cw; rc=dr<=cw; tc=dt<cw; bc=db<=cw
                    if tc and lc:return 13
                    if tc and rc:return 14
                    if bc and lc:return 16
                    if bc and rc:return 17
                    if dt<bw:return 12
                    if db<=bw:return 15
                    if dl<bw:return 10
                    if dr<=bw:return 11
                    return 1
        result=controls.DefSubclassProc(handle,message,wparam,lparam)
        if message==0x0024 and lparam: # WM_GETMINMAXINFO
            mon=user.MonitorFromWindow(handle,2)
            info=_MonitorInfo(size=ct.sizeof(_MonitorInfo))
            if user.GetMonitorInfoW(mon,ct.byref(info)):
                bounds=_MinMaxInfo.from_address(lparam)
                bounds.position=wt.POINT(info.work.left-info.monitor.left,info.work.top-info.monitor.top)
                bounds.size=wt.POINT(info.work.right-info.work.left,info.work.bottom-info.work.top)
        return result

    if not controls.SetWindowSubclass(hwnd,on_message,1,0):
        return None
    user.SetWindowPos(hwnd,0,0,0,0,0,0x0020|0x0002|0x0001|0x0004|0x0010)
    return on_message

class Rim(QWidget):
    def __init__(self,parent,edges):
        super().__init__(parent);self.edges=edges
        self.setCursor({1:Qt.SizeVerCursor,2:Qt.SizeHorCursor,4:Qt.SizeHorCursor,8:Qt.SizeVerCursor,
            3:Qt.SizeFDiagCursor,12:Qt.SizeFDiagCursor,5:Qt.SizeBDiagCursor,10:Qt.SizeBDiagCursor}[edges.value])
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:self.window().windowHandle().startSystemResize(self.edges)

class Frame:
    def setup_frame(self):
        self.glass=False;self.rims=[];self._win_hook=None;self._win_hook_hwnd=None
        self.setWindowFlags(Qt.Window|Qt.FramelessWindowHint|Qt.WindowMinMaxButtonsHint|Qt.WindowSystemMenuHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # On Windows, install_native_frame() restores native WS_CAPTION|WS_THICKFRAME semantics
        # (animations, Snap, native edge resize & cursors) without overlapping Rim widgets.
        if sys.platform!='win32':
            for edge in [Qt.TopEdge,Qt.LeftEdge,Qt.RightEdge,Qt.BottomEdge,Qt.TopEdge|Qt.LeftEdge,
                         Qt.TopEdge|Qt.RightEdge,Qt.BottomEdge|Qt.LeftEdge,Qt.BottomEdge|Qt.RightEdge]:
                self.rims.append(Rim(self,edge))
    def nativeEvent(self,eventType,message):
        if sys.platform=='win32' and eventType==b'windows_generic_MSG':
            msg=wt.MSG.from_address(int(message))
            if msg.message in (0x0100,0x0101) and msg.wParam==0xE7:  # VK_PACKET
                # Windows has already translated these synthetic Unicode keys
                # to WM_CHAR. Qt's key translation can reuse a previous packet
                # when the low byte resembles a modifier (e.g. 我 = U+6211).
                # Only consume the redundant down/up in our two edit surfaces.
                focus=QApplication.focusWidget()
                if focus is not None and focus in (getattr(self,'inline',None),getattr(self,'box',None)):
                    return True,0
            if msg.message==0x0020: # WM_SETCURSOR safety net
                ht=msg.lParam&0xFFFF
                idc={10:32644,11:32644,12:32645,15:32645,13:32642,17:32642,14:32643,16:32643}.get(ht)
                if idc is not None:
                    set_win_cursor(idc)
                    return True,1
                if ht==1 and not QApplication.overrideCursor():
                    from PySide6.QtGui import QCursor
                    w=QApplication.widgetAt(QCursor.pos())
                    if w is None or (w.window() is self and w.cursor().shape()==Qt.ArrowCursor):
                        set_win_cursor(32512) # IDC_ARROW
                        return True,1
        return super().nativeEvent(eventType,message)
    def changeEvent(self,e):
        super().changeEvent(e)
        if sys.platform=='win32' and e.type()==QEvent.WindowStateChange:
            self._sync_max_margins()
    def _sync_max_margins(self):
        if sys.platform!='win32':return
        if self.isMaximized():
            hwnd=wt.HWND(int(self.winId()))
            wr=wt.RECT()
            ct.windll.user32.GetWindowRect(hwnd,ct.byref(wr))
            mon=ct.windll.user32.MonitorFromWindow(hwnd,2)
            info=_MonitorInfo(size=ct.sizeof(_MonitorInfo))
            if ct.windll.user32.GetMonitorInfoW(mon,ct.byref(info)):
                dpr=self.devicePixelRatioF() or 1.0
                self.setContentsMargins(
                    max(0,round((info.work.left-wr.left)/dpr)),
                    max(0,round((info.work.top-wr.top)/dpr)),
                    max(0,round((wr.right-info.work.right)/dpr)),
                    max(0,round((wr.bottom-info.work.bottom)/dpr)),
                )
        else:
            self.setContentsMargins(0,0,0,0)
    def showEvent(self,e):
        super().showEvent(e)
        if sys.platform=='win32':
            hwnd=int(self.winId())
            if self._win_hook_hwnd!=hwnd:
                self._win_hook=install_native_frame(self)
                self._win_hook_hwnd=hwnd
            self._sync_max_margins()
        self.glass=acrylic(self);self.update()
    def maximize(self):
        if self.isMaximized():self.showNormal()
        else:self.showMaximized()
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if not self.rims:return
        w,h=self.width(),self.height()
        for obj,r in zip(self.rims,[(0,0,w,5),(0,0,5,h),(w-5,0,5,h),(0,h-5,w,5),
            (0,0,9,9),(w-9,0,9,9),(0,h-9,9,9),(w-9,h-9,9,9)]):
            obj.setGeometry(*r);obj.setVisible(not self.isMaximized());obj.raise_()
    def paintEvent(self,e):
        a=QPainter(self);a.setRenderHint(QPainter.Antialiasing)
        a.setCompositionMode(QPainter.CompositionMode_Source)
        r=QRectF(self.rect());a.fillRect(r,Qt.transparent)
        rail=self.rail.width()+self.contentsMargins().left()
        # Match blog-desk / auto-typer / PhoneHub glass tint exactly:
        # rail #101413 @ alpha 148 with subtle top-left highlight; workspace #f5f3eb @ alpha 112.
        g=QLinearGradient(0,0,rail,self.height()*0.55)
        g.setColorAt(0,QColor(26,30,29,151) if self.glass else QColor('#393f3d'))
        g.setColorAt(1,QColor(16,20,19,148) if self.glass else QColor('#242b28'))
        a.fillRect(0,0,rail,self.height(),g)
        a.fillRect(rail,0,self.width()-rail,self.height(),QColor(245,243,235,112) if self.glass else QColor('#efede7'))
        a.end()

