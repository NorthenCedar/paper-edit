"""In-process mouse events for hidden test widgets. Never reposition the system pointer."""
from PySide6.QtCore import QEvent,QPointF,Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def _send(widget,kind,pos,button,buttons,modifiers):
    event=QMouseEvent(kind,QPointF(pos),QPointF(widget.mapToGlobal(pos)),button,buttons,modifiers)
    QApplication.sendEvent(widget,event)


def mousePress(widget,button,modifiers=Qt.NoModifier,*,pos):
    _send(widget,QEvent.MouseButtonPress,pos,button,button,modifiers)


def mouseMove(widget,pos,buttons=Qt.LeftButton):
    _send(widget,QEvent.MouseMove,pos,Qt.NoButton,buttons,Qt.NoModifier)


def mouseRelease(widget,button,modifiers=Qt.NoModifier,*,pos):
    _send(widget,QEvent.MouseButtonRelease,pos,button,Qt.NoButton,modifiers)


def mouseClick(widget,button,modifiers=Qt.NoModifier,pos=None):
    mousePress(widget,button,modifiers,pos=pos)
    mouseRelease(widget,button,modifiers,pos=pos)
