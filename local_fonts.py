"""Font copies private to PaperEdit. No Windows font installation."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json,os,re,tempfile
from PIL import ImageFont
from PySide6.QtGui import QFontDatabase

FORMATS={'.ttf','.otf','.ttc','.otc'}
BUNDLE=Path(__file__).resolve().parent/'bundled_fonts'


class Face:
    """Private font entry with lazy Unicode cmap & Qt registration for fast startup."""
    __slots__=('path','_qt_id','_family','aliases','_coverage','chinese','bold','italic','digest','license')

    def __init__(self,path,qt_id,family,aliases,coverage,chinese,bold,italic,digest,license=None):
        self.path=path
        self._qt_id=qt_id
        self._family=family
        self.aliases=aliases
        self._coverage=coverage
        self.chinese=chinese
        self.bold=bold
        self.italic=italic
        self.digest=digest
        self.license=license

    @property
    def builtin(self):
        return self.license is not None

    @property
    def qt_id(self):
        self.ensure_qt()
        return self._qt_id

    @property
    def family(self):
        return self._family

    def ensure_qt(self):
        if self._qt_id is not None:
            return self._qt_id
        qid=QFontDatabase.addApplicationFont(str(self.path))
        if qid>=0:
            fams=QFontDatabase.applicationFontFamilies(qid)
            if fams:self._family=fams[0]
        self._qt_id=qid
        return qid

    @property
    def coverage(self):
        if self._coverage is None:
            from fontTools.ttLib import TTFont
            with TTFont(str(self.path),lazy=True) as tt:
                self._coverage=frozenset(k for k,v in (tt.getBestCmap() or {}).items() if v!='.notdef')
        return self._coverage


entries={}
_folder=None
warnings=[]


def ensure_qt_all():
    """Register any deferred bundled fonts into Qt (called asynchronously after first paint or before dropdown)."""
    for f in list(entries.values()):
        try:f.ensure_qt()
        except Exception:pass


def is_cjk(name):
    face=entries.get(name)
    return face.chinese if face else not name.isascii()


def supports(name,chars):
    face=entries.get(name)
    return not face or all(c.isspace() or ord(c) in face.coverage for c in chars)


def _faces(data):
    if data[:4]==b'ttcf':
        from fontTools.ttLib import TTCollection
        with TTCollection(BytesIO(data),recalcTimestamp=False,lazy=True) as collection:
            for font in collection.fonts:
                buf=BytesIO()
                font.save(buf)
                yield buf.getvalue()
    else:
        yield data


def _describe(data):
    from fontTools.ttLib import TTFont
    import pymupdf as pdf
    if data[:4] not in (b'\x00\x01\x00\x00',b'OTTO',b'true'):
        raise ValueError('不支持的字体文件')
    with TTFont(BytesIO(data),lazy=True) as face:
        table=face['name']
        full=table.getBestFullName() or table.getBestFamilyName()
        preferred=next((r.toUnicode() for r in table.names
                        if r.platformID==3 and r.langID==2052 and r.nameID==4),None)
        title=' '.join((preferred or full or '').split())
        if not title or not title.isprintable():raise ValueError('缺少字体名称')
        chars=frozenset(k for k,v in (face.getBestCmap() or {}).items() if v!='.notdef')
        if not chars or not any(tag in face for tag in ('glyf','CFF ','CFF2')):
            raise ValueError('需要包含 Unicode 字形的轮廓字体')
        chinese=any(0x3400<=cp<=0x9fff for cp in chars)
        flags=face['head'].macStyle
        aliases=[title,full,table.getDebugName(6)]
    ImageFont.truetype(BytesIO(data),32)
    renderer=pdf.Font(fontbuffer=data)
    aliases.append(renderer.name)
    if not renderer.glyph_count:raise ValueError('无法渲染该字体')
    return title,tuple(n for n in aliases if n),chars,chinese,bool(flags&1),bool(flags&2)


def _activate_fast(path,record):
    from engine import FONTS
    notice=BUNDLE/record['license']
    if not path.is_file() or not notice.is_file():
        raise ValueError('缺少内置字体或授权说明')
    if path.stat().st_size!=int(record['size']):
        raise ValueError('内置字体大小不匹配')
    name=record['name']
    if name in FONTS:
        name=f'{name} (本地)'
    entries[name]=Face(path,None,record['family'],tuple(record['aliases']),None,
                       bool(record['chinese']),bool(record['bold']),bool(record['italic']),
                       record['sha256'],notice)
    FONTS[name]=str(path)
    return name


def _activate(path,data,digest,record=None):
    from engine import FONTS
    title,aliases,chars,chinese,bold,italic=_describe(data)
    notice=None
    if record:
        title=record['name']
        notice=BUNDLE/record['license']
        if not notice.is_file():raise ValueError('缺少内置字体授权说明')
        aliases+=(title,)
    name=title
    if name in FONTS:
        name=f'{title} (本地)'
        if name in FONTS:name=f'{title} ({path.stem[:8]})'
    if name in FONTS:raise ValueError('字体名称冲突')
    qid=QFontDatabase.addApplicationFontFromData(data)
    families=QFontDatabase.applicationFontFamilies(qid) if qid>=0 else []
    if not families:
        if qid>=0:QFontDatabase.removeApplicationFont(qid)
        raise ValueError('编辑器无法载入此字体')
    entries[name]=Face(path,qid,families[0],aliases,chars,chinese,bold,italic,digest,notice)
    FONTS[name]=str(path)
    return name


def _forget(name):
    import engine,scan_match,scan_small
    f=entries.pop(name)
    engine.FONTS.pop(name,None)
    if f._qt_id is not None and f._qt_id>=0:
        QFontDatabase.removeApplicationFont(f._qt_id)
    for cached in (engine.font,engine.specimen_font,scan_match._face,scan_match._mask,scan_small._glyph):
        cached.cache_clear()


def unload():
    global _folder
    for name in list(entries):_forget(name)
    _folder=None
    warnings.clear()


def load(root):
    global _folder
    folder=Path(root).resolve()/'font-library'
    if folder==_folder:return
    unload()
    _folder=folder
    try:
        records=json.loads((BUNDLE/'fonts.json').read_text(encoding='utf-8'))
        if not isinstance(records,list):raise ValueError()
    except (OSError,ValueError):
        warnings.append('fonts.json')
        records=[]
    bundled=set()
    for record in records:
        try:
            path=BUNDLE/record['file']
            if all(k in record for k in ('size','family','aliases','chinese','bold','italic')):
                _activate_fast(path,record)
                bundled.add(record['sha256'])
                continue
            data=path.read_bytes()
            digest=sha256(data).hexdigest()
            if digest!=record['sha256']:raise ValueError('内置字体校验失败')
            _activate(path,data,digest,record)
            bundled.add(digest)
        except Exception:
            warnings.append(record.get('name','内置字体') if isinstance(record,dict) else '内置字体')
    if not folder.is_dir():return
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r'[0-9a-f]{64}\.(ttf|otf)',path.name):continue
        if path.stem in bundled:continue
        try:
            data=path.read_bytes()
            if sha256(data).hexdigest()!=path.stem:raise ValueError('文件已改变')
            _activate(path,data,path.stem)
        except Exception:
            warnings.append(path.name)


def _save(data):
    suffix='.otf' if data[:4]==b'OTTO' else '.ttf'
    digest=sha256(data).hexdigest()
    path=_folder/(digest+suffix)
    if any(f.digest==digest for f in entries.values()):return None
    _folder.mkdir(parents=True,exist_ok=True)
    name=_activate(path,data,digest)
    tmp=None
    try:
        # Keep partially written fonts out of the startup scan.
        with tempfile.NamedTemporaryFile(dir=_folder,delete=False) as out:
            tmp=Path(out.name)
            out.write(data)
        os.replace(tmp,path)
    except Exception:
        _forget(name)
        if tmp:tmp.unlink(missing_ok=True)
        raise
    return name


def import_files(paths):
    added=[];skipped=0;errors=[]
    for src in map(Path,paths):
        try:
            if src.suffix.lower() not in FORMATS:raise ValueError('请选择字体文件')
            for data in _faces(src.read_bytes()):
                name=_save(data)
                if name:added.append(name)
                else:skipped+=1
        except Exception as e:
            reason=str(e) if isinstance(e,ValueError) else '文件损坏、格式不支持或无法访问'
            errors.append(f'{src.name} · {reason}')
    return added,skipped,errors


def remove(name):
    if entries[name].builtin:raise ValueError('内置字体随编辑器提供，不能移除。')
    path=entries[name].path
    if path.parent!=_folder or path.is_symlink() or sha256(path.read_bytes()).hexdigest()!=path.stem:
        raise ValueError('本地副本已更改，无法移除')
    path.unlink()
    _forget(name)
