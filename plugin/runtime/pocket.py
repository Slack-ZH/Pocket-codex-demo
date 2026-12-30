"""Pocket Codex. The only public route with data requires a paired WebSocket."""
import sys, os, asyncio, base64, json, time, secrets, contextlib, re, threading, queue, hashlib, socket
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
import qrcode
from aiohttp import web, WSMsgType, ClientSession, ClientTimeout
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from bridge import Bridge, Friendly
from push_alerts import Push
from pairing import Pairing
from locator import advertise, Store, settings

HASH='6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264'
HEALTH_INTERVAL = 15.0
DNS_STARTUP_GRACE = 720.0
HEALTH_TIMEOUT = 4.0
HEALTH_FAIL_THRESHOLD = 3

def pick_loopback_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
def b64(data):return base64.urlsafe_b64encode(data).decode().rstrip('=')
def packet(key,challenge,direction,n,body):
    nonce=secrets.token_bytes(12)
    aad=f'{challenge}|{direction}|{n}'.encode()
    return nonce+AESGCM(key).encrypt(nonce,json.dumps(body,ensure_ascii=False).encode(),aad)
def unpack(key,challenge,direction,n,data):
    if not 28<=len(data)<=90000:raise ValueError
    return json.loads(AESGCM(key).decrypt(data[:12],data[12:],f'{challenge}|{direction}|{n}'.encode()))

def tunnel_reason(line):
    text = line.lower()
    for category, markers in (
        ('dns', (b'no such host', b'lookup ', b'dns', b'resolver', b'server misbehaving')),
        ('tls', (b'tls', b'x509', b'certificate', b'handshake failure', b'bad certificate', b'remote error: tls')),
        ('timeout', (b'timeout', b'timed out', b'deadline exceeded', b'context deadline', b'i/o timeout', b'context canceled')),
        ('network', (b'connect:', b'dial tcp', b'network', b'proxyconnect',
                     b'connection refused', b'connection reset', b'unreachable',
                     b'failed to dial', b'connection closed', b'eof', b'broken pipe',
                     b'failed to request quick tunnel', b'serve tunnel error',
                     b'unregistered tunnel connection')),
    ):
        if any(marker in text for marker in markers):
            return category
    return 'unknown'

