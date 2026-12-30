"""Bounded paired-client transfers. No HTTP file routes or client-supplied read paths."""
import base64, hashlib, os, re, secrets, time
from pathlib import Path
from urllib.parse import unquote

MAX=12*1024*1024
MAX_OUTPUT=64*1024*1024
CHUNK=49152
LINK=re.compile(r'!?\[[^\]\n]{0,250}\]\((<[^>\n]{1,700}>|(?:[^()\n]|\([^()\n]{0,200}\)){1,700})\)')
IMAGES={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp','.gif':'image/gif'}
TEXT=set('.txt .md .csv .tsv .json .log .py .js .ts .html .css .xml .yaml .yml .cpp .c .h .m .tex'.split())
DOCS=set('.pdf .docx .pptx .xlsx .doc .ppt .xls .rtf .zip .step .stp .stl .obj .glb .dxf .dwg .heic .heif .mp3 .wav .m4a'.split())
ALLOW=TEXT|DOCS|set(IMAGES)
class TransferError(Exception):pass

def image_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):return 'image/jpeg'
    if data[:6] in (b'GIF87a',b'GIF89a'):return 'image/gif'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'image/webp'
    return ''

def clean(name):
    if not isinstance(name,str) or not name or len(name)>120 or re.search(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]',name) or name.startswith('.') or name.strip(' .')!=name or Path(name).suffix.lower() not in ALLOW or re.match(r'(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])\s*\.',name):
        raise TransferError('文件名或格式暂不支持，请改名或换用常见图片、文档、文本或压缩包。')
    return name

