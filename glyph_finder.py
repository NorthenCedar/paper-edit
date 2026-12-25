"""Page-by-page recognition for missing Chinese glyphs in a scanned selection."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import cv2
from PySide6.QtCore import QTimer
from engine import recognize,render
from scan_match import han,_sample
from local_fonts import is_cjk

# Workers only receive independent RGB arrays. The editor thread owns the PDF.
_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='paper-glyph')


def additions(old,new):
    start=0
    while start<min(len(old),len(new)) and old[start]==new[start]:start+=1
    end=0
    while end<min(len(old),len(new))-start and old[-1-end]==new[-1-end]:end+=1
    return {c for c in new[start:len(new)-end] if han(c)}


def nearby(index,count):
    yield index
    for d in range(1,max(index+1,count-index)):
        if index-d>=0:yield index-d
        if index+d<count:yield index+d


class Finder:
    def __init__(self,editor):
        self.editor=editor
        self.timer=QTimer(editor)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.step)
        self.future=None
        self.reset()

    def reset(self):
        self.stop()
        self.pages={}
        self.letters={}

    def remember(self,number,blocks):
        rows=[r for r in blocks if r.score>=.92 and abs(r.angle)<1.8 and any(map(han,r.text))]
        self.pages[number]=rows
        self.letters[number]=set(''.join(r.text for r in rows))

    def stop(self):
        self.timer.stop()
        if self.future is not None:
            self.abort.set()
            self.future.cancel()
            self.future=None
        self.running=False
        self.current=None
        self.wanted=set()
        self.rows=deque()
        self.retry=None
        self.note=''

    def update(self):
        h=self.editor
        model=h.scanMatch
        if self.current is not model:
            self.stop()
            self.current=model
        if not model or not model.samples:return
        old=h.active.text;new=h.box.toPlainText()
        wanted=set()
        if (new!=old and len(new)<=3000 and h.matchButton.isEnabled()
                and model.choice is None and not h.inline.composing):
            wanted=additions(old,new)
        if wanted==self.wanted:return
        self.wanted=wanted
        self.rows.clear()
        self.retry=None
        self.order=nearby(h.index,len(h.doc))
        self.running=bool(self.missing())
        if self.running:
            self.timer.start(240)
            self.message('正在查找原字形，可继续输入或按当前效果应用。')
        elif self.future is None:
            self.timer.stop()
            self.finish()

    def missing(self):
        return {c for c in self.wanted if any(
            is_cjk(s.family) and self.current.glyph(s,c) is None
            for s in self.current.samples.values())}

    def message(self,note):
        h=self.editor
        if not h.job and not h.layoutBlocked and not h.pickingColor:
            h.status.setText(note)
            self.note=note

    def finish(self):
        self.running=False
        h=self.editor
        found=self.current.origins()
        pages=sorted({found[c]+1 for c in self.wanted if c in found})
        if pages:
            names='、'.join(map(str,pages[:5]))+(' 等' if len(pages)>5 else '')
            self.message(f'已复用第 {names} 页的字形 · Ctrl+Enter 应用')
        elif self.note and h.status.text()==self.note:
            self.message('未找到合适的原字形，已自动匹配字迹。' if self.missing() else 'Ctrl+Enter 应用，Esc 取消。')

    def step(self):
        h=self.editor
        if not h.active or self.current is not h.scanMatch:
            self.stop()
            return
        if self.future is not None:
            if not self.future.done():
                self.timer.start(60)
                return
            try:blocks=self.future.result()
            except Exception:blocks=[]
            self.future=None
            self.remember(self.number,blocks)
        if not self.running:
            self.finish()
            return
        if h.job or h.inline.composing or h.pending:
            self.timer.start(120)
            return
        needed=self.missing()
        if not needed:
            self.finish()
            return
        if self.rows:
            number,row=self.rows.popleft()
            try:
                sample=_sample(h.doc[number],row) if needed.intersection(row.text) else None
                added=sample and self.current.borrow(sample,needed,number,row.score)
            except (ValueError,RuntimeError,OSError,OverflowError,cv2.error):added=False
            # Recompose the draft as well as the exact preview. Saving
            # immediately afterwards must use that same set of masks.
            if added:h.queue()
            self.timer.start(30)
            return
        number=self.retry
        self.retry=None
        if number is None:
            number=next((n for n in self.order if n not in self.letters
                         or not self.letters[n].isdisjoint(needed)),None)
        if number is None:
            self.finish()
            return
        self.timer.start(15)
        try:
            if number not in self.pages:
                if number in h.visualCache:
                    self.remember(number,h.visualCache[number])
                else:
                    page=h.doc[number]
                    if not page.get_image_info():
                        self.remember(number,[])
                        return
                    scale=min(2.2,(4200000/max(page.rect.get_area(),1))**.5)
                    data=(*render(page,scale),page.rect)
                    self.number=number
                    self.abort=Event()
                    self.future=_pool.submit(recognize,*data,cancelled=self.abort.is_set)
                    self.message(f'正在第 {number+1} 页查找原字形 · 可继续输入或按当前效果应用')
                    self.retry=number
                    return
            blocks=[r for r in self.pages[number] if needed.intersection(r.text) and (number!=h.index or not any(
                        r.box.intersects(line.box) for line in h.active.region_lines or (h.active,)))]
            if number==h.index:blocks.sort(key=lambda r:abs(r.box.y0-h.active.box.y0))
            self.rows.extend((number,r) for r in blocks)
        except (ValueError,RuntimeError,OSError,OverflowError):
            self.remember(number,[])
