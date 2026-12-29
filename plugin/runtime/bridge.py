"""Small, allow-listed interface to Codex app-server over stdio or a shared socket."""
import asyncio, contextlib, json, os, shutil, sys, uuid, sqlite3
from pathlib import Path

from transfers import Files, TransferError, IMAGES
import aiohttp
from urllib.parse import urlsplit
import time

def codex_home():
    return Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').resolve()

def published_replies():
    """Read only indexes. A new publication is distinct from edits and tool progress."""
    path=codex_home()/'state_5.sqlite'
    try:
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.35)) as db:
            return {tid:(last,bool(unread),rev) for tid,last,unread,rev in db.execute(
                "SELECT r.thread_id,r.last_published_turn,r.first_unread_turn,r.revision "
                "FROM thread_read_receipts r JOIN threads t ON t.id=r.thread_id "
                "WHERE t.archived=0 AND t.source IN ('vscode','appServer','app_server') "
                "AND t.attached_thread_parent_id IS NULL")}
    except (OSError,sqlite3.Error):return None

def notice_target(tid):
    return uuid.uuid5(uuid.NAMESPACE_URL,'pocket-codex/notice/'+tid).hex

def last_answer(turn):
    return next((item.get('text','') for item in reversed(turn.get('items',[]))
        if item.get('type')=='agentMessage' and item.get('phase') not in ('commentary','analysis')
        and item.get('text')), '')

def cli():
    local=Path(os.environ.get('LOCALAPPDATA',''))/'Programs'/'OpenAI'/'Codex'/'bin'/'codex.exe'
    exe=str(local) if local.is_file() else shutil.which('codex.exe') or shutil.which('codex')
    if not exe:raise Friendly('找不到 Codex CLI，请先安装并登录 Codex。')
    return exe

def child_args():
    env={k:v for k,v in os.environ.items() if not k.startswith(('CODEX_THREAD_','CODEX_SESSION_','CODEX_MCP_','CODEX_INTERNAL_','CODEX_SANDBOX_','POCKET_CODEX_'))}
    return dict(cwd=str(Path.home()),env=env,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,creationflags=0x08000000 if os.name=='nt' else 0)

class ProxyTransport(asyncio.Transport):
    """Use the CLI's byte proxy on Windows, where asyncio lacks Unix sockets."""
    def __init__(self,proc,proto):
        self.proc=proc
        self.proto=proto
        self.pump=asyncio.create_task(self.receive())
    def write(self,data):self.proc.stdin.write(data)
    def is_closing(self):return self.proc.stdin.is_closing()
    def close(self):self.proc.stdin.close()
    def abort(self):self.close()
    def get_extra_info(self,name,default=None):return default
    def pause_reading(self):self.proc.stdout._transport.pause_reading()
    def resume_reading(self):self.proc.stdout._transport.resume_reading()
    async def receive(self):
        exc=None
        try:
            while data:=await self.proc.stdout.read(65536):self.proto.data_received(data)
        except Exception as e:exc=e
        finally:
            self.close()
            self.proto.connection_lost(exc)

class ProxyConnector(aiohttp.BaseConnector):
    def __init__(self,path):
        super().__init__(force_close=True)
        self.path=path
        self.pipes=[]
    async def _create_connection(self,req,traces,timeout):
        proc=await asyncio.create_subprocess_exec(cli(),'app-server','proxy','--sock',str(self.path),**child_args())
        proto=self._factory()
        pipe=ProxyTransport(proc,proto)
        self.pipes.append(pipe)
        proto.connection_made(pipe)
        return proto
    async def shutdown(self):
        for pipe in self.pipes:
            pipe.close()
            await stop_child(pipe.proc)
            pipe.pump.cancel()
            await asyncio.gather(pipe.pump,return_exceptions=True)

async def stop_child(proc):
    if proc and proc.returncode is None:
        proc.stdin.close()
        try:await asyncio.wait_for(proc.wait(),2)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):proc.terminate()
            await proc.wait()


HERE = Path(__file__).resolve().parent
MOBILE = Path(os.environ['LOCALAPPDATA'])/'PocketCodex'/'mobile'
class Friendly(Exception): pass
class WriterBusy(Friendly): pass

def rpc_error(err):
    msg=str(err.get('message','')).lower()
    if 'already has an active writer' in msg:return WriterBusy('原对话由另一个 Codex 实例打开。')
    if 'not found' in msg:return Friendly('对话或接口暂不可用，请刷新列表并核对 Codex 版本。')
    if 'in progress' in msg or 'active turn' in msg:return Friendly('这段对话正在运行，请稍后再试。')
    return Friendly('Codex 未能完成操作，请在电脑端查看这条对话。')


def check_disk(path):
    """A separate stdio process reports other live turns as interrupted. Fail closed."""
    if not path: return 'unknown'
    try:
        with open(path,'rb') as f:
            size=f.seek(0,2)
            pos=max(0,size-8*1024*1024)
            f.seek(pos)
            if pos:f.readline()
            data=f.read()
        if data and not data.endswith(b'\n'): return 'unknown'
        for b in reversed(data.splitlines()):
            if b'event_msg' not in b[:180]:continue
            d=json.loads(b)
            if d.get('type')!='event_msg':continue
            t=d['payload'].get('type')
            if t in ('task_started','turn_started'):return 'desktop'
            if t in ('task_complete','turn_complete','turn_aborted'):return 'idle'
        return 'unknown'
    except (OSError,ValueError,KeyError): return 'unknown'