class Files:
    def __init__(self,root=None):
        self.root=root or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'PocketCodex'/'Uploads'
        self.pending={};self.links={}
    def clear(self):
        self.pending.clear();self.links.clear()
    def upload(self,tid,d):
        now=time.monotonic()
        self.pending={k:v for k,v in self.pending.items() if now-v['at']<900}
        if d['op']=='uploadStart':
            size=d.get('size');name=clean(d.get('name'))
            if type(size)!=int or not 0<size<=MAX:raise TransferError('单个附件须为 1 字节到 12 MB。')
            if len(self.pending)>=8 or sum(x['size'] for x in self.pending.values())+size>48*1024**2:
                raise TransferError('待发送的附件过多，请移除后再试。')
            key=secrets.token_hex(16)
            self.pending[key]=dict(tid=tid,name=name,size=size,data=bytearray(),at=now)
            return {'key':key}
        key=d.get('key');r=self.pending.get(key)
        if not r or r['tid']!=tid:raise TransferError('附件已失效，请重新选择。')
        if d['op']=='uploadCancel':
            self.pending.pop(key);return {'ok':True}
        try:data=base64.b64decode(d['data'],validate=True)
        except (ValueError,KeyError,TypeError):raise TransferError('附件数据无效。')
        if len(r['data'])!=d.get('offset') or not 0<len(data)<=CHUNK or len(data)+len(r['data'])>r['size']:
            raise TransferError('附件传输顺序不匹配，请重新发送。')
        r['data'].extend(data);r['at']=now
        return {'offset':len(r['data'])}
    def prepare(self,tid,keys):
        if not isinstance(keys,list) or len(keys)>4 or any(not isinstance(x,str) for x in keys) or len(set(keys))!=len(keys):raise TransferError('每次最多选择 4 个不同附件。')
        rows=[]
        for key in keys:
            r=self.pending.get(key)
            if not r or r['tid']!=tid or len(r['data'])!=r['size'] or time.monotonic()-r['at']>=900:raise TransferError('附件未完成或已过期，请重新选择。')
            expected=IMAGES.get(Path(r['name']).suffix.lower())
            if expected and expected!=image_type(r['data']):raise TransferError('图片格式和扩展名不一致。')
            rows.append(r)
        if sum(x['size'] for x in rows)>24*1024**2:raise TransferError('单次附件合计不能超过 24 MB。')
        paths=[]
        for r in rows:
            if 'path' not in r:
                folder=self.root/secrets.token_hex(12)
                folder.mkdir(exist_ok=False,parents=True)
                path=folder/r['name']
                with path.open('xb') as f:f.write(r['data'])
                r['path']=path
            paths.append(r['path'])
        return paths
    def consume(self,keys):
        for key in keys:self.pending.pop(key,None)
    def outputs(self,tid,thread,items,generated=None):
        # Bind each card to its exact reply. Read requests still accept only opaque keys.
        found=[];cwd=thread.get('cwd')
        if not cwd:return []
        root=Path(cwd).resolve()
        if root==Path(root.anchor) or root==Path.home().resolve():return []
        image_root=None
        if generated and re.fullmatch(r'[0-9a-fA-F-]{36}',tid):
            candidate=generated/tid
            if candidate.resolve()==candidate:image_root=candidate
        for msg in reversed(items):
            if msg['role']!='bot':continue
            msg['fileRefs']=[]
            for match in LINK.finditer(msg['text']):
                link=unquote(match[1].strip('<>')).strip().replace('\\','/')
                if link.lower().startswith('file:///'):link=link[7:]
                if re.match(r'^/[a-zA-Z]:/',link):link=link[1:]
                if '://' in link or link.startswith('//') or '..' in Path(link).parts or len(link)>700:continue
                try:
                    raw=root/Path(link)
                    scope=root
                    if image_root and raw.parent==image_root and raw.suffix.lower() in IMAGES:scope=image_root
                    if not raw.is_relative_to(scope):continue
                    path=raw.resolve(strict=True)
                    rel=path.relative_to(scope)
                    if any(x.startswith('.') or ':' in x or x.lower() in ('node_modules','vendor','__pycache__') for x in rel.parts):continue
                    if path.suffix.lower() not in ALLOW or not path.is_file() or path.stat().st_size>MAX_OUTPUT:continue
                    if scope==image_root and (path.parent!=scope or path.suffix.lower() not in IMAGES):continue
                    if re.search(r'(?i)(credentials?|secrets?|passwords?|auth\.json|tokens?\.json|id_rsa|\.env\b)',path.name):continue
                    st=path.stat()
                    key=hashlib.sha256(repr((tid,str(path),st.st_size,st.st_mtime_ns)).encode()).hexdigest()[:32]
                    msg['fileRefs'].append(dict(link=match[0],key=key))
                    if not any(x['key']==key for x in found):
                        self.links.pop((tid,key),None)
                        self.links[(tid,key)]=(scope,path,st.st_size,st.st_mtime_ns)
                        found.append(dict(key=key,name=path.name,size=st.st_size))
                    if len(found)>=32 or len(msg['fileRefs'])>=64:break
                except (OSError,ValueError,RuntimeError):continue
            if len(found)>=32:break
        while len(self.links)>256:self.links.pop(next(iter(self.links)))
        return found
    def read(self,tid,key,offset):
        row=self.links.get((tid,key))
        if not row:raise TransferError('请先刷新原对话中的文件列表。')
        root,path,size,mtime=row
        if type(offset)!=int or not 0<=offset<=size:raise TransferError('文件位置无效。')
        if path.resolve(strict=True)!=path or not path.is_relative_to(root):raise TransferError('文件位置已变化。')
        with path.open('rb') as f:
            st=os.fstat(f.fileno())
            if not os.path.samestat(st,path.stat()) or st.st_nlink!=1 or st.st_size!=size or st.st_mtime_ns!=mtime or path.resolve()!=path:
                raise TransferError('文件已变更，请刷新后重试。')
            f.seek(offset);data=f.read(256*1024)
        kind='text/plain' if path.suffix.lower() in TEXT else 'application/pdf' if path.suffix.lower()=='.pdf' else 'application/octet-stream'
        if not offset:kind=image_type(data) or kind
        return dict(data=base64.b64encode(data).decode(),size=size,kind=kind,offset=offset)

