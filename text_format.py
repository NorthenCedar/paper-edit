"""Character formatting shared by the two editable surfaces."""
from PySide6.QtGui import QTextCursor,QTextCharFormat,QColor,QFont,QTextFormat
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QColorDialog

def qtpos(text,n):return len(text[:n].encode('utf-16-le'))//2

def styles(editor):
    result=[];block=editor.document().begin();offset=0
    while block.isValid():
        it=block.begin()
        while not it.atEnd():
            frag=it.fragment()
            if frag.isValid():
                fmt=frag.charFormat();n=len(frag.text())
                bold=fmt.fontWeight()>=QFont.Bold
                color=fmt.foreground().color().rgb()&0xffffff if fmt.hasProperty(QTextFormat.ForegroundBrush) else None
                if bold or color is not None:result.append((offset,offset+n,bold,color))
                offset+=n
            it+=1
        offset+=1;block=block.next()
    return tuple(result)

def initialize(editor,b):
    editor.clear()
    editor.setCurrentCharFormat(QTextCharFormat())
    editor.setPlainText(b.text)
    if not b.styles:return
    doc=editor.document()
    doc.setUndoRedoEnabled(False)
    cur=QTextCursor(doc)
    for l,r,bold,c in b.styles:
        cur.setPosition(qtpos(b.text,l));cur.setPosition(qtpos(b.text,r),QTextCursor.KeepAnchor)
        fmt=QTextCharFormat()
        if bold:fmt.setFontWeight(QFont.Bold)
        if c is not None:fmt.setForeground(QColor(c))
        cur.mergeCharFormat(fmt)
    doc.setUndoRedoEnabled(True)

def sync(src,dst):
    doc=dst.document()
    doc.setUndoRedoEnabled(False)
    try:
        cur=QTextCursor(doc);cur.select(QTextCursor.Document)
        original=QTextCursor(src.document());original.select(QTextCursor.Document)
        if original.hasSelection():cur.insertFragment(original.selection())
        else:cur.removeSelectedText();cur.setCharFormat(QTextCharFormat())
    finally:doc.setUndoRedoEnabled(True)

class Formats:
    def selectionEditor(self):
        if self.box.hasFocus():return self.box
        if self.inline.hasFocus():return self.inline
        return self.lastSurface
    def applyStyle(self,action,color=None):
        if not self.active:return
        editor=self.selectionEditor()
        cur=editor.textCursor()
        if not cur.hasSelection():
            if action=='color' and color is None:self.colorDialog();return
            cur.select(QTextCursor.Document)
            if not cur.hasSelection():return
        fmt=QTextCharFormat()
        if action=='color':
            if color is None:
                col=QColorDialog.getColor(QColor(self.color),self,'选中文字的颜色')
                if not col.isValid():return
                color=col.rgb()&0xffffff
            fmt.setForeground(QColor(color))
        elif action=='bold':
            fmt.setFontWeight(QFont.Normal if cur.charFormat().fontWeight()>=QFont.Bold else QFont.Bold)
        self.syncing=True
        try:
            if action=='clear':cur.setCharFormat(fmt)
            else:cur.mergeCharFormat(fmt)
            sync(editor,self.box if editor is self.inline else self.inline)
        finally:self.syncing=False
        self.lastSurface=editor
        editor.setTextCursor(cur)
        if editor is self.inline:editor.show()
        editor.setFocus();self.pending='';self.queue()
    def showSample(self,frame=None):
        if not self.active or not self.side.isVisible():return
        # Use the actual rendered page so reflow, glyphs and inpainting match export.
        frame=frame or self.active.cell or self.active.box
        page=self.page.rect;pic=self.previewPic
        z=pic.width()/page.width
        clip=(frame+(-4,-3,4,3))&page
        crop=pic.copy(round(clip.x0*z),round(clip.y0*z),max(1,round(clip.width*z)),max(1,round(clip.height*z)))
        width=244;ht=70 if self.height()>765 else 40
        self.sample.setFixedHeight(ht+6)
        scale=self.devicePixelRatioF()
        thumb=crop.scaled(round(width*scale),round(ht*scale),Qt.KeepAspectRatio,Qt.SmoothTransformation)
        thumb.setDevicePixelRatio(scale)
        self.sample.setPixmap(thumb)
        self.liveCrop=crop
        if self.largeSample.isVisible():self.expandSample()
        self.sample.setVisible(self.height()>730 and self.inline.isVisible())

    def expandSample(self):
        if not self.active or not self.sample.isVisible():return
        dpr=self.devicePixelRatioF()
        width=min(self.scroll.width()-30,810)
        height=min(340,self.scroll.height()-40)
        thumb=self.liveCrop.scaled(round(width*dpr),round(height*dpr),Qt.KeepAspectRatio,Qt.SmoothTransformation)
        thumb.setDevicePixelRatio(dpr)
        label=self.largeSample
        label.setPixmap(thumb)
        label.resize(round(thumb.width()/dpr)+12,round(thumb.height()/dpr)+12)
        pos=self.sample.mapTo(self,self.sample.rect().center())
        label.move(self.side.mapTo(self,self.side.rect().topLeft()).x()-label.width()-8,
                   min(self.height()-label.height()-48,max(12,pos.y()-label.height()//2)))
        label.show();label.raise_()
