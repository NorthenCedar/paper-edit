"""Character formatting shared by the two editable surfaces."""
from PySide6.QtGui import QTextCursor,QTextCharFormat,QColor,QFont,QTextFormat
from PySide6.QtCore import Qt
import rich
import pymupdf as pdf
from PySide6.QtWidgets import QColorDialog,QLabel

def qtpos(text,n):return len(text[:n].encode('utf-16-le'))//2

def styles(editor):
    result=[];block=editor.document().begin();offset=0
    while block.isValid():
        it=block.begin()
        while not it.atEnd():
            frag=it.fragment()
            if frag.isValid():
                fmt=frag.charFormat();n=len(frag.text())
                bold=int(fmt.fontWeight()>=QFont.Bold)
                if fmt.fontItalic():bold|=rich.ITALIC
                if fmt.fontUnderline():bold|=rich.UNDERLINE
                if fmt.fontStrikeOut():bold|=rich.STRIKE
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
        if bold&rich.BOLD:fmt.setFontWeight(QFont.Bold)
        if bold&rich.ITALIC:fmt.setFontItalic(True)
        if bold&rich.UNDERLINE:fmt.setFontUnderline(True)
        if bold&rich.STRIKE:fmt.setFontStrikeOut(True)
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
    def selectedStyle(self,editor,cur,action):
        def marked(f):
            if action=='bold':return f.fontWeight()>=QFont.Bold
            if action=='italic':return f.fontItalic()
            if action=='underline':return f.fontUnderline()
            return f.fontStrikeOut()
        if not cur.hasSelection():return marked(editor.currentCharFormat())
        l,r=cur.selectionStart(),cur.selectionEnd()
        block=editor.document().findBlock(l)
        found=False
        while block.isValid() and block.position()<r:
            it=block.begin()
            while not it.atEnd():
                frag=it.fragment()
                if frag.position()<r and frag.position()+frag.length()>l:
                    if not marked(frag.charFormat()):return False
                    found=True
                it+=1
            block=block.next()
        return found
    def updateFormatButtons(self):
        if not self.active or self.syncing:return
        editor=self.selectionEditor()
        for name,button in self.styleButtons.items():
            button.setChecked(self.selectedStyle(editor,editor.textCursor(),name))
    def colorDialog(self):
        """Preview on the PDF copy only. One commit on OK, none on cancel."""
        if not self.active or getattr(self,'choosingInk',False) or self.pending:return
        from PySide6.QtCore import QTimer
        from decorations import ranges
        editor=self.selectionEditor()
        cur=editor.textCursor()
        base=self.color
        text=self.box.toPlainText()
        selected=cur.hasSelection()
        original=styles(self.box)
        flags=[(0,None)]*len(text)
        for a,b,f,c in original:flags[a:b]=[(f,c)]*(b-a)
        # QTextCursor counts UTF-16 units, while engine spans count code points.
        data=text.encode('utf-16-le')
        lo,hi=[len(data[:2*n].decode('utf-16-le','ignore')) for n in
               (cur.selectionStart(),cur.selectionEnd())]
        start=flags[lo][1] if lo<len(flags) and selected else None
        dlg=QColorDialog(QColor(base if start is None else start),self)
        dlg.setOption(QColorDialog.DontUseNativeDialog)
        dlg.setWindowTitle('选中文字的颜色' if selected else '文字颜色')
        excerpt=cur.selectedText().replace('\u2029',' ↵ ')
        caption=QLabel(dlg);caption.setTextFormat(Qt.PlainText)
        caption.setText(('已选  '+(excerpt if len(excerpt)<=38 else excerpt[:23]+'…'+excerpt[-12:]))
                        if selected else '预览当前文本框的字色')
        caption.setWordWrap(True)
        caption.setStyleSheet('padding:6px;background:#d6eddb;color:#155a33;border-radius:5px')
        dlg.layout().addWidget(caption)
        self.captureDraft()
        self.choosingInk=True
        self.inkPreview=None
        visible=self.inline.isVisible()
        if selected:
            mark=self.inline.textCursor()
            mark.setPosition(cur.anchor());mark.setPosition(cur.position(),QTextCursor.KeepAnchor)
            self.inline.setTextCursor(mark)
            self.inline.show()
        self.inline.viewport().update()
        pulse=QTimer(dlg);pulse.setSingleShot(True)
        def refresh():
            if not self.choosingInk or not self.active:return
            value=dlg.currentColor().rgb()&0xffffff
            if selected:
                paint=flags.copy()
                paint[lo:hi]=[(f,value) for f,c in flags[lo:hi]]
                self.inkPreview=(base,ranges(paint))
            else:self.inkPreview=(value,original)
            self.timer.stop()
            self.preview()
            self.inline.viewport().update()
        pulse.timeout.connect(refresh)
        def changed(_):
            if not pulse.isActive():pulse.start(32)
        dlg.currentColorChanged.connect(changed)
        # Keep the dialog off the edited line whenever the screen permits.
        dlg.adjustSize()
        area=self.screen().availableGeometry()
        at=self.inline.mapToGlobal(self.inline.cursorRect().center())
        x=area.left()+12 if at.x()>area.center().x() else area.right()-dlg.width()-12
        y=max(area.top()+12,min(area.bottom()-dlg.height()-42,at.y()-dlg.height()//2))
        dlg.move(x,y)
        accepted=False
        try:
            accepted=dlg.exec()
            value=dlg.selectedColor().rgb()&0xffffff if accepted else None
        finally:
            pulse.stop();self.choosingInk=False;self.inkPreview=None;dlg.deleteLater()
            self.inline.setVisible(visible)
            self.lastSurface=editor;editor.setTextCursor(cur);editor.setFocus()
            self.inline.viewport().update()
        if not self.active:return
        if accepted:
            if selected:self.applyStyle('color',value)
            else:self.setColor(value);self.queue()
        self.timer.stop()
        if self.unchanged():
            self.inline.setRows(self.originalRows)
            self.liveFrame=pdf.Rect(self.active.box)
            self.styleInline()
        self.preview()

    def applyStyle(self,action,color=None):
        if not self.active:return
        editor=self.selectionEditor()
        cur=editor.textCursor()
        if action=='color' and color is None:
            self.colorDialog();return
        fmt=QTextCharFormat()
        if action=='color':
            fmt.setForeground(QColor(color))
        elif action in ('bold','italic','underline','strike'):
            # Selection direction must not decide whether mixed formatting is set or removed.
            enabled=not self.selectedStyle(editor,cur,action)
            if action=='bold':fmt.setFontWeight(QFont.Bold if enabled else QFont.Normal)
            elif action=='italic':fmt.setFontItalic(enabled)
            elif action=='underline':fmt.setFontUnderline(enabled)
            else:fmt.setFontStrikeOut(enabled)
        if not cur.hasSelection():
            if action=='clear':editor.setCurrentCharFormat(fmt)
            else:editor.mergeCurrentCharFormat(fmt)
            self.lastSurface=editor
            editor.setFocus();self.updateFormatButtons()
            return
        self.syncing=True
        try:
            if action=='clear':cur.setCharFormat(fmt)
            else:cur.mergeCharFormat(fmt)
            sync(editor,self.box if editor is self.inline else self.inline)
        finally:self.syncing=False
        self.lastSurface=editor
        editor.setTextCursor(cur)
        if editor is self.inline:editor.show()
        editor.setFocus();self.pending='';self.updateFormatButtons();self.queue()
    def showSample(self,frame=None):
        if not self.active or not self.side.isVisible():return
        # Use the actual rendered page so reflow, glyphs and inpainting match export.
        frame=frame or self.active.cell or self.active.box
        page=self.page.rect;pic=self.previewPic;orig=self.base
        z=pic.width()/page.width
        clip=(frame+(-4,-3,4,3))&page
        rx,ry,rw,rh=round(clip.x0*z),round(clip.y0*z),max(1,round(clip.width*z)),max(1,round(clip.height*z))
        crop=pic.copy(rx,ry,rw,rh)
        before_crop=orig.copy(rx,ry,rw,rh) if orig is not None else crop
        changed=not self.unchanged()
        tuning_open=bool(getattr(self,'blurBtn',None) and self.blurBtn.isChecked())
        ht=46 if tuning_open else (70 if self.height()>765 else 44)
        self.sample.setFixedHeight(ht+6)
        self.liveCrop=crop
        self.beforeCrop=before_crop
        if hasattr(self.sample,'setPair'):
            self.sample.setPair(before_crop,crop,changed=changed)
        else:
            width=244;scale=self.devicePixelRatioF()
            thumb=crop.scaled(round(width*scale),round(ht*scale),Qt.KeepAspectRatio,Qt.SmoothTransformation)
            thumb.setDevicePixelRatio(scale)
            self.sample.setPixmap(thumb)
        if self.largeSample.isVisible():self.expandSample()
        self.sample.setVisible((self.height()>=760 or tuning_open) and (self.inline.isVisible() or tuning_open))

    def expandSample(self):
        if not self.active or not self.sample.isVisible():return
        dpr=self.devicePixelRatioF()
        width=min(self.scroll.width()-30,810)
        height=min(340,self.scroll.height()-40)
        lw=max(1.0,self.liveCrop.width()/dpr);lh=max(1.0,self.liveCrop.height()/dpr)
        sc=min(width/lw,height/lh)
        w_box=max(140,min(width,round(lw*sc)+14))
        h_box=max(64,min(height,round(lh*sc)+12))
        label=self.largeSample
        if hasattr(label,'setPair'):
            label.setPair(getattr(self,'beforeCrop',self.liveCrop),self.liveCrop,
                          changed=not self.unchanged(),
                          split=self.sample.splitRatio() if hasattr(self.sample,'splitRatio') else 0.5)
        else:
            thumb=self.liveCrop.scaled(round(width*dpr),round(height*dpr),Qt.KeepAspectRatio,Qt.SmoothTransformation)
            thumb.setDevicePixelRatio(dpr)
            label.setPixmap(thumb)
        label.resize(w_box,h_box)
        pos=self.sample.mapTo(self,self.sample.rect().center())
        label.move(self.side.mapTo(self,self.side.rect().topLeft()).x()-label.width()-8,
                   min(self.height()-label.height()-48,max(12,pos.y()-label.height()//2)))
        label.show();label.raise_()