class Host:
    def __init__(self,events,cfg,store=None):
        self.ui=events;self.bridge=Bridge();self.cfg=cfg
        self.store=store or Store()
        self.pair=Pairing(self.store.device)
        self.push=Push(self.store.device.with_name('notifications-v3.bin'))
        self.bridge.on_finish=self.notify
        self.bridge.on_approval=lambda:self.notify('approval')
        self.slots={};self.handoff=None;self.invite=None
        self.watcher=None
        if cfg and self.pair.valid() and self.pair.origin!=cfg.binding:
            self.pair.revoke()
        self.key=self.pair.key if cfg and self.pair.valid() else secrets.token_bytes(32)
        self.published=None;self.loop=None
        self.renew=asyncio.Event();self.publisher=None
        self.url='';self.ready=False;self.clients=set();self.count=0;self.stop=threading.Event()
        self.restart=threading.Event();self.tunnel=None;self.runner=None
        self.retryable=False;self.publish_blocked=False;self.on_published=None
        self.tunnel_reason='unknown'
        self.metrics_port=0;self.healthy=True;self.health_failures=0;self.tunnel_stale=False
        self.published_url=''
        self.route_failures=0
        self.next_route_check=0
        self.awaiting_route=False
        self.missing_since=None
    def issue_handoff(self):
        if not self.cfg or not self.pair.valid() or self.key!=self.pair.key or not self.ready:
            raise Friendly('请先在 Safari 连上已配对的固定网址。')
        host=re.fullmatch(r'https://([a-z0-9-]{1,63})\.trycloudflare\.com',self.url)
        if not host:raise Friendly('当前地址暂不可用。')
        secret=secrets.token_bytes(32)
        self.handoff=(secret,time.monotonic()+120)
        return {'code':'PC34.'+host[1]+'.'+b64(secret)}

    def device_list(self):
        rows=[]
        for did,(_,added) in self.pair.devices.items():
            peer=self.slots.get('device:'+did)
            rows.append(dict(id=did,added=added,online=peer in self.clients and not peer.closed))
        return dict(devices=rows,limit=self.pair.MAX_DEVICES)

    async def manage_devices(self,data):
        if not self.cfg or not self.pair.valid() or self.key!=self.pair.key:
            raise Friendly('请先使用固定网址配对。')
        op=data['op']
        if op=='deviceInvite':
            if len(self.pair.devices)>=self.pair.MAX_DEVICES:raise Friendly('请先移除一台旧设备。')
            host=re.fullmatch(r'https://([a-z0-9-]{1,63})\.trycloudflare\.com',self.url)
            if not host or not self.ready:raise Friendly('请稍后再试。')
            secret=secrets.token_bytes(32)
            code='PC35.'+host[1]+'.'+b64(secret)
            qr=qrcode.QRCode(border=4)
            qr.add_data(self.cfg.pages+'?v=72#device='+code)
            matrix=[''.join('1' if bit else '0' for bit in row) for row in qr.get_matrix()]
            self.invite=(secret,time.monotonic()+120)
            return dict(code=code,matrix=matrix)
        if op=='deviceRemove':
            did=data.get('id')
            if did not in self.pair.devices:raise Friendly('这台设备已移除。')
            self.pair.set_devices({k:v for k,v in self.pair.devices.items() if k!=did})
            peer=self.slots.pop('device:'+did,None)
            if peer:
                self.clients.discard(peer)
                await peer.close(code=4001,message=b'revoked')
        return self.device_list()

    def join_key(self,challenge,payload):
        # Identity comes exclusively from the key that authenticated this hello.
        for kind,ticket in [('home',self.handoff),('invite',self.invite)]:
            if not ticket or time.monotonic()>=ticket[1]:continue
            try:data=unpack(ticket[0],challenge,'in',0,payload)
            except InvalidTag:continue
            if (not isinstance(data,dict) or data.get('op')!='hello' or data.get('join')!=self.cfg.pages
                    or bool(data.get('attach'))!=(kind=='invite')):raise ValueError
            if kind=='home':
                self.handoff=None
                return data,ticket[0],'',b64(self.key)
            self.invite=None
            did=secrets.token_hex(8);secret=secrets.token_bytes(32)
            self.pair.set_devices({**self.pair.devices,did:(secret,int(time.time()))})
            return data,ticket[0],did,b64(secret)
        for did,(secret,_) in self.pair.devices.items():
            try:data=unpack(secret,challenge,'in',0,payload)
            except InvalidTag:continue
            return data,secret,did,None
        raise ValueError

    def notify(self,status):
        if self.cfg and self.pair.valid() and self.pair.key==self.key:
            self.push.notify(status,self.cfg.pages)
    async def monitor(self):
        while True:
            await asyncio.sleep(6)
            if self.push.sub and self.pair.valid() and self.bridge.tracking:
                await self.bridge.poll_queue()
    def display(self):
        if self.cfg and self.pair.valid():
            self.ui.put(('remembered',time.strftime('%Y/%m/%d %H:%M',time.localtime(self.pair.until))))
        elif self.cfg:
            self.ui.put(('qr',self.cfg.pages+'#pc3='+self.cfg.gid+'.'+b64(self.key)))
        else:
            self.ui.put(('qr',self.url+'/#'+b64(self.key)))
    def announce(self):
        if self.cfg:
            self.published=None
            self.ui.put(('state','正在更新加密地址…'))
            self.renew.set()
        else:self.display()
    async def revoke(self):
        self.handoff=self.invite=None
        if self.cfg:self.pair.revoke()
        self.push.reset()
        if hasattr(self.bridge,'files'):
            self.bridge.files.clear();self.bridge.drafts.clear();self.bridge.tracking.clear()
        self.key=secrets.token_bytes(32);self.published=None
        for ws in list(self.clients):await ws.close(code=4001,message=b'revoked')
        if self.ready:self.announce()
    async def page(self,req):
        if self.cfg:raise web.HTTPNotFound()
        if req.path not in ['/','/app.js','/palette.js','/style.css','/manifest.webmanifest']:raise web.HTTPNotFound()
        f={'/manifest.webmanifest':'manifest.webmanifest','/':'index.html','/style.css':'style.css','/app.js':'app.js','/palette.js':'palette.js'}[req.path]
        return web.Response(body=(ROOT/'pages'/f).read_bytes(),content_type={'/manifest.webmanifest':'application/manifest+json','/':'text/html','/style.css':'text/css','/app.js':'text/javascript','/palette.js':'text/javascript'}[req.path],
            charset='utf-8',headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex, nofollow',
            'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' wss://*.trycloudflare.com; img-src 'self' data: blob:; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
    async def socket(self,req):
        origin=req.headers.get('Origin')
        allowed=self.cfg.origin if self.cfg else self.url
        if self.stop.is_set() or not self.url or origin!=allowed:raise web.HTTPForbidden()
        if self.count>=12:raise web.HTTPTooManyRequests()
        self.count+=1
        ws=web.WebSocketResponse(heartbeat=35,max_msg_size=90000,compress=False)
        try:
            await ws.prepare(req)
            if origin!=(self.cfg.origin if self.cfg else self.url):return ws
            epoch=self.key;key=epoch;challenge=b64(secrets.token_bytes(24));await ws.send_str(challenge)
            i=0; out=0;device_id='';issued=None
            while not ws.closed and epoch==self.key:
                msg=await ws.receive(timeout=10 if i==0 else 150)
                if self.stop.is_set() or msg.type!=WSMsgType.BINARY:break
                try:data=unpack(key,challenge,'in',i,msg.data)
                except InvalidTag:
                    if i or not self.cfg or not self.pair.valid() or epoch!=self.key:break
                    data,key,device_id,issued=self.join_key(challenge,msg.data)
                i+=1
                if not isinstance(data,dict) or epoch!=self.key:break
                if self.cfg and self.pair.until and not self.pair.valid():
                    await ws.close(code=4001);break
                if i==1:
                    if data.get('op')!='hello':break
                    via_code=issued is not None
                    if data.get('join') and not via_code:break
                    if self.cfg and not self.pair.valid():
                        if self.published!=epoch:break
                        fresh=secrets.token_bytes(32)
                        try:self.pair.save(self.cfg.binding,fresh)
                        except OSError:
                            await ws.close(code=4004);break
                        self.key=epoch=fresh
                        issued=b64(fresh);self.announce()
                    # A new tab replaces only its own device, never another device.
                    slot='home' if self.cfg and (via_code or data.get('surface')=='home') else 'browser'
                    if device_id:slot='device:'+device_id
                    previous=self.slots.get(slot)
                    self.slots[slot]=ws
                    if previous and previous is not ws:
                        self.clients.discard(previous)
                        asyncio.create_task(previous.close(code=4002,message=b'new connection'))
                    self.clients.add(ws);self.ui.put(('state','手机已连接'))
                    if self.cfg:self.push.load(hashlib.sha256(self.key).hexdigest())
                    result={'ok':True,'features':32,'draftAuto':True,'approvalInbox':True,'handoff':bool(self.cfg),'joinGist':self.cfg.gid if via_code else None,'push':bool(self.cfg),'subscribed':bool(self.push.sub),'preview':bool(self.push.preview),'pushError':self.push.last_error,'until':self.pair.until if self.cfg else 0,'issued':issued,'discovery':bool(self.cfg)}
                    result.update(multiDevice=bool(self.cfg),deviceId=device_id)
                    if device_id:
                        result.update(handoff=False,push=False,subscribed=False,preview=False,pushError=False)
                        if via_code:
                            result['discoveryKey']=b64(hashlib.sha256(b'pocket/gist/key/3/'+self.key).digest())
                else:
                    if ws not in self.clients or (device_id and device_id not in self.pair.devices):break
                    try:
                        op=data.get('op')
                        if device_id:
                            if op=='handoff' or str(op).startswith(('push','device')):
                                raise Friendly('请在主设备上管理配对和通知。')
                            if op=='approvals':data={'op':'approvals','seq':data.get('seq')}
                        if op in ('devices','deviceInvite','deviceRemove'):
                            result=await self.manage_devices(data)
                        elif op=='handoff':
                            result=self.issue_handoff()
                        elif data.get('op') in ('pushKey','pushOn','pushOff','pushPreview'):
                            if not self.cfg or not self.pair.valid():raise Friendly('任务通知需要持久配对。')
                            self.push.load(hashlib.sha256(self.key).hexdigest())
                            try:result=self.push.request(data['op'],data)
                            except Exception:raise Friendly('此推送服务暂不支持或未能保存，请检查浏览器。')
                        else:result={'ok':True} if data.get('op')=='ping' else await self.bridge.handle(data)
                    except Friendly as e:result={'error':str(e)}
                    except Exception:result={'error':'操作未完成，请刷新确认，或在电脑端重启程序。'}
                if epoch!=self.key or ws.closed or ws not in self.clients:break
                await ws.send_bytes(packet(key,challenge,'out',out,{'seq':data.get('seq'),'result':result}));out+=1
        except Exception:pass
        finally:
            self.count-=1
            for slot,owner in list(self.slots.items()):
                if owner is ws:self.slots.pop(slot,None)
            if ws in self.clients:
                self.clients.discard(ws)
                if not self.clients:self.ui.put(('state','已配对，等待手机上线' if self.cfg and self.pair.valid() else '等待手机连接'))
            with contextlib.suppress(Exception):await ws.close()
        return ws
    async def read_tunnel(self):
        while line:=await self.tunnel.stderr.readline():
            reason=tunnel_reason(line)
            if reason!='unknown':self.tunnel_reason=reason
            mm=re.search(rb'Starting metrics server on 127\.0\.0\.1:(\d+)',line)
            if mm:self.metrics_port=int(mm[1])
            m=re.search(rb'https://[a-z0-9-]+\.trycloudflare\.com\b',line)
            if m and not self.url:self.url=m[0].decode()
            if b'Registered tunnel connection' in line and self.url:
                self.tunnel_reason='unknown'
                was_ready=self.ready
                self.ready=True
                self.healthy=True
                self.health_failures=0
                if not was_ready or self.published!=self.key or self.published_url!=self.url:
                    # Registration alone does not create a working public DNS record.
                    # Keep the last published address while a new name propagates.
                    if not self.cfg or await self.route_usable():
                        self.awaiting_route=False
                        self.announce()
                    else:self.awaiting_route=True
            elif b'Retrying connection' in line or b'Unregistered tunnel connection' in line:
                self.ui.put(('state','正在重连外网…'))
    async def public_route(self):
        """Return False only for a confirmed provider failure, never a local timeout."""
        match=re.fullmatch(r'https://([a-z0-9-]{1,63}\.trycloudflare\.com)',self.url)
        if not match or not self.cfg:return None
        async with ClientSession(timeout=ClientTimeout(total=5),trust_env=False) as session:
            try:
                # Do not send a hello, take a device slot, or touch the pairing.
                async with asyncio.timeout(5):
                    async with session.ws_connect(self.url+'/ws',origin=self.cfg.origin,max_msg_size=128) as ws:
                        msg=await ws.receive(timeout=3)
                        if msg.type==WSMsgType.TEXT and re.fullmatch(r'[a-zA-Z0-9_-]{32}',msg.data):return True
            except Exception as e:
                if getattr(e,'status',None)==530:return False
            try:
                async with session.get('https://cloudflare-dns.com/dns-query',
                        params={'name':match[1],'type':'A'},headers={'Accept':'application/dns-json'},
                        allow_redirects=False) as r:
                    if r.status!=200:return None
                    result=await r.json(content_type=None)
                    questions=result.get('Question') or []
                    if (result.get('Status')==3 and len(questions)==1 and
                        questions[0].get('name','').rstrip('.').lower()==match[1] and
                        any(x.get('type')==6 and x.get('name','').rstrip('.')=='trycloudflare.com'
                            for x in result.get('Authority',[]))):return False
            except Exception:pass
        return None

    async def route_usable(self):
        if self.clients:
            result=True
        else:
            result=await self.public_route()
        if self.stop.is_set() or self.tunnel_stale:return False
        if self.clients or result is True:
            self.route_failures=0
            self.missing_since=None
            self.next_route_check=time.monotonic()+180
            self.healthy=True
            return True
        if result is None:
            self.next_route_check=time.monotonic()+45
            return not self.route_failures
        self.route_failures+=1
        # An authoritative negative response can be cached for a minute.
        # Recheck beyond that interval before abandoning a newly registered name.
        self.next_route_check=time.monotonic()+(15 if self.route_failures==1 else 75)
        self.healthy=False
        self.ui.put(('state','正在核对 Cloudflare 公网地址…'))
        now=time.monotonic()
        if self.missing_since is None:self.missing_since=now
        # Quick Tunnel registration can precede publication of its public DNS.
        # Keep a healthy, never-published tunnel alive across propagation delays.
        # The metrics check still rotates a disconnected tunnel independently.
        initial=not self.published_url and self.awaiting_route
        if self.route_failures>=3 and initial and now-self.missing_since<DNS_STARTUP_GRACE:
            self.next_route_check=now+45
            return False
        if self.route_failures>=3:
            self.tunnel_reason='dns'
            self.tunnel_stale=True
            self.ready=False
        return False

    async def probe_tunnel_ready(self):
        if not self.metrics_port:
            return True
        url=f'http://127.0.0.1:{self.metrics_port}/ready'
        try:
            async with ClientSession(timeout=ClientTimeout(total=HEALTH_TIMEOUT),trust_env=False) as session:
                async with session.get(url,allow_redirects=False) as r:
                    if r.status!=200:
                        return False
                    try:
                        data=await r.json(content_type=None)
                    except Exception:
                        return True
                    if isinstance(data,dict) and 'readyConnections' in data:
                        return int(data.get('readyConnections') or 0)>=1
                    return True
        except Exception:
            return False
    async def health_loop(self):
        while not self.stop.is_set():
            await asyncio.sleep(HEALTH_INTERVAL)
            if self.stop.is_set() or not self.ready or not self.metrics_port:
                continue
            ok=await self.probe_tunnel_ready()
            if self.stop.is_set() or not self.ready:
                continue
            if ok:
                self.health_failures=0
                if self.cfg and (self.clients and self.route_failures or time.monotonic()>=self.next_route_check):
                    if not await self.route_usable():continue
                    if self.awaiting_route and not self.publish_blocked:
                        self.awaiting_route=False
                        self.announce()
                self.healthy=not self.route_failures
            else:
                self.health_failures+=1
                if self.health_failures==1:
                    self.ui.put(('state','外网通道检测异常，正在核对…'))
                if self.health_failures>=HEALTH_FAIL_THRESHOLD:
                    self.healthy=False
                    self.ready=False
                    self.tunnel_stale=True
                    return
    async def run(self, *, keep_bridge=False):
        watcher=health_task=None
        try:
            self.loop=asyncio.get_running_loop()
            binary=ROOT/'cloudflared.exe'
            if not binary.is_file() or hashlib.sha256(binary.read_bytes()).hexdigest()!=HASH:
                raise Friendly('未找到正确版本的 cloudflared.exe，请重新解压完整程序。')
            self.ui.put(('state','正在连接本机 Codex…'))
            if not keep_bridge or not self.bridge.alive:await self.bridge.open()
            if self.stop.is_set():return
            if self.cfg and self.pair.valid():self.push.load(hashlib.sha256(self.key).hexdigest())
            self.watcher=asyncio.create_task(self.monitor())
            self.ui.put(('connection','共享服务 · 支持原对话排队' if self.bridge.shared else '本机连接 · 支持原对话排队'))
            app=web.Application(client_max_size=95000)
            for path in ('/','/app.js','/palette.js','/style.css','/manifest.webmanifest'):app.router.add_get(path,self.page)
            app.router.add_get('/ws',self.socket)
            self.runner=web.AppRunner(app,access_log=None,shutdown_timeout=2)
            await self.runner.setup();site=web.TCPSite(self.runner,'127.0.0.1',0);await site.start()
            port=self.runner.addresses[0][1]
            self.ui.put(('state','正在建立临时外网连接…'))
            if not self.metrics_port:
                self.metrics_port=pick_loopback_port()
            try:
                self.tunnel=await asyncio.create_subprocess_exec(str(binary),'tunnel','--no-autoupdate','--protocol','http2',
                    '--metrics',f'127.0.0.1:{self.metrics_port}',
                    '--url',f'http://127.0.0.1:{port}',stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE,
                    creationflags=0x08000000 if os.name=='nt' else 0)
            except (ConnectionError, TimeoutError):
                self.retryable=True
                self.ui.put(('tunnel-reason','network'))
                raise Friendly('隧道启动失败，请检查网络。') from None
            watcher=asyncio.create_task(self.read_tunnel())
            if keep_bridge and self.cfg:
                health_task=asyncio.create_task(self.health_loop())
            if self.cfg:self.publisher=asyncio.create_task(advertise(self))
            start=time.monotonic();warned=False
            while not self.stop.is_set():
                if self.tunnel.returncode is not None:
                    await asyncio.wait({watcher},timeout=1)
                    if self.stop.is_set():return
                    self.retryable=True
                    self.ui.put(('tunnel-exit',self.tunnel.returncode))
                    self.ui.put(('tunnel-reason',self.tunnel_reason))
                    raise Friendly('隧道已退出，请检查网络。')
                if not self.bridge.alive:raise Friendly('Codex 已退出，请重新启动。')
                if self.tunnel_stale:
                    self.retryable=True
                    self.ui.put(('tunnel-reason','unhealthy' if self.tunnel_reason=='unknown' else self.tunnel_reason))
                    if self.tunnel_reason=='dns':raise Friendly('Cloudflare 公网地址无法解析，正在自动更换。')
                    raise Friendly('隧道已失活，正在自动重建。')
                if keep_bridge and self.cfg and not self.ready and time.monotonic()-start>=60:
                    self.retryable=True
                    self.ui.put(('tunnel-reason','timeout'))
                    raise Friendly('建立隧道超时，请检查网络。')
                if not warned and time.monotonic()-start>40 and not self.ready:
                    self.ui.put(('state','外网连接较慢，请检查网络或重试。'));warned=True
                if self.restart.is_set() or (self.cfg and self.pair.until and not self.pair.valid()):
                    self.restart.clear()
                    await self.revoke()
                await asyncio.sleep(.2)
        except Friendly as e:self.ui.put(('error',str(e)))
        except Exception as e:self.ui.put(('error','启动失败（'+type(e).__name__+'），请检查 Codex 和网络。'))
        finally:
            tasks=[task for task in (watcher,health_task,self.watcher,self.publisher) if task]
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            if self.tunnel and self.tunnel.returncode is None:
                with contextlib.suppress(ProcessLookupError):self.tunnel.terminate()
                await self.tunnel.wait()
            for ws in list(self.clients):await ws.close(code=1001)
            if self.runner:await self.runner.cleanup()
            if not keep_bridge:await self.bridge.close()
            self.ui.put(('ended',''))
