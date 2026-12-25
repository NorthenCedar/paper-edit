"""Per-window recovery, with atomic pointers to complete PDF generations."""
from pathlib import Path
import json,os,uuid
from PySide6.QtCore import QTimer,QLockFile
from PySide6.QtWidgets import QMessageBox
import pymupdf as pdf
from dataclasses import fields,replace
from engine import Block
import text_format

def atomic(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp')
    try:
        with tmp.open('wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def encode(b):
    data={f.name:getattr(b,f.name) for f in fields(Block)}
    for key in ('box','cell'):
        if data[key] is not None:data[key]=list(data[key])
    data['areas']=[list(a) for a in b.areas]
    data['members']=[(n,t,list(a)) for n,t,a in b.members]
    data['sections']=[encode(l) for l in b.sections]
    data['region_lines']=[encode(l) for l in b.region_lines]
    return data

def decode(data):
    data['sections']=tuple(decode(l) for l in data.get('sections',()))
    data['region_lines']=tuple(decode(l) for l in data.get('region_lines',()))
    for key in ('box','cell'):
        if data[key] is not None:data[key]=pdf.Rect(data[key])
    data['areas']=tuple(pdf.Rect(r) for r in data['areas'])
    data['members']=tuple((n,t,pdf.Rect(a)) for n,t,a in data['members'])
    data['styles']=tuple(tuple(r) for r in data['styles'])
    data['quad']=tuple(tuple(p) for p in data.get('quad',()))
    data['scan_grid']=tuple(data.get('scan_grid',()))
    return Block(**data)

class Journal:
    def __init__(self,host,root):
        self.host=host;self.root=Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        self.folder=self.root/uuid.uuid4().hex
        self.folder.mkdir()
        self.lock=self.claim(self.folder)
        if not self.lock:raise OSError('无法锁定恢复目录')
        self.timer=QTimer(host);self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)
        self.last=None;self.generation=0

    @staticmethod
    def claim(folder):
        if folder.is_symlink() or getattr(folder,'is_junction',lambda:False)():return None
        lock=QLockFile(str(folder/'owner.lock'));lock.setStaleLockTime(0)
        return lock if lock.tryLock(0) else None

    def schedule(self):
        if self.lock and not self.timer.isActive():self.timer.start(1400)

    def flush(self):
        self.timer.stop()
        if not self.lock:return
        h=self.host
        try:
            editing=h.active and not h.unchanged()
            if not h.doc or (h.raw is h.saved and not editing):
                self.clean();return
            state=dict(source=str(h.src.resolve()),index=h.index,mode=h.mode)
            if editing:
                state['draft']=dict(block=encode(h.sourceBlock()),
                                    target=list(h.active.box) if h._boxResized and not h.autoExpanded else None,text=h.box.toPlainText(),
                                    styles=text_format.styles(h.box),family=h.family.currentText(),match=h.scanMatch.choice,tuning=h.scanMatch.tuning,ink_range=h.scanMatch.selection,
                                    size=h.fontSize.value(),color=h.color,flow=h.flow.currentText(),
                                    background=h.bg.currentText(),align=h.alignment.currentIndex())
            generation=self.generation
            if self.last is not h.raw:
                generation=1-generation
                atomic(self.folder/f'page{generation}.pdf',h.raw)
            state['generation']=generation
            atomic(self.folder/'session.json',json.dumps(state,ensure_ascii=False,default=float).encode('utf8'))
            self.last=h.raw;self.generation=generation
            (self.folder/f'page{1-generation}.pdf').unlink(missing_ok=True)
            h.draftLabel.setText('恢复副本已更新')
        except Exception as e:
            h.draftLabel.setText('自动备份失败')
            h.status.setText('无法更新恢复副本，请先 Ctrl+S 另存。')
            h.draftLabel.setToolTip(str(e))
            self.timer.start(12000)

    @staticmethod
    def discard(folder):
        for name in ('session.json','page0.pdf','page1.pdf'):
            for suffix in ('','.tmp'):(folder/(name+suffix)).unlink(missing_ok=True)

    def clean(self):
        self.timer.stop();self.last=None
        self.host.draftLabel.setText('本地处理  ·  原件保留')
        try:self.discard(self.folder)
        except OSError:self.host.draftLabel.setText('旧恢复副本未清理')

    def close(self):
        self.clean()
        if self.lock:self.lock.unlock();self.lock=None
        try:self.folder.rmdir()
        except OSError:pass

    def load_state(self,folder):
        state=json.loads((folder/'session.json').read_text(encoding='utf8'))
        g=state['generation']
        if g not in (0,1):raise ValueError('无效恢复记录')
        raw=(folder/f'page{g}.pdf').read_bytes()
        with pdf.open(stream=raw,filetype='pdf') as d:
            if not 0<=state['index']<len(d):raise ValueError('恢复页码无效')
            d[state['index']].get_pixmap(matrix=pdf.Matrix(.1,.1))
        draft=state.get('draft')
        if draft:b=decode(draft['block'])
        h=self.host
        h.src=Path(state['source']);h.openedRaw=None;h.saved=None;h.back=[];h.forward=[]
        h.pages.clear();h.reset(raw,state['index']);h.setMode(state['mode'])
        if draft:
            h.begin(b)
            if h.scanMatch.primary and draft.get('match') in h.scanMatch.primary.choices:
                h.scanMatch.choice=draft['match']
            h.setInkTuning(draft.get('tuning'),refresh=False)
            selected=draft.get('ink_range')
            if (isinstance(selected,list) and len(selected)==2 and all(type(x)==int for x in selected)
                    and 0<=selected[0]<selected[1]<=text_format.qtpos(b.text,len(b.text))):
                h.scanMatch.selection=tuple(selected)
            if draft.get('target'):h.resizeActiveBox(pdf.Rect(draft['target']))
            h.syncing=True
            try:
                edited=replace(b,text=draft['text'],styles=draft['styles'])
                for widget in (h.inline,h.box):text_format.initialize(widget,edited)
            finally:h.syncing=False
            h.family.setCurrentText(draft['family']);h.fontSize.setValue(draft['size'])
            h.setColor(draft['color']);h.bg.setCurrentText(draft['background'])
            h.flow.setCurrentText(draft['flow']);h.alignment.setCurrentIndex(draft['align'])
            h.queue()
        h.status.setText('已恢复上次编辑，请核对并按 Ctrl+S 另存副本。')
        self.flush()

    def offer(self):
        folders=[f for f in self.root.iterdir() if len(f.name)==32 and all(c in '0123456789abcdef' for c in f.name)
                 and f!=self.folder and f.is_dir() and (f/'session.json').is_file()]
        for folder in sorted(folders,key=lambda f:f.stat().st_mtime,reverse=True):
            lock=self.claim(folder)
            if not lock:continue
            done=False
            try:
                data=json.loads((folder/'session.json').read_text(encoding='utf8'))
                dlg=QMessageBox(self.host);dlg.setWindowTitle('恢复上次编辑')
                dlg.setText('发现未正常关闭的文档\n'+Path(data['source']).name)
                dlg.setInformativeText(f"上次编辑到第 {data['index']+1} 页。恢复后请另存 PDF。")
                yes=dlg.addButton('恢复',QMessageBox.AcceptRole)
                no=dlg.addButton('丢弃副本',QMessageBox.DestructiveRole)
                dlg.addButton('稍后',QMessageBox.RejectRole);dlg.setDefaultButton(yes);dlg.exec()
                if dlg.clickedButton() is yes:
                    self.load_state(folder)
                    done=True
                    if self.last is self.host.raw:self.discard(folder)
                elif dlg.clickedButton() is no:self.discard(folder)
            except Exception as e:self.host.warn('恢复副本已保留。\n'+str(e))
            finally:
                lock.unlock()
                try:folder.rmdir()
                except OSError:pass
            if done:return True
        return False
