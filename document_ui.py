"""Document tools kept separate from the paper editor."""
from time import monotonic
from PySide6.QtWidgets import (QSizePolicy,QVBoxLayout,QFrame,QHBoxLayout,QPushButton,QLabel,QLineEdit,QFileDialog,QMessageBox,
                               QMenu,QInputDialog,QCheckBox)
from PySide6.QtCore import Qt,QTimer,QRectF,QPoint
from PySide6.QtGui import QPixmap,QPen,QColor
from engine import pdf
import document_ops as ops
import visual_search as visual
import search_review

class Tools:
    def buildDocumentTools(self,top,v,btn,decorate):
        self.picture=None;self.searchItems=[];self.searchPos=-1;self.searchKey=None
        self.findButton=decorate(btn(' 查找',lambda:self.findOpen(False),'border','查找 Ctrl+F，替换 Ctrl+H'),'search')
        self.pictureButton=decorate(btn(' 插图',self.pictureMenu,'border','插入图片、签名或透明印章'),'image')
        self.manageButton=decorate(btn(' 页面',self.pageMenu,'border','旋转、导出、增删、复制、移动或插入 PDF'),'sheets')
        for item in (self.findButton,self.pictureButton,self.manageButton):top.addWidget(item)
        self.pages.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pages.customContextMenuRequested.connect(self.thumbMenu)
        self.searchFrame=QFrame();self.searchFrame.setObjectName('search')
        self.searchFrame.setStyleSheet('QFrame#search{background:#f5f5ef;border-bottom:1px solid #d9dcd4} QLineEdit{font-size:14px;background:white;border:1px solid #ccd4cb;padding:6px;border-radius:6px} QLineEdit:focus{border-color:#28733d} QPushButton{padding:4px 6px}')
        v.addWidget(self.searchFrame)
        outer=QVBoxLayout(self.searchFrame);outer.setContentsMargins(17,6,17,7);outer.setSpacing(4)
        line=QHBoxLayout();outer.addLayout(line);line.setSpacing(5)
        self.visualCache={};self.visualJob=None;self.visualClosing=False
        self.visualOn=QCheckBox('识别扫描件、图片和转曲字')
        self.visualOn.setChecked(True)
        self.visualOn.setToolTip('本地识别，结果只在当前文档中缓存。取消勾选可停止全文识别。')
        self.visualOn.toggled.connect(self.delaySearch)
        self.searchNote=QLabel('');self.searchNote.setObjectName('message')
        self.searchNote.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.searchNote.setTextFormat(Qt.PlainText)
        self.searchRequest=None;self.searching=False;self.searchResume=None;self.failedPages=[]
        self.scanTimer=QTimer(self);self.scanTimer.setSingleShot(True);self.scanTimer.timeout.connect(self.scanNext)

        self.needle=QLineEdit();self.needle.setPlaceholderText('查找文字')
        self.repl=QLineEdit();self.repl.setPlaceholderText('替换为，留空删除')
        self.counter=QLabel('0 / 0');self.counter.setMinimumWidth(57)
        self.caseSensitive=QCheckBox('区分大小写')
        self.replaceOne=btn('替换',lambda:self.replaceFound(False),'border')
        self.replaceAll=btn('全部替换',lambda:self.replaceFound(True),'border')
        self.replToggle=btn('替换',self.showReplace,'border','展开替换选项')
        self.upMatch=btn('↑',lambda:self.findStep(-1),'border','上一处 · Shift+F3')
        self.downMatch=btn('↓',lambda:self.findStep(1),'border','下一处 · F3')
        for item in (self.needle,self.counter,self.upMatch,self.downMatch,self.replToggle,
                     self.repl,self.replaceOne,self.replaceAll,btn('×',self.closeFind,tip='关闭查找 · Esc')):
            line.addWidget(item,1 if item in (self.needle,self.repl) else 0)
        options=QHBoxLayout();options.setSpacing(16);outer.addLayout(options)
        options.addWidget(self.caseSensitive);options.addWidget(self.visualOn);options.addWidget(self.searchNote,1)
        self.searchFrame.hide()
        self.searchTimer=QTimer(self);self.searchTimer.setSingleShot(True)
        self.searchTimer.timeout.connect(self.runSearch)
        self.searchBatch=QTimer(self);self.searchBatch.setSingleShot(True)
        self.searchBatch.timeout.connect(self.continueSearch)
        self.needle.textChanged.connect(self.delaySearch)
        self.caseSensitive.toggled.connect(self.delaySearch)
        self.needle.returnPressed.connect(lambda:self.findStep(1))
        self.repl.returnPressed.connect(lambda:self.replaceFound(False))

    def clearTransient(self):
        self.visualCache={};self.searchResume=None
        self.picture=None;self.picturePixmap=None;self.searchItems=[];self.searchPos=-1;self.searchKey=None
        if self.searchFrame.isVisible():self.delaySearch()
    def thumbMenu(self,pos):
        item=self.pages.itemAt(pos)
        if item is not None:
            dest=self.pages.row(item)
            self.finishThen(lambda:self.menuFor(dest,self.pages.viewport().mapToGlobal(pos)))
    def pageMenu(self):
        self.finishThen(lambda:self.menuFor(self.index,self.manageButton.mapToGlobal(QPoint(0,self.manageButton.height()))))
    def selectedPageIndices(self,fallback):
        rows=sorted({idx.row() for idx in self.pages.selectedIndexes()})
        return rows if rows and fallback in rows else [fallback]
    def menuFor(self,i,pt):
        selected=self.selectedPageIndices(i)
        multi=len(selected)>1
        menu=QMenu(self)
        menu.setStyleSheet('QMenu{background:#faf9f5;border:1px solid #ccd2cc;padding:5px} QMenu::item{padding:7px 16px;border-radius:4px} QMenu::item:selected{background:#e2eee4;color:#165a33}')
        menu.addSection(f'已选 {len(selected)} 页' if multi else f'第 {i+1} 页')
        for key,label in [('before','在前面插空白页'),('after','在后面插空白页'),('import','在后面插入 PDF…'),('copy','复制本页'),
                          ('rot_cw','顺时针旋转 90°' + (f'（{len(selected)} 页）' if multi else '')),
                          ('rot_ccw','逆时针旋转 90°' + (f'（{len(selected)} 页）' if multi else '')),
                          ('export_img','导出本页为高清图片…'),
                          ('extract','提取所选页为新 PDF…' if multi else '提取本页为新 PDF…'),
                          ('prev','向前移一页'),('next','向后移一页'),('move','移至指定页…'),
                          ('delete',f'删除所选 {len(selected)} 页…' if multi else '删除本页…')]:
            if key in ('rot_cw','export_img','prev','delete'):menu.addSeparator()
            item=menu.addAction(label)
            disabled=((key=='prev' and i==0) or (key=='next' and i==len(self.doc)-1)
                      or (key=='move' and len(self.doc)==1)
                      or (key=='delete' and len(selected)>=len(self.doc)))
            item.setEnabled(not disabled)
            item.triggered.connect(lambda _,k=key,sel=selected:self.pageAction(k,i,selected=sel))
        menu.exec(pt);menu.deleteLater()
    def pageAction(self,key,i,target=None,selected=None):
        if self.busy:return
        if self.active:
            self.finishThen(lambda:self.pageAction(key,i,target,selected));return
        sel=selected or [i]
        if key in ('rot_cw','rot_ccw'):
            try:
                raw,dest=ops.rotate_pages(self.raw,sel,90 if key=='rot_cw' else -90)
                self.commit(raw,dest)
                self.toastMsg(f'已旋转 {len(sel)} 页（Ctrl+Z 撤销）')
            except Exception as e:self.warn(e)
            return
        if key=='export_img':
            path,_=QFileDialog.getSaveFileName(self,'导出页面为图片',str(self.src.parent/(f'{self.src.stem}-第{i+1}页.png')),'PNG 图片 (*.png);;JPEG 图片 (*.jpg)')
            if path:
                try:
                    ops.export_page_image(self.raw,i,path,scale=3.0)
                    self.toastMsg('已导出高清图片：'+path.split('\\')[-1].split('/')[-1])
                except Exception as e:self.warn(e)
            return
        if key=='extract':
            suffix=f'第{sel[0]+1}-{sel[-1]+1}页' if len(sel)>1 else f'第{sel[0]+1}页'
            path,_=QFileDialog.getSaveFileName(self,'提取页面为新 PDF',str(self.src.parent/(f'{self.src.stem}-{suffix}.pdf')),'PDF 文件 (*.pdf)')
            if path:
                if not path.lower().endswith('.pdf'):path+='.pdf'
                try:
                    ops.extract_pages(self.raw,sel,path)
                    self.toastMsg(f'已提取 {len(sel)} 页到新 PDF')
                except Exception as e:self.warn(e)
            return
        if key=='delete':
            msg=f'删除所选 {len(sel)} 页？可用 Ctrl+Z 撤销。' if len(sel)>1 else f'删除第 {i+1} 页？可用 Ctrl+Z 撤销。'
            if QMessageBox.question(self,'删除页面',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            if len(sel)>1:
                try:
                    raw,dest=ops.delete_pages(self.raw,sel)
                    self.commit(raw,dest)
                    self.pages.scrollToItem(self.pages.item(dest))
                    self.toastMsg(f'已删除 {len(sel)} 页，剩余 {len(self.doc)} 页')
                except Exception as e:self.warn(e)
                return
        if key in ('prev','next'):target=i+(-1 if key=='prev' else 1);key='move'
        if key=='move' and target is None:
            value,ok=QInputDialog.getInt(self,'移动页面',f'将第 {i+1} 页移至',i+1,1,len(self.doc))
            if not ok:return
            target=value-1
        if key=='import' and target is None:
            target,_=QFileDialog.getOpenFileName(self,'插入 PDF',str(self.src.parent),'PDF (*.pdf)')
            if not target:return
        try:
            raw,dest=ops.page_edit(self.raw,i,key,target)
            if raw is self.raw:return
            self.commit(raw,dest)
            self.pages.scrollToItem(self.pages.item(dest))
            self.status.setText(f'当前第 {dest+1} 页，共 {len(self.doc)} 页。Ctrl+Z 撤销。')
        except Exception as e:self.warn(e)

    def pictureMenu(self):
        if self.active:self.finishThen(self.pictureMenu);return
        import stamps
        menu=QMenu(self)
        menu.setStyleSheet('QMenu{background:#faf9f5;border:1px solid #ccd2cc;padding:5px} QMenu::item{padding:7px 16px;border-radius:4px} QMenu::item:selected{background:#e2eee4;color:#165a33}')
        a1=menu.addAction('插入本地图片…'); a1.triggered.connect(self.pickPicture)
        a2=menu.addAction('导入签名 / 印章（自动去白底）…'); a2.triggered.connect(self.importStamp)
        saved=stamps.list_stamps(self.dataDir())
        if saved:
            menu.addSeparator()
            menu.addSection('本地签名 / 印章库')
            for p in saved[:12]:
                act=menu.addAction(p.stem)
                act.triggered.connect(lambda _,sp=str(p):self.armPicture(sp))
            sub=menu.addMenu('删除已存图章')
            for p in saved[:12]:
                dact=sub.addAction('删除  '+p.stem)
                dact.triggered.connect(lambda _,sp=p:self.removeStamp(sp))
        menu.exec(self.pictureButton.mapToGlobal(QPoint(0,self.pictureButton.height())))
        menu.deleteLater()
    def importStamp(self):
        if self.active:self.finishThen(self.importStamp);return
        import stamps
        path,_=QFileDialog.getOpenFileName(self,'选择签名或印章图片',str(self.src.parent),'图片 (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)')
        if not path:return
        try:
            pic=stamps.extract_stamp(path)
            name,ok=QInputDialog.getText(self,'保存到图章库','已自动去除白底。输入名称保存到常用签名/印章库（取消则仅本次使用）：',text=ops.pdf.Path(path).stem if hasattr(ops.pdf,'Path') else __import__('pathlib').Path(path).stem)
            if ok and name.strip():
                stamps.save_stamp(self.dataDir(),name.strip(),pic[0])
                self.toastMsg(f'已保存图章「{name.strip()}」，点击纸面放置')
            pm=QPixmap(); pm.loadFromData(pic[0])
            self.closeFind(); self.setMode(0)
            self.picture=pic; self.picturePixmap=pm; self.picturePoint=None
            self.status.setText('透明签名/印章已就绪：单击放置，或拖框缩放。Esc 取消。')
            self.paper.setCursor(Qt.CrossCursor)
        except Exception as e:self.warn(e)
    def removeStamp(self,path):
        import stamps
        try:
            stamps.delete_stamp(path)
            self.toastMsg('已从图章库移除：'+path.stem)
        except Exception as e:self.warn(e)
    def pickPicture(self):
        if self.active:self.finishThen(self.pickPicture);return
        path,_=QFileDialog.getOpenFileName(self,'插入图片',str(self.src.parent),'图片 (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)')
        if path:self.armPicture(path)
    def armPicture(self,path):
        try:
            pic=ops.picture(path)
            pm=QPixmap();pm.loadFromData(pic[0])
            if pm.isNull():raise ValueError('图片无法读取。')
            self.closeFind();self.setMode(0)
            self.picture=pic;self.picturePixmap=pm;self.picturePoint=None
            self.status.setText('单击放置图片，或拖出区域等比插入。Esc 取消。')
            self.paper.setCursor(Qt.CrossCursor)
        except Exception as e:self.warn(e)
    def placement(self,x,y,box=None):
        return ops.fit_picture(self.page.rect,self.picture,x,y,box)
    def placePicture(self,x,y,box=None):
        try:
            target=self.placement(x,y,box)
            overlap=any(b.box.intersects(target) for b in self.lines+self.images)
            if overlap and QMessageBox.question(self,'插入图片','这里已有文字或图片，继续会遮挡原有内容。仍要放置吗？',
                       QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            raw=ops.insert_picture(self.raw,self.index,self.picture,target)
            self.commit(raw);self.setMode(6)
            self.gesture.obj=self.gesture.pick(*((target.tl+target.br)*.5))
            self.paper.update();self.status.setText('图片已插入。拖动位置或四角调整大小，Ctrl+Z 撤销。')
        except Exception as e:self.warn(e)
    def drawDocumentTools(self,p):
        if self.picture and self.picturePoint:
            box=self.paper.drag
            if box and min(box.width,box.height)<6:box=None
            try:r=self.placement(*self.picturePoint,box)
            except ValueError:return
            q=QRectF(r.x0*self.z,r.y0*self.z,r.width*self.z,r.height*self.z)
            p.save();p.setOpacity(.68);p.drawPixmap(q,self.picturePixmap,QRectF(self.picturePixmap.rect()))
            p.setOpacity(1);p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor('#297641'),1.4,Qt.DashLine));p.drawRect(q);p.restore()
        if self.searchFrame.isVisible() and not self.active:
            p.save()
            for j,item in enumerate(self.searchItems):
                if item.page!=self.index:continue
                p.setPen(Qt.NoPen);p.setBrush(QColor(247,148,24,149) if j==self.searchPos else QColor(255,218,85,110))
                for b in item.boxes:p.drawRect(QRectF(b.x0*self.z,b.y0*self.z,b.width*self.z,b.height*self.z))
            p.restore()

    def escapeAction(self):
        if self.cancelRead():return
        if getattr(self,'pickingColor',False):
            self.stopColorPick();self.status.setText('已取消吸色。');return
        if self.pages.origin:
            self.pages.stopDrag();self.status.setText("已取消移动页面。");return
        if self.active or self.gesture.start:self.cancel()
        elif self.picture:
            self.picture=None;self.paper.start=self.paper.drag=None;self.setMode(self.mode)
        elif self.searchFrame.isVisible():self.closeFind()
        else:self.cancel()
    def closeFind(self):
        self.stopSearch();self.searchFrame.hide()
        if hasattr(self,'status') and not self.active and not self.busy and self.doc:
            self.status.setText('已关闭查找。')
        self.searchItems=[];self.searchKey=None;self.searchPos=-1
        self.paper.update();self.setFocus()
    def showReplace(self):
        self.replToggle.hide()
        for w in (self.repl,self.replaceOne,self.replaceAll):w.show()
        self.repl.setFocus()
    def findOpen(self,replace=False):
        if self.active:
            self.finishThen(lambda:self.findOpen(replace));return
        if self.busy:return
        self.picture=None;self.picturePixmap=None;self.searchFrame.show()
        for w in (self.repl,self.replaceOne,self.replaceAll):w.setVisible(replace)
        self.replToggle.setVisible(not replace)
        self.needle.setFocus();self.needle.selectAll();self.runSearch()
    def stopSearch(self):
        self.scanTimer.stop();self.searchTimer.stop();self.searchBatch.stop()
        self.searchRequest=None;self.searching=False;self.searchResume=None

    def delaySearch(self,*_):
        self.stopSearch()
        self.searchItems=[];self.searchPos=-1;self.searchKey=None
        self.countMatches()
        self.searchNote.setText('');self.counter.setText('…');self.paper.update()
        if self.searchFrame.isVisible():self.searchTimer.start(240)

    def queryKey(self):
        return (id(self.raw),self.needle.text(),self.caseSensitive.isChecked(),self.visualOn.isChecked())

    def runSearch(self,jump=True):
        self.stopSearch()
        if self.active or self.busy or not self.doc or not self.searchFrame.isVisible():return
        self.searchItems=[];self.searchPos=-1;self.searchKey=None
        self.searchRequest=self.queryKey()
        self.searchPage=0;self.jumpAfterSearch=jump;self.pendingPages=[];self.failedPages=[]
        self.countMatches();self.continueSearch()

    def continueSearch(self):
        if self.searchRequest!=self.queryKey() or not self.searchFrame.isVisible():return
        _,query,case,include=self.searchRequest
        try:
            deadline=monotonic()+.042
            while query and self.searchPage<len(self.doc):
                i=self.searchPage;page=self.doc[i]
                self.searchItems.extend(ops.locate(page,query,case))
                if include:
                    if i in self.visualCache:
                        self.searchItems.extend(ops.locate(page,query,case,self.visualCache[i]))
                    elif visual.needs_scan(page):self.pendingPages.append(i)
                self.searchPage+=1
                if len(self.doc)>12 and monotonic()>deadline and self.searchPage<len(self.doc):
                    self.searchNote.setText(f'正在查找第 {self.searchPage} 页')
                    self.searchBatch.start(5)
                    return
            self.searchKey=self.searchRequest
            self.searching=bool(self.pendingPages)
            self.mergeResults()
            if self.searching:self.scanNext()
        except Exception as e:
            self.stopSearch();self.searchItems=[];self.searchKey=None;self.countMatches();self.warn(e)

    def mergeResults(self):
        current=self.searchItems[self.searchPos] if self.searchPos>=0 else None
        self.searchItems.sort(key=lambda h:(h.page,h.boxes[0].y0,h.boxes[0].x0))
        if current is not None:
            self.searchPos=next(i for i,m in enumerate(self.searchItems) if m is current)
        elif self.searchItems:
            self.searchPos=next((j for j,item in enumerate(self.searchItems) if item.page>=self.index),0)
            if self.jumpAfterSearch:self.showMatch()
        if not self.searching:
            if self.searchResume and self.searchItems:
                page,y,x=self.searchResume
                self.searchPos=next((i for i,h in enumerate(self.searchItems)
                                     if h.page>page or (h.page==page and
                                         (h.boxes[0].y0>y+.5*h.block.size or
                                          (h.boxes[0].y0>=y-.5*h.block.size and h.boxes[0].x0>=x-.5)))),0)
                self.showMatch()
            self.searchResume=None
            if not self.searchItems:
                self.status.setText('可用「框选改字」处理漏识别的文字。' if self.needle.text() else 'Enter 下一处，Esc 关闭。')
        self.countMatches()

    def scanNext(self):
        if not self.searching or self.visualJob or self.searchRequest!=self.queryKey():return
        if not self.pendingPages:
            self.searching=False;self.mergeResults();return
        i=self.pendingPages[0]
        try:
            from engine import render
            page=self.doc[i]
            data=(*render(page,2.5),page.rect)
            self.visualJob=self.visualReader(data)
            self.visualJob.origin=self.raw;self.visualJob.number=i
            self.visualJob.ready.connect(self.scanDone)
            self.visualJob.start();self.countMatches()
        except Exception as e:
            self.visualJob=None;self.scanError(i,e);self.scanTimer.start(5)

    def scanError(self,i,error):
        self.failedPages.append((i,str(error)))
        if i in self.pendingPages:self.pendingPages.remove(i)

    def scanDone(self,blocks,error):
        task=self.visualJob;task.wait();self.visualJob=None
        if self.visualClosing:
            self.visualClosing=False;QTimer.singleShot(0,self.close);return
        if not self.searching or self.searchRequest!=self.queryKey():return
        i=task.number
        if task.origin is self.raw and i in self.pendingPages:
            try:
                if error:raise ValueError(error)
                page=self.doc[i]
                lines=visual.filter_lines(page,blocks)
                found=ops.locate(page,self.needle.text(),self.caseSensitive.isChecked(),lines)
                self.visualCache[i]=lines;self.pendingPages.remove(i)
                self.searchItems.extend(found)
                self.mergeResults()
            except Exception as e:self.scanError(i,e)
        self.scanTimer.start(5)

    def countMatches(self):
        self.counter.setText(f'{self.searchPos+1} / {len(self.searchItems)}')
        valid=bool(self.searchItems) and self.searchPos>=0 and self.searchKey==self.queryKey()
        for b in (self.replaceOne,self.upMatch,self.downMatch):b.setEnabled(valid)
        self.replaceAll.setEnabled(valid and not self.searching and not self.failedPages)
        if self.searchKey:
            count=sum(h.block.kind=='ocr' for h in self.searchItems)
            if self.searching and self.pendingPages:
                msg=f'正在识别第 {self.pendingPages[0]+1} / {len(self.doc)} 页，已找到 {len(self.searchItems)} 处'
            elif self.failedPages:
                msg=f'{len(self.failedPages)} 页识别失败，悬停查看详情'
            elif not self.needle.text():msg='输入关键词，Enter 下一处'
            elif not self.searchItems:msg='未找到匹配内容'
            elif count:msg=f'共 {len(self.searchItems)} 处，含 {count} 处识别文字'
            else:msg=f'找到 {len(self.searchItems)} 处普通文字'
            self.searchNote.setText(msg)
            self.searchNote.setToolTip('\n'.join(f'第 {i+1} 页  {e}' for i,e in self.failedPages) or msg)
        self.paper.update()

    def showMatch(self):
        m=self.searchItems[self.searchPos]
        if self.index!=m.page:self.go(m.page)
        if m.boxes:
            point=(m.boxes[0].tl+m.boxes[0].br)*.5
            self.scroll.ensureVisible(round(point.x*self.z)+24,round(point.y*self.z)+22,100,95)
        desc=f'{m.block.source}  ·  识别置信度 {m.block.score:.0%}，替换前请核对' if m.block.kind=='ocr' else '普通文字'
        self.status.setText(f'第 {m.page+1} 页  ·  {desc}')
        self.countMatches()

    def findStep(self,direction):
        if self.active:self.finishThen(lambda:self.findStep(direction));return
        if not self.searchFrame.isVisible():self.findOpen();return
        if self.searchBatch.isActive() or (self.searching and not self.searchItems):return
        if self.searchTimer.isActive() or not self.searchItems:self.runSearch();return
        self.searchPos=(self.searchPos+direction)%len(self.searchItems)
        self.showMatch()

    def replaceFound(self,allHits):
        if self.active:self.finishThen(lambda:self.replaceFound(allHits));return
        if self.busy or self.searchBatch.isActive() or not self.searchFrame.isVisible():return
        if self.searchKey!=self.queryKey():
            self.runSearch();return
        if not self.searchItems or (allHits and (self.searching or self.failedPages)):return
        idx=self.searchPos;match=self.searchItems[idx]
        selected=list(self.searchItems) if allHits else [match]
        if not allHits and match.page!=self.index:
            self.showMatch();return
        repl=self.repl.text()
        hasVisual=any(m.block.kind=='ocr' for m in selected)
        if all(m.block.text[m.start:m.end]==repl for m in selected):return
        if allHits and not hasVisual and QMessageBox.question(self,'全部替换',f'将修改 {len(set(m.page for m in selected))} 页上的 {len(selected)} 处文字。'+
                    ('替换内容为空，将删除匹配文字。' if not repl else '')+'可一次撤销全部替换。继续吗？',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:
            if hasVisual:
                raw=search_review.review(self,selected,repl)
                if raw is None:return
            else:raw=ops.replace_hits(self.raw,selected,repl)
            dirty={h.page for h in selected}
            previous={i:lines for i,lines in self.visualCache.items() if i not in dirty}
            self.commit(raw);self.visualCache=previous
            self.runSearch(False)
            if not allHits:
                rect=match.boxes[0]
                x=rect.x1 if self.needle.text().lower() in repl.lower() else rect.x0
                if self.searching or self.searchBatch.isActive():
                    self.searchResume=(match.page,rect.y0,x)
                elif self.searchItems:
                    self.searchPos=idx%len(self.searchItems)
                    if self.needle.text().lower() in repl.lower():self.searchPos=(idx+1)%len(self.searchItems)
                    self.showMatch()
            self.status.setText(f'已替换 {len(selected)} 处。Ctrl+Z 撤销。')
        except Exception as e:self.warn(e)
