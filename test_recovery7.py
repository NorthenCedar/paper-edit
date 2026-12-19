"""Kill only this test's own headless editor, then actually claim its abandoned journal."""
from app import *
import tempfile,subprocess,time
from unittest.mock import patch
app=QApplication([])
def window(root):
    h=Editor();h.setAttribute(Qt.WA_DontShowOnScreen);h.show()
    h.journal=recovery.Journal(h,root)
    return h
if len(sys.argv)>1:
    h=window(sys.argv[1]);h.start('练习册.pdf')
    h.pageAction('after',0);h.go(0)
    h.dragText((442,452),(78,477));h.applyStyle('color',0xd25533)
    h.inline.moveCursor(QTextCursor.End)
    h.inline.insertPlainText('未应用的草稿。')
    h.alignment.setCurrentIndex(3)
    QTimer.singleShot(2300,lambda:os._exit(31))
    sys.exit(app.exec())
with tempfile.TemporaryDirectory(dir='tmp') as folder:
    backup=Path('练习册.pdf').read_bytes()
    proc=subprocess.run([sys.executable,__file__,str(Path(folder).absolute())],timeout=35)
    assert proc.returncode==31
    abandoned=next(Path(folder).glob('*/session.json')).parent
    h=window(folder)
    assert h.journal.claim(h.journal.folder) is None
    def yes(dlg):
        next(b for b in dlg.buttons() if b.text()=='恢复').click()
    with patch.object(QMessageBox,'exec',yes):
        assert h.journal.offer()
    assert h.active and h.box.toPlainText().endswith('未应用的草稿。') and h.alignment.currentIndex()==3
    assert len(h.doc)==3 and h.pageNo.value()==1
    assert text_format.styles(h.box)[0][2:]==(False,0xd25533)
    assert not abandoned.exists()
    print('crash recovery with draft, formatting and added page OK')
    h.cancel();h.journal.flush()
    assert (h.journal.folder/'session.json').exists()
    h.select(100,108);h.inline.selectAll();h.inline.insertPlainText('恢复成功')
    assert h.apply()
    h.journal.flush()
    with patch.object(QFileDialog,'getSaveFileName',return_value=('tmp/restored7.pdf','')):
        h.saveAs()
    assert not (h.journal.folder/'session.json').exists()
    assert h.saved is h.raw and backup==Path('练习册.pdf').read_bytes()
    with pdf.open('tmp/restored7.pdf') as d:assert '恢复成功' in d[0].get_text()
    h.close();assert not h.journal.folder.exists()
    print('save + cleanup + original intact OK')
