from app import *
import document_ops as ops
from unittest.mock import patch
import time
app=QApplication([]);w=Editor();w.setAttribute(Qt.WA_DontShowOnScreen);w.show()
errors=[];w.warn=lambda e:errors.append(str(e))
with pdf.open() as d:
    for i in range(120):
        p=d.new_page()
        p.insert_text((20,50),f'Apple orange pear {i+1}',fontsize=14)
    d.save('tmp/search-many.pdf')
w.start('tmp/search-many.pdf')
w.visualOn.setChecked(False);w.findOpen(True);w.needle.setText('Apple')
with patch('document_ui.monotonic',side_effect=[1.,2.]):w.runSearch()
assert w.searchBatch.isActive() and not w.replaceAll.isEnabled()
w.needle.setText('pear 120')
assert not w.searchBatch.isActive() and not w.searchItems
def wait():
    for _ in range(1000):
        app.processEvents()
        if not w.searchTimer.isActive() and not w.searchBatch.isActive():break
        time.sleep(.01)
    assert not errors,errors
wait()
assert len(w.searchItems)==1 and w.index==119
w.repl.setText('fig 120')
w.replaceOne.click();wait();assert 'fig 120' in native(w.page)[0].text
w.history(-1);wait();assert len(w.searchItems)==1 and 'pear 120' in native(w.page)[0].text
w.needle.setText('Apple');wait();assert len(w.searchItems)==120
print('120 pages, cancel obsolete query, replace and undo OK')
w.closeFind()
w.saved=w.raw;w.start('练习册.pdf')
h=ops.locate(w.page,'白色的小桥')
assert len(h)==1 and len(h[0].boxes)==2
data=ops.replace_hits(w.raw,h,'白桥')
with pdf.open(stream=data,filetype='pdf') as d:
    assert '白桥' in ''.join(d[0].get_text(sort=True).split())
h=ops.locate(w.page,'日落')
with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
    prior=w.raw;w.armPicture('paper.png');w.placePicture(300,220)
    assert w.raw==prior and w.picture
    w.escapeAction()
try:ops.replace_hits(w.raw,h,'这是一段很长的文字'*100)
except ValueError:pass
else:raise AssertionError('overlong replacement should be refused')
assert w.raw==prior
print('cross-line match and replacement safety OK')
