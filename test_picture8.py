from app import *
import document_ops as ops
from PIL import ImageDraw,ImageFont
from PySide6.QtTest import QTest
from unittest.mock import patch
import time
import search_review
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
failures=[]
w.warn=lambda e:failures.append(str(e))
img=Image.new('RGB',(1250,420),'#e2f2eb')
draw=ImageDraw.Draw(img)
draw.text((95,85),'春日旅行，春日来信',font=ImageFont.truetype(fontpath('微软雅黑'),77),fill='#203b2e')
draw.text((95,234),'Visit Paris in June',font=ImageFont.truetype(fontpath('Arial'),62),fill='#203b2e')
img.save('tmp/picture8.png')
def wait():
    for j in range(3000):
        app.processEvents()
        if not w.searching and not w.visualJob and not w.searchTimer.isActive():break
        time.sleep(.01)
    assert not w.visualJob and not failures,failures
def search(key):
    w.needle.setText(key);w.runSearch();wait()
w.start('tmp/picture8.png');w.findOpen(True);search('春日')
print([b.text for b in w.visualCache[0]])
assert len(w.searchItems)==2
prior=w.raw
dlg=search_review.Review(w,w.searchItems,'夏日')
QTimer.singleShot(0,dlg.reject)
assert not dlg.exec() and not dlg.worker and w.raw is prior
dlg.deleteLater()
raw=ops.replace_hits(prior,w.searchItems,'夏日',w.visualCache)
with pdf.open(stream=raw,filetype='pdf') as d:
    assert d[0].get_text().count('夏日')==2
    after=render(d[0],1.5)[0];before=render(w.page,1.5)[0]
    assert np.array_equal(after[180:,:,:],before[180:,:,:])
    Image.fromarray(after).save('tmp/double8.png')
search('paris')
assert len(w.searchItems)==1
w.caseSensitive.setChecked(True);wait();assert not w.searchItems
search('Paris');assert len(w.searchItems)==1
raw=ops.replace_hits(prior,w.searchItems,'Rome',w.visualCache)
with pdf.open(stream=raw,filetype='pdf') as d:
    assert 'Rome' in d[0].get_text()
    Image.fromarray(render(d[0],1.5)[0]).save('tmp/rome8.png')
try:ops.replace_hits(prior,w.searchItems,'too long'*45,w.visualCache)
except ValueError:pass
else:raise AssertionError
assert w.raw is prior
w.visualOn.setChecked(False);wait();assert not w.searchItems
w.visualOn.setChecked(True);wait();assert len(w.searchItems)==1
w.closeFind();w.start('练习册.pdf');w.findOpen()
with patch('app.recognize',side_effect=ValueError('forced failure')):
    search('日落')
    assert len(w.failedPages)==2 and len(w.searchItems)==2 and not w.replaceAll.isEnabled()
w.closeFind();w.findOpen();search('湖畔漫步');assert len(w.searchItems)==2
w.closeFind();w.start('练习册.pdf');w.findOpen()
assert w.visualJob;w.close();wait();app.processEvents()
assert not w.isVisible()
print('real image, multiple replacements, cancel, case sensitivity, rollback, scan error, retry, shutdown OK')
