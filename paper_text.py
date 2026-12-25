"""Map Qt UTF-16 cursor positions to the visible PDF, without re-typesetting on focus."""
from dataclasses import dataclass
from PySide6.QtCore import Qt,QRectF,QPoint
from PySide6.QtGui import QPainter,QColor,QPen,QTextCursor
from PySide6.QtWidgets import QPlainTextEdit
from engine import pdf,font,faces
from text_format import qtpos

@dataclass
class Row:
    top:float
    bottom:float
    stops:list

def trailing_line(h):
    """A newline has a cursor position before there is ink to measure."""
    rows=h.inline.rows
    text=h.box.toPlainText()
    if not rows or not text.endswith('\n') or h.active.cell is not None:return False
    end=qtpos(text,len(text))
    last=rows[-1]
    if last.stops[-1][0]!=end-1:return False
    step=h.active.leading*h.fontSize.value()
    bottom=last.bottom+step
    if bottom>h.page.rect.y1:return False
    h.liveFrame.y1=max(h.liveFrame.y1,bottom+.5)
    h.inline.setRows(rows+[Row(last.top+step,bottom,[(end,rows[0].stops[0][1])])])
    return True

def scan_row(page,b,text,rect,start=0):
    """Measure visible ink, excluding blank padding in a dragged rectangle."""
    from engine import render,ink_mask
    import numpy as np
    import glyph_cutout
    if not text.strip() or '\n' in text or rect.is_empty:return None
    # Our own invisible text layer stores exact advances, including mixed Latin/CJK
    # suffixes. A proportional OCR estimate can cut into a neighbouring character.
    if b.source.startswith('PaperScan:'):
        chars=[c for g in page.get_text('rawdict',flags=0,clip=rect+(-1,-1,1,1))['blocks']
               for line in g.get('lines',()) for span in line['spans'] if not span.get('alpha',255)
               for c in span['chars']]
        if chars and ''.join(c['c'] for c in chars)==text:
            edges=[c['origin'][0] for c in chars]+[chars[-1]['bbox'][2]]
            if all(a<b for a,b in zip(edges,edges[1:])):
                return _ink_row(text,start,edges,rect.y0,rect.y1,0,0,1,rect)
    arr,z,x,y=render(page,min(6.,1850/max(1,rect.width)),rect)
    if min(arr.shape[:2])<5:return None
    mask,_=ink_mask(arr)
    ys,xs=np.where(mask>0)
    if len(xs)<6 or len(xs)>.60*mask.size:return None
    left,right=np.percentile(xs,[.2,99.8]);right+=1
    top,bottom=np.percentile(ys,[.25,99.75]);bottom+=1
    if right<=left+2:return None
    if b.scan_grid and b.text==text and not b.source.startswith('PaperScan:'):
        origin,pitch=b.scan_grid
        # The last punctuation cell can extend beyond the OCR ink rectangle.
        stops=[(start+i,origin+i*pitch) for i in range(len(text)+1)]
        return Row(max(rect.y0,(y+top-1)/z),min(rect.y1,(y+bottom+1)/z),stops)
    seg=glyph_cutout.segment_glyphs(arr,text) if len(text)<=80 else None
    indices=[i for i,c in enumerate(text) if not c.isspace()]
    if seg and len(seg[0])==len(indices):
        glyphs=seg[0]
        # Position word spaces between actual neighboring ink edges.
        edges={indices[0]:glyphs[0]['x0'],indices[-1]+1:glyphs[-1]['x1']}
        for a,bb,l,r in zip(indices,indices[1:],glyphs,glyphs[1:]):
            if bb==a+1:edges[bb]=(l['x1']+r['x0'])/2
            else:
                for k in range(a+1,bb+1):
                    edges[k]=l['x1']+(r['x0']-l['x1'])*(k-a-1)/(bb-a-1)
        if len(edges)==len(text)+1:
            return _ink_row(text,start,[edges[i] for i in range(len(text)+1)],top,bottom,x,y,z,rect)
    widths=[max(.01,font(b.family).text_length(c,fontsize=1)) for c in text]
    edges=[left]+list(left+np.cumsum(widths)*(right-left)/sum(widths))
    # Long or touching rows may not segment into individual glyphs. The
    # rightmost ink of a CJK stop is well short of its full advance. Locate
    # its own gap before estimating the other stops, or we'd cut into a Hanzi.
    if len(text)>1 and text[-1] in '。，、！？：；' and not text[-2].isspace():
        em=b.size*z
        active=(mask>0).sum(axis=0)>=max(1,.035*em)
        spans=np.flatnonzero(np.diff(np.r_[0,active,0])).reshape(-1,2)
        if len(spans)>=2:
            prev=spans[-2,1]
            a,end=spans[-1]
            if (.04*em<=end-a<=.6*em and 1<=a-prev<.75*em
                    and end>mask.shape[1]-1.5*em and prev>left):
                cut=(prev+a)/2
                edges=[left]+list(left+np.cumsum(widths[:-1])*(cut-left)/sum(widths[:-1]))+[end]
    return _ink_row(text,start,edges,top,bottom,x,y,z,rect)


