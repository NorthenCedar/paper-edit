"""Private font management for the editor."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage,QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,
                               QPushButton,QListWidget,QListWidgetItem,QFileDialog,QMessageBox,QPlainTextEdit)
from PIL import Image,ImageDraw
import local_fonts
from engine import specimen_font


def caption(text,kind=''):
    label=QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName(kind)
    label.setWordWrap(True)
    return label


class FontDialog(QDialog):
    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.setWindowTitle('本地字体库')
        self.resize(650,585)
        self.setMinimumWidth(530)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(23,20,23,19)
        layout.setSpacing(12)
        top=QHBoxLayout()
        self.title=caption('本地字体库','title')
        top.addWidget(self.title,1)
        self.importBtn=QPushButton('导入字体…')
        self.importBtn.setObjectName('primary')
        self.importBtn.clicked.connect(self.choose)
        top.addWidget(self.importBtn)
        layout.addLayout(top)
        self.summary=caption('','muted')
        layout.addWidget(self.summary)
        self.list=QListWidget()
        self.list.setAccessibleName('内置和导入的字体')
        self.list.setStyleSheet("""
            QListWidget {background:white;border:1px solid #d5ded5;border-radius:8px;outline:none}
            QListWidget::item {color:#273b30;padding:7px 10px;border:none}
            QListWidget::item:selected {background:#dcefe1;color:#165332}
            QListWidget::item:hover:!selected {background:#f1f5f0;color:#233f2d}
            QListWidget QScrollBar::handle:vertical {background:#a6bbaa}""")
        self.list.currentTextChanged.connect(self.renderSample)
        layout.addWidget(self.list,1)
        self.input=QLineEdit()
        self.input.setPlaceholderText('输入文字试排')
        self.input.setAccessibleName('试排文字')
        self.input.setMaxLength(60)
        self.input.textChanged.connect(self.renderSample)
        layout.addWidget(self.input)
        self.paper=caption('')
        self.paper.setFixedHeight(86)
        self.paper.setAlignment(Qt.AlignCenter)
        self.paper.setStyleSheet('background:#fffdf6;border:1px solid #e5dfcd;border-radius:8px;color:#58685a')
        layout.addWidget(self.paper)
        self.info=caption('','muted')
        layout.addWidget(self.info)
        bottom=QHBoxLayout()
        self.removeBtn=QPushButton('移出字体库')
        self.removeBtn.setObjectName('danger')
        self.removeBtn.clicked.connect(self.remove)
        bottom.addWidget(self.removeBtn)
        self.noticeBtn=QPushButton('查看授权')
        self.noticeBtn.clicked.connect(self.notice)
        bottom.addWidget(self.noticeBtn)
        bottom.addStretch()
        if host.active:
            use=QPushButton('用于当前文字')
            use.setObjectName('border')
            use.clicked.connect(self.use)
            bottom.addWidget(use)
            self.useBtn=use
            self.removeBtn.setToolTip('请结束当前文字编辑后再移除字体。')
        done=QPushButton('完成');done.setObjectName('primary')
        done.clicked.connect(self.accept)
        bottom.addWidget(done)
        layout.addLayout(bottom)
        self.refresh()
        if local_fonts.warnings:self.info.setText(f'有 {len(local_fonts.warnings)} 项未加载，请检查字体文件。')

    def name(self):
        item=self.list.currentItem()
        return item.data(Qt.UserRole) if item else ''

    def refresh(self,select=''):
        self.title.setText(f'本地字体库  ·  {len(local_fonts.entries)} 款')
        self.list.clear()
        custom=sorted(n for n,f in local_fonts.entries.items() if not f.builtin)
        built=[n for n,f in local_fonts.entries.items() if f.builtin]
        self.summary.setText(f'内置 {len(built)} 款  ·  已导入 {len(custom)} 款     自动匹配，无需安装到 Windows。')
        names=custom+built
        for name in names:
            item=QListWidgetItem(name+('    ·    内置' if name in built else '    ·    已导入'))
            item.setData(Qt.UserRole,name)
            self.list.addItem(item)
        if not select and self.host.active:select=self.host.family.currentText()
        if names:self.list.setCurrentRow(names.index(select) if select in names else 0)
        self.input.setEnabled(bool(names))
        if hasattr(self,'useBtn'):self.useBtn.setEnabled(bool(names))
        self.renderSample()

    def renderSample(self,*_):
        name=self.name()
        face=local_fonts.entries.get(name)
        builtin=bool(face and face.builtin)
        self.removeBtn.setVisible(not builtin)
        self.removeBtn.setEnabled(bool(face and not builtin and not self.host.active))
        self.noticeBtn.setVisible(builtin)
        if not name or name not in local_fonts.entries:
            self.paper.setText('点击「导入字体」或将字体文件拖到编辑器窗口')
            self.info.setText('字体会随编辑器启动自动加载，无需安装到 Windows。')
            return
        text=self.input.text().strip()
        if not text:
            sample='山川大地明月清光春夏秋冬江河湖海' if face.chinese else 'Paper  Aa  0123456789'
            text=''.join(c for c in sample if ord(c) in face.coverage)[:16]
            if not text:text=''.join(chr(c) for c in sorted(face.coverage) if chr(c).isprintable())[:12]
        missing=''.join(dict.fromkeys(c for c in text if not c.isspace() and ord(c) not in face.coverage))
        source='内置  ·  可商用  ·  SIL OFL 1.1' if builtin else '已导入'
        self.info.setText('缺少字形  '+missing if missing else f'{source}  ·  {len(face.coverage):,} 个字符')
        f=specimen_font(name)
        l,t,r,b=f.getbbox(text)
        im=Image.new('RGB',(min(3600,max(8,r-l+16)),min(220,max(8,b-t+16))),'#fffdf6')
        ImageDraw.Draw(im).text((8-l,8-t),text,font=f,fill='#254236')
        image=QImage(im.tobytes(),im.width,im.height,im.width*3,QImage.Format_RGB888).copy()
        self.paper.setPixmap(QPixmap.fromImage(image).scaled(456,65,Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def notice(self):
        face=local_fonts.entries.get(self.name())
        if not face or not face.builtin:return
        try:terms=face.license.read_text(encoding='utf-8-sig')
        except OSError:
            QMessageBox.warning(self,'授权说明','无法读取字体授权文件。')
            return
        dialog=QDialog(self)
        dialog.setWindowTitle(self.name()+'  ·  SIL Open Font License 1.1')
        layout=QVBoxLayout(dialog)
        view=QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setPlainText(terms)
        layout.addWidget(view)
        dialog.resize(640,460)
        dialog.exec()

    def choose(self):
        paths,_=QFileDialog.getOpenFileNames(self,'导入本地字体',str(getattr(self.host,'fontFolder',self.host.dataDir())),
                                             '字体文件 (*.ttf *.otf *.ttc *.otc)')
        if paths:
            self.host.fontFolder=Path(paths[0]).parent
            self.add(paths)

    def add(self,paths):
        added,skipped,errors=self.host.importFonts(paths)
        self.refresh(added[0] if added else self.name())
        note=f'已导入 {len(added)} 款字体'
        if skipped:note+=f'，跳过 {skipped} 款重复字体'
        if errors:
            note+=f'，{len(errors)} 个文件未能导入'
            QMessageBox.warning(self,'部分字体未能导入','\n'.join(errors[:8]))
        self.info.setText(note)

    def remove(self):
        name=self.name()
        if not name or self.host.active:return
        if QMessageBox.question(self,'移出字体库',f'移除「{name}」在纸上的副本？源文件会保留。',
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        try:local_fonts.remove(name)
        except (OSError,ValueError) as e:
            QMessageBox.warning(self,'未能移除',str(e));return
        self.host.fontsChanged()
        self.refresh()
        self.info.setText('已移出字体库，源文件未改变。')

    def use(self):
        name=self.name()
        if name and self.host.active:
            self.host.family.setCurrentText(name)
            self.accept()