def task_clock(thread,working,active_id=None):
    """A separate stdio reader can label a running desktop turn interrupted.
    Require a live task and an unfinished, matching turn before timing it."""
    turns=thread.get('turns') or []
    if not working or not turns:return {}
    turn=turns[-1]
    if active_id and active_id!=turn.get('id'):return {}
    if turn.get('completedAt') is not None or turn.get('status') in ('completed','failed'):return {}
    started=turn.get('startedAt')
    if not isinstance(started,(int,float)) or started<=0:return {}
    if started>100000000000:started/=1000
    return {'startedAt':started,'elapsedMs':max(0,int((time.time()-started)*1000))}

def title(t):
    return ' '.join((t.get('name') or t.get('preview') or '新对话').split())[:65]
def parent_id(t):
    # Local thread/list may omit forkedFromId even when thread/read reports it.
    if t.get('forkedFromId'):return t['forkedFromId']
    if not t.get('path'):return None
    try:
        with open(t['path'],'rb') as f:head=json.loads(f.readline(256*1024))
        meta=head['payload']
        if head.get('type')=='session_meta' and meta.get('id')==t['id']:
            return meta.get('forked_from_id')
    except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
    return None

def brief(t):
    return dict(id=t['id'],title=title(t),folder=Path(t.get('cwd') or '').name or '本机',time=t.get('updatedAt',0))

def messages(t):
    out=[]
    for turn in t.get('turns',[])[-36:]:
        for i in turn.get('items',[]):
            if i['type']=='userMessage':
                text='\n'.join(x.get('text','') for x in i.get('content',[]) if x.get('type')=='text')
                if text:out.append(dict(role='me',text=text[-14000:]))
            elif i['type']=='agentMessage' and i.get('text'):
                out.append(dict(role='bot',text=i['text'][-24000:]))
        if turn.get('status')=='failed':
            out.append(dict(role='notice',text='这轮任务失败了，请在电脑端查看详情。'))
    # Keep the last part of long conversations within a mobile-sized response.
    n=0; keep=[]
    for m in reversed(out[-65:]):
        n+=len(m['text'])
        if n>85000:break
        keep.append(m)
    return list(reversed(keep))