def _ink_row(text,start,edges,top,bottom,x,y,z,rect):
    stops=[];pos=start
    for n,u in enumerate(edges):
        if n:pos+=1+(ord(text[n-1])>65535)
        stops.append((pos,max(rect.x0,min(rect.x1,float((u+x)/z)))))
    return Row(max(rect.y0,float((y+top-1)/z)),min(rect.y1,float((y+bottom+1)/z)),stops)


def positions(page,b,tails=None):
    rows=[]
    boxes=b.members or ((0,b.text,b.box),)
    chars=[]
    if b.kind=='text':
        type3=faces.type3_names(page)
        for group in page.get_text('rawdict',flags=0,clip=b.box+(-3,-3,3,3))['blocks']:
            for line in group.get('lines',()):
                for s in line['spans']:
                    if not s.get('alpha',255) and s['font'] not in type3:continue
                    for ch in s['chars']:
                        if ch.get('synthetic') and s['font'].startswith('PaperOutline'):continue
                        chars.append((pdf.Rect(ch['bbox']),ch['c']))
    for idx,(start,t,r) in enumerate(boxes):
        if tails and idx in tails:
            top,bottom,stops=tails[idx]
            offset=qtpos(b.text,start)
            rows.append(Row(top,bottom,[(offset+n,x) for n,x in stops]))
            continue
        if not t:
            rows.append(Row(r.y0,r.y1,[(qtpos(b.text,start),r.x0)]))
            continue
        source=b.region_lines[idx] if idx<len(b.region_lines) else b
        if b.kind=='ocr':
            # A single dragged frame can be wider than the detected line.
            # Measure exactly the same pixels as the subsequent fixed-line edit.
            ink_rect=source.box if source.text==t and not b.members else r
            row=scan_row(page,source,t,ink_rect,qtpos(b.text,start))
            if row:
                rows.append(row)
                continue
        pieces=sorted(((c,ch) for c,ch in chars if (c&r).get_area()>.5*c.get_area()),key=lambda item:item[0].x0)
        # Paragraph assembly strips row separators. Discard only matching padding,
        # preserving the real PDF stops (in particular the gap after a list marker).
        if len(pieces)>len(t):
            if not t[-1:].isspace():
                while len(pieces)>len(t) and pieces[-1][1].isspace():pieces.pop()
            if not t[:1].isspace():
                while len(pieces)>len(t) and pieces[0][1].isspace():pieces.pop(0)
        rects=[c for c,_ in pieces]
        if len(rects)==len(t):
            edges=[c.x0 for c in rects]+[rects[-1].x1]
        else:
            widths=[font(source.family).text_length(c,fontsize=1) for c in t]
            ratio=r.width/max(.001,sum(widths))
            edges=[r.x0]
            for w in widths:edges.append(edges[-1]+w*ratio)
        n=qtpos(b.text,start)
        stops=[(n,edges[0])]
        for x,ch in zip(edges[1:],t):
            n+=1+(ord(ch)>65535);stops.append((n,x))
        rows.append(Row(r.y0,r.y1,stops))
    return rows

