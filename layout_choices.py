"""Compare proposed layouts using disposable single-page document copies."""
import pymupdf as pdf
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QLabel,QHBoxLayout,QVBoxLayout,
                              QPushButton,QScrollArea,QComboBox)
from engine import edit
import text_format


def available(host):
    b=host.active
    if not b or b.kind=='ocr' or b.region_lines:return []
    if b.cell is not None:return ['智能排版','借用行高','固定字号']
    if host._boxResized and not host.autoExpanded:return ['智能排版','适应原框','固定字号']
    return ['智能排版','借用留白','适应原框','自动续页'] if b.kind=='text' else ['智能排版','适应原框','自动续页']


def simulate(h,policy):
    opts=h.editExtras()
    opts['allow_continuation']=policy=='自动续页'
    args=list(h.args());args[5]=policy
    rep={}
    with pdf.open() as d:
        d.insert_pdf(h.doc,from_page=h.index,to_page=h.index)
        size,n=edit(d,0,*args,report=rep,styles=text_format.styles(h.box),
                    alignment=(None,'left','center','right')[h.alignment.currentIndex()],**opts)
        return d.tobytes(),rep,size,n


def choose(h):
    choices=available(h)
    if not choices:return h.proofreading()
    if h.unchanged():
        h.proofreading();h.status.setText('输入新内容后可比较排版方案。');return
    h.timer.stop()
    dlg=QDialog(h)
    dlg.setWindowTitle('排版方案')
    dlg.resize(min(h.width()-40,900),min(h.height()-40,710))
    main=QVBoxLayout(dlg);main.setContentsMargins(18,16,18,16);main.setSpacing(10)
    tools=QHBoxLayout();main.addLayout(tools)
    selector=QComboBox()
    for key in choices:
        title=key
        if h.active.cell is not None and key=='智能排版':title='格内自动缩放'
        selector.addItem(title,key)
    selector.setCurrentIndex(max(0,selector.findData(h.flow.currentText())))
    tools.addWidget(selector)
    msg=QLabel();msg.setWordWrap(True);tools.addWidget(msg,1)
    area=QScrollArea();area.setAlignment(Qt.AlignHCenter);area.setStyleSheet('background:#e9e8e3;border:0;')
    picture=QLabel();area.setWidget(picture);main.addWidget(area,1)
    foot=QHBoxLayout();main.addLayout(foot)
    compare=QPushButton('按住看原稿');foot.addWidget(compare)
    pages=QComboBox();pages.hide();foot.addWidget(pages)
    foot.addStretch()
    back=QPushButton('继续编辑');use=QPushButton('采用方案');use.setObjectName('primary')
    foot.addWidget(back);foot.addWidget(use)
    back.clicked.connect(dlg.reject);use.clicked.connect(dlg.accept)
    cache={}
    def show(original=False):
        from app import pix
        option=cache.get(selector.currentData())
        page_no=max(0,pages.currentIndex())
        raw=h.raw if original or not option else option[0]
        with pdf.open(stream=raw,filetype='pdf') as d:
            pg=d[h.index if original or not option else page_no]
            z=min(2.4,max(.45,(area.viewport().width()-24)/pg.rect.width))
            scale=dlg.devicePixelRatioF()
            pm=pix(pg,z*scale);pm.setDevicePixelRatio(scale)
            picture.setPixmap(pm);picture.resize(pm.deviceIndependentSize().toSize())
            rect=h.active.cell or h.active.box
            if option and not original:rect=option[1].get('cell',option[1].get('box',rect))
            area.verticalScrollBar().setValue(max(0,round(rect.y0*z)-105) if not page_no or original else 0)
    def change(*_,recommend=False):
        key=selector.currentData()
        indices=[selector.currentIndex()]
        if recommend:
            if h.active.cell is not None:indices=[selector.findData('借用行高')]
            indices+=[i for i in range(selector.count()) if i not in indices]
        error=''
        for i in indices:
            key=selector.itemData(i)
            try:
                if key not in cache:cache[key]=simulate(h,key)
                data,rep,pt,n=cache[key]
                selector.blockSignals(True);selector.setCurrentIndex(i);selector.blockSignals(False)
                if recommend and key=='适应原框' and '自动续页' in choices and pt<h.fontSize.value()*.85:
                    continue
                label=rep.get('reason','原框')
                if rep.get('shifted'):label+=f" · 下移 {len(rep['shifted'])} 段"
                if n:label=f'新增 {n} 页 · 下方可翻页检查'
                if pt<h.fontSize.value()-.05:label+=f' · 原字号 {h.fontSize.value():g} pt'
                msg.setText(('建议  ' if recommend else '')+f'{label} · {pt:.1f} pt')
                pages.blockSignals(True);pages.clear();pages.addItem('当前页')
                for j in range(n):pages.addItem(f'续页 {j+1}')
                pages.setVisible(bool(n));pages.blockSignals(False)
                use.setEnabled(True);compare.setEnabled(True)
                show();return
            except Exception as ex:error=str(ex)
        msg.setText(error or '当前方案不可用，请继续编辑。')
        use.setEnabled(False);compare.setEnabled(False);pages.hide()
        show(True)
    selector.currentIndexChanged.connect(change)
    pages.currentIndexChanged.connect(lambda _:show())
    compare.pressed.connect(lambda:show(True));compare.released.connect(lambda:show())
    use.setEnabled(False);compare.setEnabled(False)
    QTimer.singleShot(0,dlg,lambda:change(recommend=h.layoutBlocked or h.active.cell is not None and
        h.report.get('size',h.fontSize.value())<h.fontSize.value()-.1))
    if dlg.exec():
        h.flow.setCurrentText(selector.currentData())
        h.timer.stop();h.preview();h.proofreading()
        h.status.setText('已预览方案。可继续修改，按 Ctrl+Enter 应用，Esc 取消。')
    elif h.active:h.queue()
    dlg.deleteLater()
