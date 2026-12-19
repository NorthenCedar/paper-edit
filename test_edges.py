from engine import *
for z in [2,2.5]:
    d=pdf.open('练习册.pdf')
    p=d[1]
    b=next(b for b in recognize(*render(p,z),p.rect) if '湖边的信' in b.text)
    print(b)
    assert b.box.x0<51.5
    edit(d,1,b,'一封家书',b.family,b.size,b.color,background='智能修复')
    after=render(p,2)[0]
    Image.fromarray(after[197:304,70:682]).save('tmp/edge'+str(z)+'.png')
    assert after[218:282,95:101].min()>220
    assert after[218:282,101:110].min()<160
    assert after[218:282,348:586].min()>220
