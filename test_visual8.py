from engine import *
import document_ops as ops
import visual_search as vs
d=pdf.open('练习册.pdf')
cache={i:vs.filter_lines(p,recognize(*render(p,2.5),p.rect)) for i,p in enumerate(d)}
assert [b.text for b in cache[0]]==['湖畔漫步','出行清单'],[b.text for b in cache[0]]
doc=d.tobytes()
for i,key,value in [(0,'湖畔漫步','林间小路'),(0,'出行清单','旅行攻略'),(1,'湖边','远方'),(1,'木桥','小桥'),(1,'文字，或按','字，点击')]:
    hits=ops.locate(d[i],key,False,cache[i])
    assert len(hits)==1,(key,hits)
    print(key,[tuple(piece.box) for piece,_ in vs.segments(d[i],hits[0].block,hits,value,cache[i])])
    doc=ops.replace_hits(doc,hits,value,cache)
with pdf.open(stream=doc,filetype='pdf') as out:
    assert len(out)==2
    for p in out:print(p.get_text())
    assert all(t in out[0].get_text() for t in ('林间小路','旅行攻略'))
    assert all(t in out[1].get_text() for t in ('远方','小桥'))
    before=render(d[1],2.5)[0]
    after=render(out[1],2.5)[0]
    assert np.array_equal(before[:259],after[:259])
    assert np.array_equal(before[259:357,125:391],after[259:357,125:391])
export(doc,'练习册.pdf','tmp/visual8.pdf')
print('visual edits OK')