def preview_rows(page,frame,text,expected):
    """Read actual advances from the edited PDF. Use Qt if a row can't be mapped."""
    if not text.strip() or not expected:return []
    lines=[]
    from scan_match import layers,stamped
    scan_layers=layers(page)
    type3=faces.type3_names(page)
    for group in page.get_text('rawdict',flags=0,clip=frame+(-2,-4,2,4))['blocks']:
        for line in group.get('lines',()):
            for span in line['spans']:
                if not span.get('alpha',255) and span['font'] not in type3 and not stamped([span],scan_layers):continue
                for ch in span['chars']:
                    r=pdf.Rect(ch['bbox'])
                    if not frame.contains((r.tl+r.br)*.5):continue
                    y=ch['origin'][1]
                    row=next((a for a in lines if abs(a[0]-y)<.7),None)
                    if row is None:
                        row=(y,[]);lines.append(row)
                    row[1].append((r,ch['c']))
    if len(lines)!=expected:return []
    rows=[];i=0
    for y,chars in sorted(lines,key=lambda v:v[0]):
        chars.sort(key=lambda v:v[0].x0)
        stops=[]
        for r,c in chars:
            while i<len(text) and text[i].isspace() and not c.isspace():i+=1
            if i==len(text):return []
            if (text[i]!=c and not (text[i].isspace() and c.isspace())
                    and c!='\ufffd' and not (c in '•·' and text[i]=='.')):return []
            stops.append((qtpos(text,i),r.x0));i+=1
        stops.append((qtpos(text,i),chars[-1][0].x1))
        rows.append(Row(min(r.y0 for r,c in chars),max(r.y1 for r,c in chars),stops))
    return rows if not text[i:].strip() else []

