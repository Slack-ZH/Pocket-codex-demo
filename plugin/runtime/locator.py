"""Publish authenticated ciphertext to a dedicated unlisted GitHub Gist."""
import asyncio, base64, hashlib, json, os, re, secrets, time
from pathlib import Path
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from aiohttp import ClientSession, ClientTimeout
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pairing import protect

FILE='pocket-codex.json'
API='https://api.github.com/gists/'
HOST=re.compile(r'https://[a-z0-9-]{1,63}\.trycloudflare\.com')
PAGE=re.compile(r'https://([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?)\.github\.io(/(?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}/)?)')
ID=re.compile(r'[a-f0-9]{20,64}')
class PublishError(Exception):pass
class TransientPublishError(PublishError):pass

@dataclass(frozen=True)
class Settings:
    pages:str
    gid:str=field(repr=False)
    token:str=field(repr=False)
    @property
    def origin(self):return 'https://'+urlsplit(self.pages).netloc
    @property
    def binding(self):return self.pages+'|'+self.gid

def settings(url,gid,token):
    url=url.strip().rstrip('/')+'/'
    m=PAGE.fullmatch(url)
    if not m:raise ValueError('请填写 HTTPS 的 github.io 项目首页，末尾不要加 index.html。')
    gid=gid.strip().lower()
    if not ID.fullmatch(gid):raise ValueError('请填写 Gist 网址最后一段的十六进制 ID。')
    token=token.strip()
    if not re.fullmatch(r'ghp_[a-zA-Z0-9_]{20,240}',token):
        raise ValueError('请使用仅勾选 gist 的 GitHub 经典令牌（ghp_ 开头）。')
    return Settings('https://'+m[1].lower()+'.github.io'+m[2],gid,token)

class Store:
    def __init__(self,folder=None):
        self.folder=folder or Path(os.environ['LOCALAPPDATA'])/'PocketCodex'
        self.file=self.folder/'github-v3.bin'
        self.device=self.folder/'pairing-v3.bin'
    def load(self):
        if not self.file.exists():return None
        obj=json.loads(protect(self.file.read_bytes(),decrypt=True))
        return settings(obj['pages'],obj['gid'],obj['token'])
    def save(self,cfg):
        if cfg is None:
            self.file.unlink(missing_ok=True);return
        self.folder.mkdir(parents=True,exist_ok=True)
        tmp=self.file.with_suffix('.'+secrets.token_hex(8)+'.tmp')
        try:
            tmp.write_bytes(protect(json.dumps(vars(cfg)).encode()))
            os.replace(tmp,self.file)
        finally:tmp.unlink(missing_ok=True)

def encrypted(cfg,key,url,until):
    if not HOST.fullmatch(url):raise ValueError('Unexpected tunnel URL')
    nonce=os.urandom(12)
    box=hashlib.sha256(b'pocket/gist/key/3/'+key).digest()
    plain=json.dumps(dict(url=url,until=until,at=time.time_ns()//1000000),separators=(',',':')).encode()
    content=nonce+AESGCM(box).encrypt(nonce,plain,('pc3|'+cfg.binding).encode())
    return json.dumps({'v':3,'box':base64.b64encode(content).decode()},separators=(',',':'))

async def publish(cfg,content,session_factory=ClientSession):
    url=API+cfg.gid
    headers={'User-Agent':'Pocket-Codex-Desktop/3','Accept':'application/vnd.github+json',
             'Authorization':'Bearer '+cfg.token,'Cache-Control':'no-cache'}
    async with session_factory(timeout=ClientTimeout(total=16),trust_env=False) as session:
        for method in ('GET','PATCH'):
            args={} if method=='GET' else {'json':{'files':{FILE:{'content':content}}}}
            async with session.request(method,url,headers=headers,allow_redirects=False,**args) as r:
                if r.status!=200:
                    hint={401:'令牌无效或已过期',403:'权限不足或访问受限',404:'找不到 Gist，请核对 ID',429:'GitHub 限流，请稍后再试',422:'GitHub 拒绝写入，请核对 Gist 文件'}
                    rate_limited=r.status==403 and (r.headers.get('X-RateLimit-Remaining')=='0' or bool(r.headers.get('Retry-After')))
                    error=TransientPublishError if (rate_limited or r.status in (408,429) or r.status>=500) else PublishError
                    raise error('GitHub 限流，请稍后再试' if rate_limited else hint.get(r.status,'GitHub 返回 HTTP '+str(r.status)))
                if method=='GET' and {x.strip() for x in r.headers.get('X-OAuth-Scopes','').split(',') if x.strip()}!={'gist'}:
                    raise PublishError('需要仅有 gist 权限的经典 Token')
                doc=await r.json()
                if doc.get('public') is not False or doc.get('id')!=cfg.gid:
                    raise PublishError('必须使用匹配的 Secret Gist')
                files=doc.get('files',{})
                if set(files)!={FILE} or files[FILE].get('truncated'):
                    raise PublishError('Gist 应仅含 pocket-codex.json')
                body=files[FILE].get('content','').strip()
                if method=='GET':
                    try:before=json.loads(body)
                    except ValueError:before=None
                    if before!={} and not (isinstance(before,dict) and before.get('v')==3 and set(before)=={'v','box'}):
                        raise PublishError('请新建专用 Gist，初始内容填 {}')
                elif body!=content:
                    raise PublishError('Gist 更新未确认，请重试')

async def advertise(host):
    while True:
        await host.renew.wait()
        host.renew.clear()
        if not host.ready or not host.cfg:continue
        key=host.key
        try:
            body=encrypted(host.cfg,key,host.url,host.pair.until)
            await publish(host.cfg,body)
        except Exception as e:
            if key!=host.key:continue
            msg=str(e) if isinstance(e,PublishError) else '无法访问 GitHub，请检查网络'
            host.ui.put(('failed',msg))
            if isinstance(e,PublishError) and not isinstance(e,TransientPublishError):
                host.publish_blocked=True
                return
            try:await asyncio.wait_for(host.renew.wait(),120)
            except asyncio.TimeoutError:host.renew.set()
        else:
            if key==host.key and not host.stop.is_set():
                host.published=key
                host.published_url=host.url
                host.display()
                if host.on_published:host.on_published()
