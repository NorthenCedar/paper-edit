"""Reopen a changed table, edit again, and exercise geometry rejection."""
import grid_edit
from engine import *
d=pdf.open('tmp/structure5.pdf')
for i in (0,1):
    rects=cells.locate(d[i])
    r=rects[5]
    print(grid_edit.revise(d,i,rects,r,False,'delete'))
    assert len(cells.locate(d[i]))==18
    if i==0:
        p=d[0];b=next(a for a in native(p) if a.text=='自由阅读')
        box=next(r for r in cells.locate(p) if cells.inside(r,b))
        b=cells.block_at(box,native(p))
        edit(d,0,b,'再次编辑',b.family,b.size,b.color,'智能排版')
        assert '再次编辑' in p.get_text() and '自由阅读' not in p.get_text()
export(d.tobytes(),None,'tmp/reopen5.pdf')
for i in (0,1):
    with pdf.open('tmp/reopen5.pdf') as check:
        assert len(cells.locate(check[i]))==18
rr=cells.locate(d[0])
merged=[rr[0]|rr[1]]+rr[2:]
try:grid_edit.matrix(merged,rr[4])
except ValueError:pass
else:raise AssertionError('merged cells should be rejected')
p=d[0]
p.add_text_annot(rr[0].tl,'test')
try:grid_edit.revise(d,0,rr,rr[4],True,'delete')
except ValueError:pass
else:raise AssertionError('annotated cell should be rejected')
print('reopen, merge and annotation checks passed')