class PaperInput:
    """Qt owns input, IME, clipboard and undo. The underlying sheet owns the glyphs."""
    rows=()
    composing=False
    preedit=""
    dragging=False
    def setupCaret(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        self.caretOn=True
        self.blink=QTimer(self)
        self.blink.timeout.connect(self.tickCaret)
        self.blinkInterval=QApplication.cursorFlashTime()//2
        self.cursorPositionChanged.connect(self.refreshCaret)
        self.selectionChanged.connect(self.refreshCaret)
    def refreshCaret(self):
        self.caretOn=True
        if self.mapped() and self.hasFocus() and self.blinkInterval>0:
            self.blink.start(self.blinkInterval)
        else:
            self.blink.stop()
        # Qt normally invalidates just the native layout's cursor rect. Our
        # cursor is in PDF coordinates, so invalidate the custom overlay instead.
        self.viewport().update()
    def tickCaret(self):
        if not self.hasFocus() or not self.mapped():
            self.blink.stop()
            return
        self.caretOn=not self.caretOn
        self.viewport().update()
    def focusInEvent(self,e):
        super().focusInEvent(e)
        if hasattr(self,'blink'):self.refreshCaret()
    def focusOutEvent(self,e):
        super().focusOutEvent(e)
        if hasattr(self,'blink'):self.refreshCaret()
    def setRows(self,rows):
        self.rows=rows
        self.refreshCaret()
    def mapped(self):
        return bool(self.rows)
    def local(self,x,y):
        h=self.parentWidget().host
        delta=self.viewport().mapTo(h.paper,QPoint())
        return x*h.z-delta.x(),y*h.z-delta.y()
    def cursorForPosition(self,pt):
        if not self.mapped():return super().cursorForPosition(pt)
        row=min(self.rows,key=lambda a:abs(self.local(0,(a.top+a.bottom)*.5)[1]-pt.y()))
        n=min(row.stops,key=lambda t:abs(self.local(t[1],0)[0]-pt.x()))[0]
        cur=self.textCursor();cur.setPosition(min(n,self.document().characterCount()-1))
        return cur
    def cursorRect(self,*args):
        if not self.mapped():return super().cursorRect(*args)
        n=(args[0] if args else self.textCursor()).position()
        if n in self.softBreaks():n+=1
        row=min(reversed(self.rows),key=lambda a:max(a.stops[0][0]-n,n-a.stops[-1][0],0))
        x=min(row.stops,key=lambda p:abs(p[0]-n))[1]
        l,t=self.local(x,row.top);_,b=self.local(x,row.bottom)
        l=max(0,min(round(l),self.viewport().width()-2))
        return QRectF(l,t,1,b-t).toAlignedRect()
    def inputMethodQuery(self,query):
        if self.mapped() and query==Qt.ImCursorRectangle:return self.cursorRect()
        return super().inputMethodQuery(query)
    def inputMethodEvent(self,e):
        # Qt owns the composition, but its document has different line breaks.
        # Keep the PDF surface and draw only the transient IME string over it.
        self.preedit=e.preeditString()
        self.composing=bool(self.preedit)
        super().inputMethodEvent(e)
        if self.rows:
            self.refreshCaret()
            self.parentWidget().update()
    def mousePressEvent(self,e):
        if not self.mapped() or e.button()!=Qt.LeftButton:return super().mousePressEvent(e)
        self.dragging=True
        cur=self.cursorForPosition(e.pos())
        if e.modifiers()&Qt.ShiftModifier:
            anchor=self.textCursor()
            anchor.setPosition(cur.position(),QTextCursor.KeepAnchor);cur=anchor
        self.setTextCursor(cur);e.accept()
    def mouseDoubleClickEvent(self,e):
        if not self.mapped():return super().mouseDoubleClickEvent(e)
        self.dragging=False
        cur=self.cursorForPosition(e.pos());cur.select(QTextCursor.WordUnderCursor)
        self.setTextCursor(cur);e.accept()
    def mouseMoveEvent(self,e):
        if not self.dragging:return super().mouseMoveEvent(e)
        cur=self.textCursor()
        cur.setPosition(self.cursorForPosition(e.pos()).position(),QTextCursor.KeepAnchor)
        self.setTextCursor(cur);e.accept()
    def mouseReleaseEvent(self,e):
        if not self.dragging:return super().mouseReleaseEvent(e)
        self.mouseMoveEvent(e);self.dragging=False
    def softBreaks(self):
        layout=getattr(self.parentWidget().host,'scanLayout',None)
        return layout.soft if layout and self.mapped() else ()
    def keyPressEvent(self,e):
        key=e.key()
        soft=self.softBreaks()
        if soft and key in (Qt.Key_Backspace,Qt.Key_Delete) and not e.modifiers():
            cur=self.textCursor()
            n=cur.position()
            if not cur.hasSelection() and (n-1 if key==Qt.Key_Backspace else n) in soft:
                # A former scan line break now has zero width. Delete the
                # adjacent visible character with it in one undoable edit.
                op=QTextCursor.Left if key==Qt.Key_Backspace else QTextCursor.Right
                cur.movePosition(op,QTextCursor.KeepAnchor,2)
                cur.removeSelectedText();self.setTextCursor(cur);e.accept();return
        if (self.mapped() and key in (Qt.Key_Left,Qt.Key_Right) and
                not e.modifiers()&(Qt.AltModifier|Qt.MetaModifier)):
            cur=self.textCursor()
            left=key==Qt.Key_Left
            shift=e.modifiers()&Qt.ShiftModifier
            if cur.hasSelection() and not shift and not e.modifiers()&Qt.ControlModifier:
                cur.setPosition(cur.selectionStart() if left else cur.selectionEnd())
            else:
                op=QTextCursor.Left if left else QTextCursor.Right
                if e.modifiers()&Qt.ControlModifier:
                    op=QTextCursor.WordLeft if left else QTextCursor.WordRight
                cur.movePosition(op,QTextCursor.KeepAnchor if shift else QTextCursor.MoveAnchor)
                if cur.position() in soft:
                    cur.movePosition(QTextCursor.Left if left else QTextCursor.Right,
                                     QTextCursor.KeepAnchor if shift else QTextCursor.MoveAnchor)
            self.setTextCursor(cur);self.refreshCaret();e.accept();return
        if self.mapped() and key in (Qt.Key_Up,Qt.Key_Down,Qt.Key_Home,Qt.Key_End) and not e.modifiers()&Qt.ControlModifier:
            cur=self.textCursor();n=cur.position()
            row=min(reversed(self.rows),key=lambda a:max(a.stops[0][0]-n,n-a.stops[-1][0],0))
            if key==Qt.Key_Home:pos=row.stops[0][0]
            elif key==Qt.Key_End:pos=row.stops[-1][0]
            else:
                i=self.rows.index(row)+(1 if key==Qt.Key_Down else -1)
                if not 0<=i<len(self.rows):return
                x=min(row.stops,key=lambda p:abs(p[0]-n))[1]
                pos=min(self.rows[i].stops,key=lambda p:abs(p[1]-x))[0]
            cur.setPosition(pos,QTextCursor.KeepAnchor if e.modifiers()&Qt.ShiftModifier else QTextCursor.MoveAnchor)
            self.setTextCursor(cur);e.accept();return
        super().keyPressEvent(e)
    def paintEvent(self,e):
        h=self.parentWidget().host
        if not self.mapped():
            if h.inkPreview is not None and not h.layoutBlocked and not h.job:return
            return super().paintEvent(e)
        cur=self.textCursor()
        p=QPainter(self.viewport())
        if cur.hasSelection():
            for row in self.rows:
                a,b=cur.selectionStart(),cur.selectionEnd()
                if a>=row.stops[-1][0] or b<=row.stops[0][0]:continue
                l=min(row.stops,key=lambda q:abs(q[0]-a))[1]
                r=min(row.stops,key=lambda q:abs(q[0]-b))[1]
                x,y=self.local(l,row.top);u,v=self.local(r,row.bottom)
                if h.choosingInk:
                    p.setPen(QColor('#238752'));p.drawRect(QRectF(x,y,u-x,v-y).adjusted(.5,.5,-.5,-.5))
                else:p.fillRect(QRectF(x,y,u-x,v-y),QColor(40,142,87,72))
        if not self.composing and not cur.hasSelection() and self.hasFocus() and self.caretOn:
            p.setPen(QPen(QColor('#175b38'),1.2))
            rect=self.cursorRect();p.drawLine(rect.topLeft(),rect.bottomLeft())
        p.end()
    def compositionRect(self):
        # This is transient UI geometry. Do not touch the PDF frame or draft.
        sheet=self.parentWidget()
        h=sheet.host
        rect=self.cursorRect().translated(self.viewport().mapTo(sheet,QPoint()))
        fm=self.fontMetrics()
        bounds=QRectF(self.viewport().rect()).translated(self.viewport().mapTo(sheet,QPoint()))
        if h.active.cell is None:
            bounds.setRight(max(bounds.right(),sheet.width()-8))
        else:
            bounds.adjust(2,1,-2,-1)
        width=min(bounds.width(),fm.horizontalAdvance(self.preedit)+6)
        height=min(bounds.height(),fm.height())
        left=max(bounds.left(),min(rect.left(),bounds.right()-width))
        top=max(bounds.top(),min(rect.top(),bounds.bottom()-height))
        if left<rect.left()-1 or self.textCursor().position()<self.document().characterCount()-1:
            if rect.top()-height-1>=bounds.top():top=rect.top()-height-1
            elif rect.bottom()+height+1<=bounds.bottom():top=rect.bottom()+1
            elif h.active.cell is not None:
                # A single-line cell often has room for compact pinyin in
                # its padding, but not for a second full-size row.
                above=rect.top()-bounds.top()-2
                below=bounds.bottom()-rect.bottom()-2
                if max(above,below)>=10:
                    height=max(above,below)
                    top=bounds.top() if above>below else rect.bottom()+2
                elif bounds.right()-rect.left()>=24:
                    left=rect.left()
                    width=bounds.right()-left
        return QRectF(left,top,width,height)

    def paintComposition(self,p):
        if not self.preedit:return
        area=self.compositionRect()
        if area.width()<5 or area.height()<3:return
        p.save()
        p.setClipRect(area,Qt.IntersectClip)
        f=self.font()
        fm=self.fontMetrics()
        if fm.height()>area.height():
            f.setPixelSize(max(5,int(f.pixelSize()*area.height()/fm.height())))
        p.setFont(f)
        p.fillRect(area,QColor(247,251,247))
        p.setPen(QColor('#185633'))
        p.drawText(area.adjusted(2,0,-1,0),Qt.AlignVCenter|Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.preedit,Qt.ElideLeft,max(1,int(area.width())-3)))
        p.drawLine(area.bottomLeft()-QPoint(0,1),area.bottomRight()-QPoint(0,1))
        p.restore()