class Bridge:
    def __init__(self):
        self.seq=0; self.pending={}; self.known={}; self.fresh=set(); self.active={}; self.owned=set()
        self.approvals={}; self.notices={}; self.stamps={}; self.lock=asyncio.Lock()
        self.process=None;self.reader=None; self.stream={}; self.parents={}; self.visible=set()
        self.session=None; self.ws=None; self.shared=False; self.endpoint=''
        self.sidebar={}
        self.lineage_checked=set()
        self.publications=None
        self.phone_unread={}
        self.delivered={}
        self.on_reply=None

        self.successor=None
        self.proxy=None; self.queued={}; self.queue_missing={}; self.releases=set()
        self.early_done=set()
        self.files=Files();self.models={};self.drafts={};self.shared_watch={}
        self.tracking={};self.on_finish=None;self.on_approval=None;self.patch_details={}
    @property
    def alive(self):
        if not self.reader or self.reader.done():return False
        if self.shared:return self.ws is not None and not self.ws.closed
        return self.process is not None and self.process.returncode is None

    async def initialize(self):
        self.reader=asyncio.create_task(self.consume())
        result=await self.call('initialize',{'clientInfo':{'name':'pocket_codex','title':'Pocket Codex','version':'3.4.0'},
            'capabilities':{'experimentalApi':True}})
        if not result.get('codexHome') or not codex_home().samefile(result['codexHome']):
            raise Friendly('共享服务的 Codex 目录与当前用户配置不匹配。')
        await self.write({'method':'initialized','params':{}})

    async def open_shared(self,endpoint):
        connector=None
        if endpoint.startswith(('ws://','wss://')):
            u=urlsplit(endpoint)
            if u.hostname not in ('127.0.0.1','::1') or not u.port or u.username or u.password or u.query or u.fragment:
                raise Friendly('仅支持本机回环地址。')
            url=endpoint
        else:
            path=Path(endpoint.removeprefix('unix://'))
            if not path.is_absolute() or (os.name=='nt' and str(path).startswith('\\\\')):raise Friendly('请选择本机控制套接字的绝对路径。')
            if os.name=='nt':
                self.proxy=connector=ProxyConnector(path)
            else:connector=aiohttp.UnixConnector(path=str(path))
            url='http://localhost/'
        # Do not follow WebSocket redirects to a different origin.
        async def reject_redirect(session,trace_ctx,params):
            raise Friendly('已拒绝共享服务重定向。')
        trace=aiohttp.TraceConfig()
        trace.on_request_redirect.append(reject_redirect)
        self.session=aiohttp.ClientSession(connector=connector,trust_env=False,trace_configs=[trace])
        self.ws=await self.session.ws_connect(url,heartbeat=30,compress=0,max_msg_size=96*1024*1024)
        self.shared=True;self.endpoint=endpoint
        await self.initialize()

    @staticmethod
    def shared_address():
        explicit=os.environ.get('POCKET_CODEX_SHARED_ENDPOINT','').strip()
        default=codex_home()/'app-server-control'/'app-server-control.sock'
        if explicit:return (str(default) if explicit=='unix://' else explicit),'explicit'
        if os.environ.get('POCKET_CODEX_DISABLE_SHARED')=='1':return '','disabled'
        # Windows may not expose AF_UNIX socket files through Path.is_file().
        if not default.parent.is_dir():return '','missing'
        return str(default),'auto'

    async def loaded_desktop(self):
        # A stored conversation alone doesn't establish a live writer.
        loaded=set((await self.call('thread/loaded/list',{'limit':200})).get('data',[]))
        if not loaded:return set()
        recent=await self.call('thread/list',{'limit':100,'sourceKinds':['vscode'],
            'currentAccountOnly':True,'sortKey':'updated_at','archived':False})
        return {t['id'] for t in recent['data'] if t.get('id') in loaded and
                t.get('source')=='vscode' and not t.get('ephemeral') and not t.get('forkedFromId')}

    def can_handoff(self):
        return self.alive and not (self.active or self.pending or self.approvals or
            self.queued or self.tracking or self.shared_watch or self.owned or
            self.fresh or self.releases or self.successor)

    async def open(self):
        address,mode=self.shared_address()
        if address:
            try:
                await asyncio.wait_for(self.open_shared(address),6)
                return
            except Exception:
                await self.close()
                if mode=='explicit':raise Friendly('指定共享服务不可用，请核对本机地址和 Codex 用户目录。') from None
        try:
            self.process=await asyncio.create_subprocess_exec(cli(),'app-server','--stdio','-c','thread_unload_delay_secs=1',
                limit=96*1024*1024,**child_args())
            await self.initialize()
        except BaseException:
            await self.close()
            raise
    async def close(self):
        for task in list(self.releases):task.cancel()
        if self.releases:await asyncio.gather(*self.releases,return_exceptions=True)
        if self.ws is not None:
            with contextlib.suppress(Exception):await asyncio.wait_for(self.ws.close(),1)
        if self.session is not None:await self.session.close()
        if self.proxy:await self.proxy.shutdown()
        await stop_child(self.process)
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader,return_exceptions=True)
        self.reader=self.process=self.proxy=self.ws=self.session=None
        self.shared=False;self.endpoint=''
        for obj in (self.owned,self.active,self.approvals,self.stream,self.fresh,self.early_done):obj.clear()
    async def write(self,m):
        if not self.alive:raise Friendly('Codex 已断开，请在电脑上重新启动。')
        if self.shared:
            await self.ws.send_str(json.dumps(m,ensure_ascii=False))
        else:
            self.process.stdin.write((json.dumps(m,ensure_ascii=False)+'\n').encode())
            await self.process.stdin.drain()
    async def call(self,method,params):
        self.seq+=1; n=self.seq; f=asyncio.get_running_loop().create_future(); self.pending[n]=f
        try:
            await self.write({'id':n,'method':method,'params':params})
            return await asyncio.wait_for(f,35)
        except asyncio.TimeoutError:raise Friendly('Codex 响应较慢，请刷新确认任务状态，避免重复发送。')
        finally:self.pending.pop(n,None)
    async def consume(self):
        try:
            while True:
                if self.shared:
                    frame=await self.ws.receive()
                    if frame.type not in (aiohttp.WSMsgType.TEXT,aiohttp.WSMsgType.BINARY):break
                    line=frame.data
                else:line=await self.process.stdout.readline()
                if not line:break
                try:m=json.loads(line)
                except ValueError:continue
                if not isinstance(m,dict):continue
                if 'method' in m:
                    await self.event(m)
                    continue
                f=self.pending.get(m.get('id'))
                if f and not f.done():
                    if 'error' in m:f.set_exception(rpc_error(m['error']))
                    else:f.set_result(m.get('result') or {})
        finally:
            for f in list(self.pending.values()):
                if not f.done():f.set_exception(Friendly('Codex 连接已断开，请重启 Pocket Codex 并核对对话。'))

    async def release(self,tid):
        async with self.lock:
            if tid not in self.owned or tid in self.active or tid in self.fresh:return
            self.owned.discard(tid)
            with contextlib.suppress(Exception):await self.call('thread/unsubscribe',{'threadId':tid})

    def release_later(self,tid):
        task=asyncio.create_task(self.release(tid))
        self.releases.add(task)
        task.add_done_callback(self.releases.discard)

    async def catalog(self):
        data=await self.call('model/list',{'limit':100})
        self.models={m['model']:{'id':m['model'],'name':m['displayName'],'efforts':[e['reasoningEffort'] for e in m['supportedReasoningEfforts']],
            'image':'image' in m.get('inputModalities',['image','text'])} for m in data['data'] if not m.get('hidden')}
        return list(self.models.values())

    def draft(self,tid,text=None,version=None):
        old=self.drafts.get(tid,{'text':'','rev':0})
        if text is None:return old
        if not isinstance(text,str) or len(text)>12000:raise Friendly('草稿超过 12000 字。')
        if version!=old['rev']:return dict(old,conflict=True)
        if text==old['text'] and tid in self.drafts:return old
        updated={'text':text,'rev':uuid.uuid4().hex}
        self.drafts.pop(tid,None)
        self.drafts[tid]=updated
        if len(self.drafts)>100:
            # Prefer recycling an empty editor before evicting a written draft.
            victim=next((k for k,d in self.drafts.items() if k!=tid and not d['text']),next(iter(self.drafts)))
            self.drafts.pop(victim)
        return updated

    def finish(self,tid,status,turn=None):
        if tid in self.tracking:
            self.tracking.pop(tid,None)
            if self.on_reply and turn and turn.get('id'):
                self.queue_reply(tid,turn['id'],status,turn)
            elif self.on_finish:self.on_finish(status)

    def queue_reply(self,tid,turn_id,status='completed',turn=None):
        if not turn_id or not self.on_reply or (tid,turn_id) in self.delivered:return
        self.delivered[tid,turn_id]=time.monotonic()
        if len(self.delivered)>512:self.delivered.pop(next(iter(self.delivered)))
        self.on_reply(tid,turn_id,status,turn)

    async def watch_replies(self):
        fresh=await asyncio.to_thread(published_replies)
        if fresh is None:return
        before,self.publications=self.publications,fresh
        if before is None:return
        for tid,(last,unread,rev) in fresh.items():
            if not last or last==before.get(tid,(None,))[0]:continue
            self.phone_unread[tid]=last
            self.queue_reply(tid,last)

    async def reply_detail(self,tid,turn_id,turn=None):
        # A database ID alone never authorizes reading or pushing a conversation.
        page=await self.call('thread/list',dict(currentAccountOnly=True,archived=False,
            modelProviders=[],useStateDbOnly=True,includedThreadIds=[tid],limit=1,
            sourceKinds=['vscode','appServer','cli']))
        row=next((t for t in page['data'] if t.get('id')==tid and not t.get('ephemeral')
                  and not t.get('attachedToThreadId')),None)
        if not row:return None
        if not turn or turn.get('id')!=turn_id or not last_answer(turn):
            try:
                result=await self.call('thread/turns/list',dict(threadId=tid,limit=6,itemsView='full',sortDirection='desc'))
                turns=result['data']
            except (Friendly,KeyError):
                full=(await self.call('thread/read',dict(threadId=tid,includeTurns=True)))['thread']
                if full.get('id')!=tid:return None
                turns=full.get('turns',[])
            turn=next((t for t in turns if t.get('id')==turn_id),None)
        if not turn or turn.get('status') not in ('completed','failed','interrupted'):return None
        return dict(title=title(row),body=last_answer(turn),target=notice_target(tid),status=turn['status'])

    async def poll_queue(self):
        # Only watch our own submissions. Correlate by client id, never by text.
        for tid,(ident,started) in list(self.tracking.items()):
            if not ident:continue
            if time.monotonic()-started>86400:
                self.tracking.pop(tid,None);continue
            try:
                t=(await self.call('thread/read',{'threadId':tid,'includeTurns':True}))['thread']
                if t['id']!=tid or self.tracking.get(tid)!=(ident,started):continue
                turn=next((r for r in reversed(t.get('turns',[])) if any(i.get('type')=='userMessage' and i.get('clientId')==ident for i in r.get('items',[]))),None)
                if turn and turn.get('status') in ('completed','failed','interrupted') and await asyncio.to_thread(check_disk,t.get('path'))!='desktop':
                    self.finish(tid,turn['status'],turn)
            except (Friendly,KeyError):pass

    async def enqueue(self,tid,text,inputs=None,options=None):
        if options:raise Friendly('桌面队列沿用原对话设置。请选“跟随对话”后再发送，附件仍保留。')
        # Never replay a possibly accepted turn/start. Only route a rejected resume.
        ident=str(uuid.uuid4())
        params={'threadId':tid,'clientUserMessageId':ident,'input':inputs or [{'type':'text','text':text,'text_elements':[]}]}
        reply=await self.call('thread/queue/add',params)
        receipt=reply.get('queuedSubmission') or {}
        if not receipt.get('id') or receipt.get('clientUserMessageId')!=ident:
            raise Friendly('无法核实排队回执，请先核对电脑原对话，避免重复发送。')
        self.tracking[tid]=(ident,time.monotonic())
        self.queue_missing.pop(tid,None)
        self.queued[tid]=(receipt['id'],ident,text,time.monotonic())
        self.notices.pop(tid,None)
        return {'ok':True,'queued':True,'queuePreview':text}

    async def queue_status(self,tid,t):
        qid,ident,_,started=self.queued[tid]
        if any(i.get('type')=='userMessage' and i.get('clientId')==ident for tr in t.get('turns',[]) for i in tr.get('items',[])):
            self.queued.pop(tid,None)
            self.queue_missing.pop(tid,None)
            return ''
        try:
            result=await self.call('thread/queue/list',{'threadId':tid,'limit':100})
            if not result.get('nextCursor') and not any(q.get('id')==qid for q in result['data']):
                # A submission may wait for minutes. Allow the original history
                # to catch up from the moment the queue entry disappears.
                now=time.monotonic()
                if now-self.queue_missing.setdefault(tid,now)<12:
                    return '消息已离开队列，正在核对原对话…'
                self.queued.pop(tid,None)
                self.queue_missing.pop(tid,None)
                return '队列已更新，请核对原对话记录后再决定是否重发。'
            self.queue_missing.pop(tid,None)
        except Friendly:return '队列状态暂时无法确认，请在电脑端核对，避免重发。'
        return ('已排队，等待电脑端接收。' if time.monotonic()-started<20 else
                '消息仍在排队，请打开电脑端这条原对话。请勿重复发送。')

    def valid_request(self,a):
        tid,turn=a[0],a[4]
        if not turn:return False
        if self.shared and self.shared_watch.get(tid)==turn:return True
        active=self.active.get(tid)
        return active==turn or (not self.shared and active=='starting')

    def approvals_for_phone(self,tid=None,detail=False):
        rows=[]
        for key,a in list(self.approvals.items()):
            if tid and a[0]!=tid:continue
            if not self.valid_request(a):continue
            thread=self.known.get(a[0])
            if not thread:continue
            kind='命令' if 'commandExecution' in a[3] else '本轮权限' if 'permissions' in a[3] else '文件修改'
            row=dict(key=key,id=a[0],title=title(thread),kind=kind,canAccept=a[6],canDecline=a[7])
            if detail:row['detail']=a[2]
            rows.append(row)
        return rows

    async def event(self,m):
        method=m['method']; p=m.get('params') or {}; tid=p.get('threadId')
        if method in ('item/started','item/fileChange/patchUpdated') and (tid in self.active or tid in self.shared_watch):
            obj=p.get('item') or {}
            if method=='item/fileChange/patchUpdated' or obj.get('type')=='fileChange':
                ref=(tid,p.get('turnId'),p.get('itemId') or obj.get('id'))
                changes=p.get('changes') or obj.get('changes')
                if all(ref) and isinstance(changes,list) and changes:
                    detail=json.dumps(changes,ensure_ascii=False,indent=2)
                    self.patch_details[ref]=detail[:10001]
                    while len(self.patch_details)>24:self.patch_details.pop(next(iter(self.patch_details)))
        if method in ('turn/completed','thread/closed'):
            self.patch_details={k:v for k,v in self.patch_details.items() if k[0]!=tid}
        if 'id' in m:
            # Another client may be waiting for its own approvals. Never answer for it.
            watched=self.shared and tid in self.shared_watch and p.get('turnId')==self.shared_watch[tid]
            if self.shared and not watched and (tid not in self.active or self.active[tid]!=p.get('turnId')):return
            if (tid in self.active or watched) and method in ('item/commandExecution/requestApproval','item/fileChange/requestApproval','item/permissions/requestApproval'):
                turn=p.get('turnId')
                if not turn or (not watched and self.active.get(tid) not in ('starting',turn)):return
                if any(a[1]==m['id'] and a[0]==tid for a in self.approvals.values()):return
                permission=method=='item/permissions/requestApproval'
                command=method=='item/commandExecution/requestApproval'
                allowed=p.get('availableDecisions')
                yes=allowed is None or 'accept' in allowed
                no=allowed is None or 'decline' in allowed
                rights=p.get('permissions') if permission else None
                if permission and (not isinstance(rights,dict) or not rights or set(rights)-{'fileSystem','network'}):yes=False
                lines=['电脑端任务' if watched else '手机发起的任务']
                for name,label in [('command','命令'),('cwd','目录'),('grantRoot','授权目录'),('reason','原因'),('networkApprovalContext','网络请求'),('additionalPermissions','附加权限'),('permissions','仅本轮权限')]:
                    val=p.get(name)
                    if val is None or val=='':continue
                    lines.append(label+'\n'+(val if isinstance(val,str) else json.dumps(val,ensure_ascii=False,indent=2)))
                if command and not (p.get('command') or p.get('networkApprovalContext')):yes=False
                if 'fileChange' in method:
                    changes=self.patch_details.get((tid,turn,p.get('itemId')))
                    if changes:lines.append('修改详情\n'+changes)
                    if p.get('grantRoot'):
                        lines.append('此请求可能授予整个会话的目录写入权限，手机仅支持单次操作。')
                        yes=False
                    if not (p.get('reason') or changes):yes=False
                detail='\n\n'.join(lines)
                if len(detail)>10000:
                    detail='审批内容过长，无法完整展示。请在电脑核对或拒绝本次请求。';yes=False
                if not yes:detail+='\n\n手机无法核对单次授权范围，请在电脑处理或拒绝请求。'
                key=uuid.uuid4().hex
                self.approvals[key]=(tid,m['id'],detail,method,turn,rights,yes,no)
                if self.on_approval:self.on_approval()
            elif not watched:
                await self.write({'id':m['id'],'error':{'code':-32601,'message':'Unsupported mobile request'}})
                if tid:self.notices[tid]='手机暂不支持这项交互，请回电脑查看。'
            return
        if method=='thread/closed':
            self.shared_watch.pop(tid,None)
            self.stream.pop(tid,None)
            self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
        if method=='thread/closed' and tid in self.owned:
            self.fresh.discard(tid)
            self.owned.discard(tid)
            self.active.pop(tid,None)
            self.stream.pop(tid,None)
            self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
        if method=='turn/started' and self.active.get(tid)=='starting' and not self.shared:
            self.active[tid]=p['turn']['id']
        if method=='turn/completed':
            turn_id=p['turn']['id']
            if turn_id and self.shared_watch.get(tid)==turn_id:
                self.stream.pop(tid,None)
                self.shared_watch.pop(tid,None)
                self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
                self.release_later(tid)
            if self.active.get(tid)=='starting':
                self.early_done.add((tid,turn_id))
            elif self.active.get(tid)!=turn_id:return
            self.active.pop(tid,None)
            self.release_later(tid)
            self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
            status=p['turn'].get('status')
            self.finish(tid,status,p['turn'])
            if status=='failed':self.notices[tid]='任务失败，请在电脑端检查登录、额度和网络。'
            elif status=='interrupted':self.notices[tid]='任务已停止'
            self.mark(tid)
        if method=='serverRequest/resolved':
            self.approvals={k:v for k,v in self.approvals.items() if v[1]!=p.get('requestId') or (tid and v[0]!=tid)}
        watched=bool(self.shared and tid in self.shared_watch and p.get('turnId')==self.shared_watch[tid])
        own=tid in self.active and (not self.shared or p.get('turnId')==self.active[tid])
        if method=='item/agentMessage/delta' and (own or watched):
            oldid,old=self.stream.get(tid,(None,''))
            self.stream[tid]=(p.get('itemId'),((old if p.get('itemId')==oldid else '')+p.get('delta',''))[-24000:])
        if method=='turn/completed' or (method=='item/completed' and p.get('item',{}).get('type')=='agentMessage' and (own or watched)):
            self.stream.pop(tid,None)
    def mark(self,tid):
        try:self.stamps[tid]=Path(self.known[tid]['path']).stat().st_size
        except (OSError,KeyError,TypeError):pass
    def describe(self,t):
        tid=t['id']
        parent=t.get('forkedFromId') or self.parents.get(tid)
        source=t.get('source')
        kind='fork' if parent else 'exec' if source=='exec' else 'cli' if source=='cli' else 'mobile' if t.get('originator')=='pocket_codex' else 'desktop' if source=='vscode' else 'other'
        root=tid
        seen=set()
        while root in self.parents and root not in seen:
            seen.add(root)
            root=self.parents[root]
        original=root if parent and root in self.visible and root not in seen else None
        return {**brief(t),'kind':kind,'originalId':original}

    async def sidebar_pages(self,method,params):
        cursor=None
        seen=set()
        while True:
            request={**params,'limit':100}
            if cursor:request['cursor']=cursor
            page=await self.call(method,request)
            for item in page['data']:yield item
            cursor=page.get('nextCursor')
            if not cursor:break
            if cursor in seen:raise Friendly('对话分页没有更新，请稍后刷新。')
            seen.add(cursor)

    async def listing(self):
        # The default provider and filesystem scan can omit other desktop chats
        # and report old timestamps. Keep the native account filter on every page.
        opts=dict(currentAccountOnly=True,archived=False,modelProviders=[],
                  useStateDbOnly=True,sortKey='updated_at',sortDirection='desc')
        sources=['vscode','appServer','cli','exec','unknown']
        try:
            projects=[p async for p in self.sidebar_pages('project/list',{})]
            sections=[s async for s in self.sidebar_pages('threadSection/list',{})]
        except Friendly:
            projects,sections=[],[]
        rows={}
        async for t in self.sidebar_pages('thread/list',{**opts,'sourceKinds':sources}):
            if not t.get('ephemeral') and t.get('cwd') and not t.get('attachedToThreadId'):
                rows[t['id']]=t
        # Section membership alone does not encode the manually dragged order.
        groups=[]
        for s in sections:
            order=[]
            query={**opts,'sourceKinds':sources,'sectionId':s['id'],
                   'sortKey':'section_position','sortDirection':'asc'}
            async for t in self.sidebar_pages('thread/list',query):
                if t['id'] in rows:order.append(t['id'])
            groups.append(dict(id=s['id'],name=s['name'],pinned=s['name']=='Pinned',ids=order))
        roots={}
        def normal(path):
            return os.path.normcase(os.path.normpath(str(path).removeprefix('\\\\?\\')))
        for p in projects:
            for root in p.get('roots',[]):
                path=root.get('path') if isinstance(root,dict) else root
                if path:roots.setdefault(normal(path),p['id'])
        def inspect_rows():
            return {tid:parent_id(t) for tid,t in rows.items() if tid not in self.lineage_checked}
        found=await asyncio.to_thread(inspect_rows)
        self.lineage_checked=set(rows)
        self.parents.update({tid:v for tid,v in found.items() if isinstance(v,str) and v!=tid})
        self.visible=set(rows)
        self.known.update(rows)
        self.sidebar={'projects':[dict(id=p['id'],name=p['name']) for p in projects],
                      'sections':groups}
        receipts=await asyncio.to_thread(published_replies) or {}
        result=[]
        pinned_ids={tid for s in groups if s['pinned'] for tid in s['ids']}
        for tid,t in rows.items():
            project=t.get('projectId') or roots.get(normal(t['cwd']))
            last,unread,rev=receipts.get(tid,(None,False,None))
            result.append({**self.describe(t),'projectId':project,'target':notice_target(tid),
              'pinned':tid in pinned_ids,
              'unread':bool(unread or (last and self.phone_unread.get(tid)==last)),
              'published':last,'readVersion':rev})
        return sorted(result,key=lambda x:-x['time'])
    async def snapshot(self,tid):
        if tid in self.fresh:
            return {**self.describe(self.known[tid]),'items':[],'state':'idle','approval':None,'notice':''}
        t=(await self.call('thread/read',{'threadId':tid,'includeTurns':True}))['thread']
        if t['id']!=tid:raise Friendly('对话编号不匹配，请返回列表重新选择。')
        self.known[tid]=t
        if t.get('forkedFromId'):self.parents[tid]=t['forkedFromId']
        state='running' if tid in self.active else await asyncio.to_thread(check_disk,t.get('path'))
        if tid not in self.active and (t.get('status') or {}).get('type')=='active':state='desktop'
        if t.get('canAcceptDirectInput') is False and state=='idle':state='unknown'
        if tid in self.owned and not t.get('turns') and state=='unknown':state='idle'
        if tid in self.owned and tid not in self.active and tid in self.stamps and state=='idle':
            try:
                if Path(t['path']).stat().st_size!=self.stamps[tid]:state='changed'
            except (OSError,TypeError):state='unknown'
        approval=next(iter(self.approvals_for_phone(tid,True)),None)
        items=messages(t)
        notice=self.notices.get(tid,'')
        # Keep submissions outside history until the original turn contains our clientId.
        working=state in ('desktop','running')
        preview=None
        if tid in self.queued:
            queued=await self.queue_status(tid,t)
            if queued:
                state='queued';notice=queued
                if tid in self.queued:preview=self.queued[tid][2]
        if tid in self.stream:
            delta=self.stream[tid][1]
            if items and items[-1]['role']=='bot' and delta.startswith(items[-1]['text']):items[-1]['text']=delta
            elif delta and (not items or not items[-1]['text'].endswith(delta)):items.append(dict(role='bot',text=delta))
        remote=next((turn.get('id') for turn in reversed(t.get('turns',[])) if turn.get('status')=='inProgress'),None)
        if self.shared and working and tid not in self.active and remote and (t.get('status') or {}).get('type')=='active' and self.describe(t)['kind']=='desktop' and tid not in self.shared_watch:
            # Subscribe only to a thread actually loaded on this server. A disk
            # snapshot can describe a turn running in a different process.
            try:
                loaded=(await self.call('thread/loaded/list',{'limit':200})).get('data',[])
                if tid not in loaded:raise Friendly('桌面任务由其他服务处理。')
                self.shared_watch[tid]=remote
                joined=(await self.call('thread/resume',{'threadId':tid,'excludeTurns':True}))['thread']
                if joined.get('id')==tid:
                    self.owned.add(tid)
                if joined.get('id')!=tid or (joined.get('status') or {}).get('type')!='active' or self.shared_watch.get(tid)!=remote:
                    self.shared_watch.pop(tid,None)
                    self.release_later(tid)
            except Friendly:
                self.shared_watch.pop(tid,None)
            if tid not in self.shared_watch:
                self.stream.pop(tid,None)
                self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
                approval=None
        if tid in self.shared_watch and (remote!=self.shared_watch[tid] or state!='desktop' and state!='queued'):
            self.shared_watch.pop(tid,None)
            self.stream.pop(tid,None)
            self.approvals={k:v for k,v in self.approvals.items() if v[0]!=tid}
            approval=None
            self.release_later(tid)
        shown=next((x.get('id') for x in reversed(t.get('turns',[])) if x.get('status')=='completed' and last_answer(x)),None)
        return {**self.describe(t),**task_clock(t,working,self.active.get(tid)),'items':items,'target':notice_target(tid),'shownTurn':shown,'queuePreview':preview,'working':working,'model':t.get('model'),'effort':t.get('reasoningEffort'),
                'sharedTurn':self.shared_watch.get(tid),'files':await asyncio.to_thread(self.files.outputs,tid,t,items),'state':state,'approval':approval,'notice':notice,'canQueue':state=='desktop' and self.describe(t)['kind']=='desktop' and t.get('canAcceptDirectInput') is not False}
    async def handle(self,d):
        try:return await self.dispatch(d)
        except TransferError as e:raise Friendly(str(e)) from None
        except OSError:raise Friendly('无法处理文件或连接，请检查电脑端。') from None

    async def dispatch(self,d):
        async with self.lock:
            if self.successor:
                return await self.successor.handle(d)
            op=d.get('op');tid=d.get('id')
            if op=='approvals':
                extra=self.notice_state(d) if getattr(self,'notice_state',None) and d.get('pushVersion')==51 else {}
                return {'pending':self.approvals_for_phone(),**extra}
            if op=='models':return {'models':await self.catalog()}
            if op=='list':
                threads=await self.listing()
                return {'threads':threads,**self.sidebar}
            if op=='new':
                if tid and tid not in self.known:raise Friendly('请先选择项目。')
                cwd=Path(self.known[tid]['cwd']) if tid else MOBILE
                if not tid:cwd.mkdir(exist_ok=True,parents=True)
                t=(await self.call('thread/start',{'cwd':str(cwd),'approvalPolicy':'on-request','sandbox':'workspace-write'}))['thread']
                tid=t['id']; self.known[tid]=t; self.owned.add(tid); self.fresh.add(tid)
                return {**self.describe(t),'items':[],'state':'idle','approval':None,'notice':''}
            if tid not in self.known:raise Friendly('请从最近对话中选择。')
            if op=='threadAction':
                action=d.get('action')
                if action not in ('archive','delete','pin','unpin','rename','moveProject','fork','markUnread'):
                    raise Friendly('不支持此对话操作。')
                if action=='delete':
                    if d.get('confirm') is not True:raise Friendly('删除对话需要再次确认。')
                    await self.call('thread/delete',{'threadId':tid})
                    self.known.pop(tid,None); self.visible.discard(tid); self.parents.pop(tid,None)
                    self.drafts.pop(tid,None); self.phone_unread.pop(tid,None)
                elif action=='archive':
                    await self.call('thread/archive',{'threadId':tid})
                elif action=='rename':
                    name=' '.join(str(d.get('name') or '').split())
                    if not name or len(name)>120:raise Friendly('请输入 1 到 120 个字符的对话名称。')
                    await self.call('thread/name/set',{'threadId':tid,'name':name})
                    self.known[tid]['name']=name
                elif action=='moveProject':
                    project=d.get('projectId')
                    if project is not None and not any(p['id']==project for p in self.sidebar.get('projects',[])):
                        raise Friendly('目标项目不存在，请刷新后重试。')
                    await self.call('thread/metadata/update',{'threadId':tid,'projectId':project or ''})
                elif action=='markUnread':
                    revision=str(d.get('readVersion') or '')
                    if not revision:raise Friendly('这条对话还没有可同步的阅读状态。')
                    await self.call('thread/readState/update',{'threadId':tid,'expectedRevision':revision,'operation':{'type':'unread'}})
                elif action in ('pin','unpin'):
                    pinned=next((s for s in self.sidebar.get('sections',[]) if s.get('pinned')),None)
                    if action=='pin' and not pinned:
                        created=await self.call('threadSection/create',{'name':'Pinned'})
                        pinned=created.get('section') or created
                    await self.call('thread/section/move',{'threadId':tid,'sectionId':pinned['id'] if action=='pin' and pinned else None})
                elif action=='fork':
                    forked=(await self.call('thread/fork',{'threadId':tid,'excludeTurns':True})).get('thread')
                    if not forked or not forked.get('id'):raise Friendly('分叉对话失败，请在电脑端重试。')
                    self.known[forked['id']]=forked
                threads=await self.listing()
                return {'ok':True,'action':action,'threadId':tid,'forkedId':forked.get('id') if action=='fork' and forked else None,
                        'threads':threads,**self.sidebar}
            if op=='read':return dict(await self.snapshot(tid),draft=self.draft(tid))
            if op=='draft':return self.draft(tid,d.get('text'),d.get('rev'))
            if op=='draftOff':
                if self.draft(tid)['rev']!=d.get('rev'):raise Friendly('电脑草稿已更新，请核对后再关闭。')
                self.drafts.pop(tid,None);return {'ok':True}
            if op in ('uploadStart','uploadChunk','uploadCancel'):return self.files.upload(tid,d)
            if op=='download':return await asyncio.to_thread(self.files.read,tid,d.get('key'),d.get('offset'))
            if op=='stopDesktop':
                turn=d.get('turn')
                if not self.shared or not turn or self.shared_watch.get(tid)!=turn or tid in self.active:raise Friendly('任务已变化，未停止。')
                await self.call('turn/interrupt',{'threadId':tid,'turnId':turn})
                return {'ok':True}
            if op=='send':
                text=d.get('text')
                keys=d.get('attachments',[])
                if not isinstance(text,str) or len(text)>12000 or (not text.strip() and not keys):raise Friendly('请输入消息或选择附件。')
                options={}
                if d.get('model'):
                    m=self.models.get(d['model'])
                    if not m:raise Friendly('请重新选择可用模型。')
                    options['model']=m.get('id',m.get('model'))
                    if d.get('effort'):
                        if d['effort'] not in m['efforts']:raise Friendly('此模型不支持所选推理强度。')
                        options['effort']=d['effort']
                elif d.get('effort'):raise Friendly('请先选择模型。')
                current=await self.snapshot(tid)
                if current['state']=='queued':raise Friendly('上条消息仍在排队，请勿重复提交。')
                paths=await asyncio.to_thread(self.files.prepare,tid,keys)
                images=[{'type':'localImage','path':str(p)} for p in paths if p.suffix.lower() in IMAGES]
                if images and options and not m['image']:raise Friendly('这个模型不支持图片输入。')
                preview='\n'.join(filter(None,[text.strip(),*(p.name for p in paths)]))
                body=text.strip() or '请查看所附文件。'
                if paths:body+='\n\n[手机附件，电脑本地路径]\n'+'\n'.join(str(p) for p in paths)
                inputs=[{'type':'text','text':body,'text_elements':[]},*images]
                def accepted(result):
                    self.files.consume(keys)
                    if d.get('draftRev') is not None:result['draft']=self.draft(tid,'',d['draftRev'])
                    return result
                if current['state']=='desktop' and current.get('canQueue') and d.get('queue') is True:
                    return accepted(await self.enqueue(tid,preview,inputs,options))
                if current['state'] in ('running','desktop'):raise Friendly('对话正在执行，刷新后可选择排队。')
                if tid not in self.owned:
                    params={'threadId':tid,'excludeTurns':True}
                    if not self.shared:params.update(cwd=self.known[tid]['cwd'],approvalPolicy='on-request',sandbox='workspace-write')
                    try:resumed=await self.call('thread/resume',params)
                    except WriterBusy:
                        if current.get('kind')!='desktop' or self.known[tid].get('canAcceptDirectInput') is False:raise
                        return accepted(await self.enqueue(tid,preview,inputs,options))
                    target=resumed.get('thread',{})
                    if target.get('id')!=tid:raise Friendly('未能恢复所选原会话，消息未发送。')
                    self.owned.add(tid)
                    if (target.get('status') or {}).get('type')=='active':
                        self.release_later(tid)
                        raise Friendly('电脑刚开始执行任务，请刷新后再发送。')
                self.notices.pop(tid,None)
                self.active[tid]='starting'
                try:
                    self.tracking[tid]=(None,time.monotonic())
                    r=await self.call('turn/start',{'threadId':tid,'input':inputs,**options})
                    self.fresh.discard(tid)
                    turn_id=r['turn']['id']
                    if (tid,turn_id) not in self.early_done:self.active[tid]=turn_id
                    self.early_done={pair for pair in self.early_done if pair[0]!=tid}
                    return accepted({'ok':True})
                except Exception:
                    if self.active.get(tid)=='starting':
                        self.tracking.pop(tid,None)
                        self.active.pop(tid,None)
                        self.release_later(tid)
                    raise
            elif op=='stop':
                if tid not in self.active:raise Friendly('这轮任务不在手机端运行。')
                await self.call('turn/interrupt',{'threadId':tid,'turnId':self.active[tid]})
            elif op=='decide':
                key=d.get('key'); a=self.approvals.get(key)
                if not a or a[0]!=tid or d.get('decision') not in ('accept','decline'):raise Friendly('此审批已失效。')
                if not self.valid_request(a):raise Friendly('审批对应的任务已结束。')
                accept=d['decision']=='accept'
                if not a[6 if accept else 7]:raise Friendly('此选项不可用，请在电脑端核对。')
                result={'decision':d['decision']}
                if a[3]=='item/permissions/requestApproval':
                    result={'permissions':a[5] if accept else {},'scope':'turn'}
                # Consume before yielding to another client, including on an uncertain write.
                self.approvals.pop(key,None)
                await self.write({'id':a[1],'result':result})
            else:raise Friendly('不支持此操作。')
            return {'ok':True}
