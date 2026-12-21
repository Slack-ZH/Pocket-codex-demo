"""Pocket Codex. The only public route with data requires a paired WebSocket."""
import sys, os, asyncio, base64, json, time, secrets, contextlib, re, threading, queue, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'vendor'))
import tkinter as tk
from tkinter import messagebox
import qrcode
from aiohttp import web, WSMsgType
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from bridge import Bridge, Friendly
from push_alerts import Push
from desktop_options import install_controls
from pairing import Pairing
from locator import advertise, Store, settings

HASH='6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264'
def b64(data):return base64.urlsafe_b64encode(data).decode().rstrip('=')
def packet(key,challenge,direction,n,body):
    nonce=secrets.token_bytes(12)
    aad=f'{challenge}|{direction}|{n}'.encode()
    return nonce+AESGCM(key).encrypt(nonce,json.dumps(body,ensure_ascii=False).encode(),aad)
def unpack(key,challenge,direction,n,data):
    if not 28<=len(data)<=90000:raise ValueError
    return json.loads(AESGCM(key).decrypt(data[:12],data[12:],f'{challenge}|{direction}|{n}'.encode()))

class Host:
    def __init__(self,events,cfg,store=None):
        self.ui=events;self.bridge=Bridge();self.cfg=cfg
        self.store=store or Store()
        self.pair=Pairing(self.store.device)
        self.push=Push(self.store.device.with_name('notifications-v3.bin'))
        self.bridge.on_finish=self.notify
        self.bridge.on_approval=lambda:self.notify('approval')
        self.slots={};self.handoff=None
        self.watcher=None
        if cfg and self.pair.valid() and self.pair.origin!=cfg.binding:
            self.pair.revoke()
        self.key=self.pair.key if cfg and self.pair.valid() else secrets.token_bytes(32)
        self.published=None;self.loop=None
        self.renew=asyncio.Event();self.publisher=None
        self.url='';self.ready=False;self.clients=set();self.count=0;self.stop=threading.Event()
        self.restart=threading.Event();self.tunnel=None;self.runner=None
    def issue_handoff(self):
        if not self.cfg or not self.pair.valid() or self.key!=self.pair.key or not self.ready:
            raise Friendly('请先在 Safari 连上已配对的固定网址。')
        host=re.fullmatch(r'https://([a-z0-9-]{1,63})\.trycloudflare\.com',self.url)
        if not host:raise Friendly('当前地址暂不可用。')
        secret=secrets.token_bytes(32)
        self.handoff=(secret,time.monotonic()+120)
        return {'code':'PC34.'+host[1]+'.'+b64(secret)}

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
        self.handoff=None
        if self.cfg:self.pair.revoke()
        self.push.reset()
        if hasattr(self.bridge,'files'):
            self.bridge.files.clear();self.bridge.drafts.clear();self.bridge.tracking.clear()
        self.key=secrets.token_bytes(32);self.published=None
        for ws in list(self.clients):await ws.close(code=4001,message=b'revoked')
        if self.ready:self.announce()
    async def page(self,req):
        if self.cfg:raise web.HTTPNotFound()
        if req.path not in ['/','/app.js','/style.css','/manifest.webmanifest']:raise web.HTTPNotFound()
        f={'/manifest.webmanifest':'manifest.webmanifest','/':'index.html','/style.css':'style.css','/app.js':'app.js'}[req.path]
        return web.Response(body=(ROOT/'pages'/f).read_bytes(),content_type={'/manifest.webmanifest':'application/manifest+json','/':'text/html','/style.css':'text/css','/app.js':'text/javascript'}[req.path],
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
            i=0; out=0
            while not ws.closed and epoch==self.key:
                msg=await ws.receive(timeout=10 if i==0 else 150)
                if self.stop.is_set() or msg.type!=WSMsgType.BINARY:break
                via_code=False
                try:data=unpack(key,challenge,'in',i,msg.data)
                except InvalidTag:
                    ticket=self.handoff
                    if i or not self.cfg or not self.pair.valid() or not ticket or time.monotonic()>=ticket[1]:break
                    data=unpack(ticket[0],challenge,'in',0,msg.data)
                    if not isinstance(data,dict) or data.get('op')!='hello' or data.get('join')!=self.cfg.pages or epoch!=self.key:break
                    self.handoff=None
                    key=ticket[0];via_code=True
                i+=1
                if not isinstance(data,dict) or epoch!=self.key:break
                if self.cfg and self.pair.until and not self.pair.valid():
                    await ws.close(code=4001);break
                if i==1:
                    if data.get('op')!='hello':break
                    issued=b64(self.key) if via_code else None
                    if data.get('join') and not via_code:break
                    if self.cfg and not self.pair.valid():
                        if self.published!=epoch:break
                        fresh=secrets.token_bytes(32)
                        try:self.pair.save(self.cfg.binding,fresh)
                        except OSError:
                            await ws.close(code=4004);break
                        self.key=epoch=fresh
                        issued=b64(fresh);self.announce()
                    # One foreground connection per surface. Both share the same binding.
                    slot='home' if self.cfg and (via_code or data.get('surface')=='home') else 'browser'
                    previous=self.slots.get(slot)
                    self.slots[slot]=ws
                    if previous and previous is not ws:
                        self.clients.discard(previous)
                        asyncio.create_task(previous.close(code=4002,message=b'new connection'))
                    self.clients.add(ws);self.ui.put(('state','手机已连接'))
                    if self.cfg:self.push.load(hashlib.sha256(self.key).hexdigest())
                    result={'ok':True,'features':32,'draftAuto':True,'approvalInbox':True,'handoff':bool(self.cfg),'joinGist':self.cfg.gid if via_code else None,'push':bool(self.cfg),'subscribed':bool(self.push.sub),'pushError':self.push.last_error,'until':self.pair.until if self.cfg else 0,'issued':issued,'discovery':bool(self.cfg)}
                else:
                    if ws not in self.clients:break
                    try:
                        if data.get('op')=='handoff':
                            result=self.issue_handoff()
                        elif data.get('op') in ('pushKey','pushOn','pushOff'):
                            if not self.cfg or not self.pair.valid():raise Friendly('任务通知需要持久配对。')
                            self.push.load(hashlib.sha256(self.key).hexdigest())
                            try:result=self.push.request(data['op'],data)
                            except Exception:raise Friendly('此推送服务暂不支持或未能保存，请检查浏览器。')
                        else:result={'ok':True} if data.get('op')=='ping' else await self.bridge.handle(data)
                    except Friendly as e:result={'error':str(e)}
                    except Exception:result={'error':'操作未完成，请刷新确认，或在电脑端重启程序。'}
                if epoch!=self.key or ws.closed:break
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
            m=re.search(rb'https://[a-z0-9-]+\.trycloudflare\.com\b',line)
            if m and not self.url:self.url=m[0].decode()
            if b'Registered tunnel connection' in line and self.url:
                self.ready=True
                self.announce()
            elif b'Retrying connection' in line:self.ui.put(('state','正在重连外网…'))
    async def run(self, *, keep_bridge=False):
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
            for path in ('/','/app.js','/style.css','/manifest.webmanifest'):app.router.add_get(path,self.page)
            app.router.add_get('/ws',self.socket)
            self.runner=web.AppRunner(app,access_log=None,shutdown_timeout=2)
            await self.runner.setup();site=web.TCPSite(self.runner,'127.0.0.1',0);await site.start()
            port=self.runner.addresses[0][1]
            self.ui.put(('state','正在建立临时外网连接…'))
            self.tunnel=await asyncio.create_subprocess_exec(str(binary),'tunnel','--no-autoupdate','--protocol','http2',
                '--url',f'http://127.0.0.1:{port}',stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE,
                creationflags=0x08000000 if os.name=='nt' else 0)
            watcher=asyncio.create_task(self.read_tunnel())
            if self.cfg:self.publisher=asyncio.create_task(advertise(self))
            start=time.monotonic();warned=False
            while not self.stop.is_set():
                if self.tunnel.returncode is not None:raise Friendly('临时隧道已退出，请检查网络后重试。')
                if not self.bridge.alive:raise Friendly('Codex 已退出，请重新启动。')
                if not warned and time.monotonic()-start>40 and not self.ready:
                    self.ui.put(('state','外网连接较慢，请检查网络或重试。'));warned=True
                if self.restart.is_set() or (self.cfg and self.pair.until and not self.pair.valid()):
                    self.restart.clear()
                    await self.revoke()
                await asyncio.sleep(.2)
            watcher.cancel()
        except Friendly as e:self.ui.put(('error',str(e)))
        except Exception as e:self.ui.put(('error','启动失败（'+type(e).__name__+'），请检查 Codex 和网络。'))
        finally:
            if self.watcher:
                self.watcher.cancel()
                await asyncio.gather(self.watcher,return_exceptions=True)
            if self.publisher:
                self.publisher.cancel()
                with contextlib.suppress(asyncio.CancelledError):await self.publisher
            if self.tunnel and self.tunnel.returncode is None:
                with contextlib.suppress(ProcessLookupError):self.tunnel.terminate()
                await self.tunnel.wait()
            for ws in list(self.clients):await ws.close(code=1001)
            if self.runner:await self.runner.cleanup()
            if not keep_bridge:await self.bridge.close()
            self.ui.put(('ended',''))

def run_window():
    import ctypes
    with contextlib.suppress(Exception):ctypes.windll.shcore.SetProcessDpiAwareness(1)
    mutex=ctypes.windll.kernel32.CreateMutexW
    mutex.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p];mutex.restype=ctypes.c_void_p
    guard=mutex(None,False,'Local\\PocketCodexSingleV2')
    if guard and ctypes.windll.kernel32.GetLastError()==183:
        messagebox.showinfo('Pocket Codex','已在运行，请查看原窗口。');return
    root=tk.Tk();root.title('Pocket Codex');root.resizable(False,False);root.configure(bg='white')
    scale=max(1,root.winfo_fpixels('1i')/96)
    store=Store();cfg=None;host=None;closing=False;menu_after=False
    q=queue.Queue()
    font='Microsoft YaHei UI'
    def box(parent=root):
        return tk.Frame(parent,bg='white')
    def label(parent,text,size=10,fg='#65756F',bold=False):
        return tk.Label(parent,text=text,bg='white',fg=fg,font=(font,size,'bold' if bold else 'normal'),justify='left')
    def button(parent,text,cmd,primary=False):
        return tk.Button(parent,text=text,command=cmd,relief='flat',bd=0,padx=12,pady=8,font=(font,10),
                         bg='#096B55' if primary else '#EFF4F2',fg='white' if primary else '#153B31',cursor='hand2')
    label(root,'Pocket Codex',19,'#19372C',True).pack(pady=(20,6))
    body=box();body.pack(padx=24,pady=(4,22))
    menu=box(body);active=box(body)
    label(menu,'GitHub Pages 固定入口',12,'#153B31',True).pack(anchor='w',pady=(8,4))
    label(menu,'配置后首次扫码绑定 30 天。也可以直接使用单次扫码。',9).pack(anchor='w')
    fields=[]
    for title,example in [('Pages 首页','https://用户名.github.io/pocket-codex/'),('Secret Gist ID','Gist 地址末尾的 ID'),('GitHub Token','经典令牌，仅勾选 gist，保存在当前 Windows 账户')]:
        label(menu,title,10,'#19372C',True).pack(anchor='w',pady=(12,3))
        ent=tk.Entry(menu,width=42,font=(font,10),relief='solid',bd=1,show='*' if len(fields)==2 else '')
        ent.pack(fill='x',ipady=6)
        helptext=label(menu,example,9);helptext.pack(anchor='w',pady=(2,0))
        fields.append(ent)
    foot=box(menu);foot.pack(fill='x',pady=(18,6))
    def setup():
        nonlocal host,menu_after
        host=None;menu_after=False;active.pack_forget();menu.pack()
        for e in fields:e.delete(0,'end')
        if cfg:
            fields[0].insert(0,cfg.pages);fields[1].insert(0,cfg.gid)
        helptext.configure(text='已保存 Token，留空沿用。输入新令牌即可更换。' if cfg else '经典令牌，仅勾选 gist。用 Windows DPAPI 加密保存。')
        clear.configure(state='normal' if cfg or store.file.exists() or store.device.exists() else 'disabled')
        unlink.configure(state='normal' if store.device.exists() else 'disabled')
    def save():
        nonlocal cfg
        try:
            nxt=settings(fields[0].get(),fields[1].get(),fields[2].get().strip() or (cfg.token if cfg else ''))
            if not cfg or cfg.binding!=nxt.binding:
                if store.device.exists() and not messagebox.askyesno('更换地址','修改入口或 Gist 将撤销原设备，继续吗？'):return
                Pairing(store.device).revoke()
            store.save(nxt);cfg=nxt
        except ValueError as e:messagebox.showerror('请检查配置',str(e));return
        except OSError:messagebox.showerror('保存失败','请检查当前 Windows 账户的本地应用数据目录。');return
        fields[2].delete(0,'end');start(cfg)
    def forget(all_config=False):
        nonlocal cfg
        if not messagebox.askyesno('确认操作','清除本地配置并撤销手机绑定？' if all_config else '撤销旧手机的绑定？'):return
        try:
            Pairing(store.device).revoke()
            Push(store.device.with_name('notifications-v3.bin')).reset()
            if all_config:store.save(None);cfg=None
        except OSError:messagebox.showerror('操作失败','无法修改本地配置。');return
        setup()
    button(foot,'仅本次扫码',lambda:start(None)).pack(side='left')
    button(foot,'保存并启动',save,True).pack(side='right')
    clean=box(menu);clean.pack(fill='x',pady=(4,0))
    unlink=button(clean,'撤销绑定',forget);unlink.pack(side='left')
    clear=button(clean,'清除配置',lambda:forget(True));clear.pack(side='right')
    status=label(active,'准备中',10,'#08765F');status.pack()
    mode=label(active,'',9);mode.pack()
    width=round(280*scale)
    canvas=tk.Canvas(active,width=width,height=width,bg='white',bd=0,highlightthickness=0)
    canvas.pack(pady=6,padx=16)
    caption=label(active,'',11,'#19372C',True);caption.pack()
    label(active,'请勿分享二维码。退出将关闭本次远程入口。',9).pack(pady=(6,14))
    actions=box(active);actions.pack()
    def draw(url):
        canvas.delete('all');qr=qrcode.QRCode(border=4,error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(url);qr.make(fit=True);cells=qr.get_matrix();n=len(cells);px=width//n;pad=(width-px*n)//2
        for y,row in enumerate(cells):
            for x,black in enumerate(row):
                if black:canvas.create_rectangle(pad+x*px,pad+y*px,pad+(x+1)*px,pad+(y+1)*px,fill='#102621',outline='')
    def start(config):
        nonlocal host
        fields[2].delete(0,'end');menu.pack_forget();active.pack()
        canvas.delete('all');left.configure(state='disabled',text='刷新二维码')
        mid.configure(state='normal');caption.configure(text='固定入口 · 30 天' if config else '仅本次扫码')
        mode.configure(text='')
        status.configure(text='正在准备…',fg='#08765F')
        host=Host(q,config,store)
        threading.Thread(target=asyncio.run,args=(host.run(),),daemon=True).start()
    def reset():
        if left.cget('text')=='重试启动':start(host.cfg);return
        if left.cget('text')=='重试发布':
            if host.loop and not host.loop.is_closed():host.loop.call_soon_threadsafe(host.renew.set)
            return
        if host.cfg and host.pair.valid() and not messagebox.askokcancel('撤销并重新配对','旧手机将立即失去访问权限，需要重新扫码。继续吗？'):return
        canvas.delete('all');left.configure(state='disabled');host.restart.set()
    def close(to_menu=False):
        nonlocal closing,menu_after
        if not host or left.cget('text')=='重试启动':
            if to_menu:setup()
            else:root.destroy()
            return
        if host.bridge.active and not messagebox.askokcancel('断开远程','有任务在执行，退出可能中断任务。继续吗？'):return
        closing=not to_menu;menu_after=to_menu;host.stop.set()
        status.configure(text='正在断开…');canvas.delete('all')
        left.configure(state='disabled');mid.configure(state='disabled')
    left=button(actions,'刷新二维码',reset);left.pack(side='left',padx=3)
    mid=button(actions,'停止与设置',lambda:close(True));mid.pack(side='left',padx=3)
    button(actions,'停止并退出',close,True).pack(side='left',padx=3)
    install_controls(root,active,lambda:host)
    def pump():
        while not q.empty():
            kind,data=q.get_nowait()
            if kind=='ended':
                if closing:root.destroy();return
                if menu_after:setup()
                else:left.configure(text='重试启动',state='normal')
            elif not closing and not menu_after and host:
                if kind=='connection':mode.configure(text=data)
                if kind=='qr':
                    caption.configure(text='用手机相机扫码，在浏览器中打开')
                    draw(data);left.configure(state='normal',text='刷新二维码')
                    status.configure(text='等待手机连接',fg='#08765F')
                if kind=='remembered':
                    canvas.delete('all')
                    canvas.create_oval(width*.27,width*.24,width*.73,width*.70,fill='#E4F5ED',outline='')
                    canvas.create_line(width*.39,width*.47,width*.47,width*.55,width*.62,width*.39,width=max(4,int(5*scale)),fill='#096B55',capstyle='round',joinstyle='round')
                    canvas.create_text(width/2,width*.83,text='已配对  ·  30 天有效',fill='#16372D',font=(font,11,'bold'))
                    caption.configure(text='有效期至 '+data)
                    left.configure(state='normal',text='撤销并重配');status.configure(text='手机已连接' if host.clients else '地址已更新，打开固定网址即可',fg='#08765F')
                if kind=='state':
                    if data=='正在更新加密地址…':canvas.delete('all');left.configure(state='disabled')
                    status.configure(text=data,fg='#08765F')
                if kind in ('error','failed'):
                    canvas.delete('all');status.configure(text=data,fg='#B44534')
                    if kind=='failed':
                        caption.configure(text='两分钟后重试，或点「停止与设置」')
                        left.configure(state='normal',text='重试发布')
        root.after(150,pump)
    try:cfg=store.load()
    except (OSError,ValueError,TypeError,KeyError):
        messagebox.showwarning('配置不可用','无法解密或读取配置，请重新填写。',parent=root)
    root.protocol('WM_DELETE_WINDOW',close)
    if cfg:start(cfg)
    else:setup()
    pump();root.mainloop()
if __name__=='__main__':run_window()
