"""Desktop settings. Only the owner of the per-user relay changes its state."""
import asyncio
import json
import hashlib
import os
import secrets
from pathlib import Path

import qrcode
import sys, startup, time
from bridge import Bridge
from locator import Store,settings
from pairing import protect
from pocket import Host, Friendly, b64
from pairing import Pairing
from push_alerts import Push

DEFAULTS = {"enabled": True, "notify_tasks": True, "notify_approvals": True}
RETRY_DELAYS = (5, 10, 30, 60)

class DesktopHost(Host):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.probe_lock=asyncio.Lock()
        self.last_check=None
        self.check_result='pending'
        self.desktop_loaded=False
        self.reply_jobs=set()
        self.monitor_tick=None
        self.client_report={}

    def notice_state(self,request):
        # Called only by the authenticated phone inbox. Never forward raw client data.
        if not self.cfg or not self.pair.valid() or self.pair.key!=self.key:return {}
        if request.get('pushVersion')==51 and request.get('surface')=='home':
            self.client_report={'version':51,'at':int(time.time()),
                'permission':request.get('permission') if request.get('permission') in ('granted','denied','default') else 'unknown',
                'registered':request.get('registered') is True,'worker':request.get('worker') is True}
        notice=self.push.last_notice
        if not self.options.get('notify_tasks') or not self.push.sub or not notice:return {}
        if request.get('shown')==notice['key'] and not notice.get('shown'):
            notice['shown']=True
            from relay import mark
            mark('push-shown')
        if time.time()-notice['at']>90:return {}
        return {'notice':notice}

    def enqueue_reply(self,tid,turn_id,status,turn):
        if not (self.cfg and self.options.get('notify_tasks') and self.push.sub
                and self.pair.valid() and self.pair.key==self.key and not self.stop.is_set()):return
        binding=self.push.sub
        async def publish():
            from relay import mark
            mark('push-seen')
            for pause in (0,1,3,6,12):
                if pause:await asyncio.sleep(pause)
                if self.stop.is_set() or binding is not self.push.sub:return
                try:detail=await self.bridge.reply_detail(tid,turn_id,turn)
                except Exception:continue
                if detail:
                    if detail['status']=='completed' and not detail.get('body') and pause<12:continue
                    if (not self.stop.is_set() and self.options.get('notify_tasks') and self.pair.valid()
                            and self.pair.key==self.key and binding is self.push.sub):
                        self.push.notify(detail['status'],self.cfg.pages,detail)
                    return
            mark('push-detail-missing')
        task=asyncio.create_task(publish())
        self.reply_jobs.add(task)
        task.add_done_callback(self.reply_jobs.discard)

    async def monitor(self):
        # Recheck even when "reconnect" reuses an existing private bridge.
        async def checks():
            while not self.stop.is_set():
                await self.probe_shared()
                await asyncio.sleep(30 if not self.bridge.shared else 60)
        async def publications():
            while not self.stop.is_set():
                self.bridge.on_reply=self.enqueue_reply
                self.bridge.notice_state=self.notice_state
                try:
                    if self.cfg and self.pair.valid():
                        await self.bridge.watch_replies()
                        self.monitor_tick=int(time.time())
                except Exception:
                    from relay import mark
                    mark('push-monitor-error')
                await asyncio.sleep(2)
        task=asyncio.create_task(checks())
        watcher=asyncio.create_task(publications())
        try:
            await super().monitor()
        finally:
            jobs=[task,watcher,*self.reply_jobs]
            for job in jobs:job.cancel()
            await asyncio.gather(*jobs,return_exceptions=True)

    async def probe_shared(self):
        if self.probe_lock.locked():return
        async with self.probe_lock:
            self.check_result='checking'
            try:
                self.check_result=await asyncio.wait_for(self._probe(),8)
            except asyncio.TimeoutError:
                self.check_result='timeout'
            except Exception:
                self.check_result='unavailable'
            finally:
                self.last_check=int(time.time())

    async def _probe(self):
        old=self.bridge
        if self.stop.is_set() or not old.alive:return 'offline'
        if old.shared:
            self.desktop_loaded=bool(await old.loaded_desktop())
            return 'loaded' if self.desktop_loaded else 'socket'
        address,mode=old.shared_address()
        if not address:return mode
        if old.lock.locked() or not old.can_handoff():return 'busy'
        candidate=Bridge()
        try:
            await candidate.open_shared(address)
            # Require a live desktop thread in both clients' current-account lists.
            # No resume, send, interrupt or approval happens during discovery.
            target=await candidate.loaded_desktop()
            if not target:return 'unverified'
            local=await old.call('thread/list',{'limit':100,'sourceKinds':['vscode'],
                'currentAccountOnly':True,'archived':False,'sortKey':'updated_at'})
            if not any(t.get('id') in target for t in local['data']):return 'unverified'
            async with old.lock:
                if (self.stop.is_set() or self.bridge is not old or not old.can_handoff()
                    or not candidate.alive):return 'busy'
                # No in-flight operations or writer leases at this point. Preserve
                # the live phone transport, drafts and attachment handles.
                for attr in ('known','visible','parents','files','drafts','notices','models',
                             'delivered','phone_unread','publications'):
                    setattr(candidate,attr,getattr(old,attr))
                candidate.on_finish=self.notify
                candidate.on_reply=self.enqueue_reply
                candidate.on_approval=lambda:self.notify('approval')
                old.successor=candidate
                self.bridge=candidate
                self.desktop_loaded=True
            await asyncio.shield(old.close())
            return 'loaded'
        finally:
            if self.bridge is not candidate:await candidate.close()

    def notify(self, status):
        setting = "notify_approvals" if status == "approval" else "notify_tasks"
        if not self.stop.is_set() and self.options[setting]:
            super().notify(status)

class Controller:
    def __init__(self, events, dispatch, store=None, factory=DesktopHost):
        self.store = store or Store()
        self.factory, self.events, self.dispatch = factory, events, dispatch
        self.path = self.store.folder / "desktop-settings.json"
        self.options = DEFAULTS.copy()
        self.problem = ""
        try:
            saved = json.loads(self.path.read_text(encoding="utf8"))
            if any(type(saved.get(k)) is not bool for k in DEFAULTS):
                raise ValueError()
            self.options.update({k:saved[k] for k in DEFAULTS})
        except FileNotFoundError:
            pass
        except (ValueError, OSError, AttributeError):
            self.options["enabled"] = False
            self.problem = "未能读取偏好设置，已暂停手机连接。"
        self.revision = secrets.token_hex(12)
        self.host = self.task = None
        self.temporary = False
        self.editor = self.edit_task = None
        self.editor_note = ""
        self.cfg = None
        self.lock = asyncio.Lock()
        self.retry_task = self.retry_at = None
        self.retry_count = 0
        self.closed = False

    def persist(self, **values):
        updated = {**self.options, **values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix("."+secrets.token_hex(6)+".tmp")
        try:
            tmp.write_text(json.dumps(updated), encoding="utf8")
            os.replace(tmp,self.path)
        except OSError:
            raise Friendly("无法保存设置，请检查本机文件权限。") from None
        finally:
            tmp.unlink(missing_ok=True)
        self.options.update(values)
        self.revision = secrets.token_hex(12)
        self.problem = ""

    def load_cfg(self):
        try:
            self.cfg = self.store.load()
        except (ValueError, KeyError, OSError, TypeError, AttributeError):
            self.cfg = None
            self.problem = "无法读取固定入口，请重新配置或清除本机配置。"
        if self.cfg and self.options["enabled"]:
            self.problem = ""
        elif not self.cfg and self.store.file.exists():
            self.problem = "无法读取固定入口，请重新配置或清除本机配置。"
        return self.cfg

    def cancel_retry(self):
        if self.retry_task:
            self.retry_task.cancel()
        self.retry_task = self.retry_at = None
        self.retry_count = 0

    def can_retry(self, host):
        return (not self.closed and self.options["enabled"] and not self.temporary
                and self.host is host and self.cfg is not None and not host.stop.is_set())

    async def retry_after(self, host, delay):
        await asyncio.sleep(delay)
        async with self.lock:
            if self.retry_task is not asyncio.current_task():
                return
            self.retry_task = self.retry_at = None
            if self.can_retry(host):
                self.start()
            else:
                self.retry_count = 0

    async def run_host(self, host):
        await host.run(keep_bridge=True)
        if not self.can_retry(host):
            return
        if not host.retryable or host.publish_blocked:
            self.retry_count = 0
            return
        delay = RETRY_DELAYS[min(self.retry_count, len(RETRY_DELAYS)-1)]
        self.retry_count += 1
        self.retry_at = time.time() + delay
        self.retry_task = asyncio.create_task(self.retry_after(host, delay))

    def restore_handoff(self,host):
        # During an in-place update the old relay can leave a one-use,
        # Windows-user protected snapshot. Never submit or remove a queued input.
        path=self.store.folder/'relay-handoff-v1.bin'
        if not path.is_file() or not host.pair.valid():return
        try:
            data=json.loads(protect(path.read_bytes(),decrypt=True))
            if not secrets.compare_digest(data['binding'],hashlib.sha256(host.pair.key).hexdigest()):return
            if not 0<=time.time()-data['created']<600:return
            for tid,item in data['drafts'].items():
                if isinstance(item.get('text'),str) and len(item['text'])<=12000:
                    host.bridge.drafts[tid]=dict(text=item['text'],rev=item['rev'])
            for tid,item in data['queued'].items():
                age=max(0,(time.time()-item['created']))
                host.bridge.queued[tid]=(item['id'],item['client'],item['preview'],time.monotonic()-age)
                host.bridge.tracking[tid]=(item['client'],time.monotonic()-age)
            path.unlink()
        except (OSError,TypeError,ValueError,KeyError,AttributeError):return

    def start(self):
        if self.closed or (not self.temporary and (not self.options["enabled"] or not self.load_cfg())):
            self.cancel_retry()
            return
        old = self.host
        host = self.factory(self.events(), None if self.temporary else self.cfg, self.store)
        host.options = self.options
        def published():
            if self.can_retry(host) and host.ready and host.published == host.key:
                self.cancel_retry()
        host.on_published = published
        if old and old.bridge.alive:
            host.bridge = old.bridge
            host.bridge.on_finish = host.notify
            host.bridge.on_approval = lambda: host.notify("approval")
        elif not self.temporary and isinstance(host,DesktopHost):
            self.restore_handoff(host)
        self.host = host
        self.task = asyncio.create_task(self.run_host(host))

    async def pause(self):
        self.cancel_retry()
        h = self.host
        if not h:
            return
        h.stop.set()
        h.ready = False
        h.handoff = h.published = None
        if h.clients:
            await asyncio.gather(*(ws.close(code=1001) for ws in list(h.clients)),return_exceptions=True)
        await asyncio.wait_for(asyncio.shield(self.task),25)
        h.ready = False
        h.published = None
        h.clients.clear()
        h.slots.clear()

    async def close(self):
        self.closed = True
        self.cancel_retry()
        if self.editor:
            if self.editor.returncode is None:
                try: self.editor.terminate()
                except ProcessLookupError: pass
            await self.edit_task
        async with self.lock:
            try:
                await self.pause()
            finally:
                if self.host:
                    await self.host.bridge.close()

    def state(self):
        h = self.host
        live = bool(h and not self.task.done() and not h.stop.is_set())
        pair = h.pair if h and h.cfg is not None else Pairing(self.store.device)
        paired = bool(self.cfg and pair.valid() and pair.origin == self.cfg.binding)
        enabled = self.temporary or self.options["enabled"]
        ready = bool(live and h.ready and getattr(h, 'healthy', True) and (self.temporary or h.published == h.key) and not h.ui.failure)
        retrying = self.retry_task is not None
        error = ("" if self.temporary else self.problem) or ((h.ui.error or h.ui.failure or "") if h and enabled else "")
        phase = ("unconfigured" if not self.cfg and not self.temporary else "paused" if not enabled else
                 "retrying" if retrying else "error" if error or not live else "ready" if ready else "starting")
        slots = [("tablet" if key.startswith("device:") else key) for key,ws in h.slots.items() if ws in h.clients and not ws.closed] if live else []
        active=bool(live and h.bridge.alive)
        watched=bool(active and h.bridge.shared and h.bridge.shared_watch)
        mode=('offline' if not active else 'watching' if watched else
              'shared' if h.bridge.shared else 'private')
        return dict(backend_mode=mode,shared_check=h.check_result if active else 'offline',
                    shared_checked_at=h.last_check if active else None,
                    **{**self.options,"enabled":enabled},temporary=self.temporary,
                    configured=bool(self.cfg),has_config=self.store.file.exists() or self.store.device.exists(),
                    startup=startup.status(),editing=bool(self.editor),editor_note=self.editor_note,
                    plugin_version="0.5.8",revision=self.revision,phase=phase,problem=error,
                    retrying=retrying,retry_count=self.retry_count,retry_at=self.retry_at,
                    connected=bool(h and h.bridge.alive),shared_app_server=bool(active and h.bridge.shared),
                    relay_ready=ready, mobile_clients=len(slots),surfaces=slots,multi_device=bool(live and h.cfg and hasattr(h,"manage_devices")),
                    paired=paired, expires_at=pair.until if paired else None,
                    push_error=bool(live and getattr(h.push,'last_error',False)),
                    notify_monitor=getattr(h,'monitor_tick',None) if live else None,
                    push_result=getattr(h.push,'last_result',{}) if live else {},
                    push_client=getattr(h,'client_report',{}) if live else {},
                    push_display_requested=bool(live and (getattr(h.push,'last_notice',None) or {}).get('shown')),
                    mobile_url=self.cfg.pages if self.cfg else None,
                    subscribed=bool(h.push.sub) if live and paired and not self.temporary else None)

    async def forget(self):
        if self.host:
            await self.host.revoke()
        Pairing(self.store.device).revoke()
        Push(self.store.device.with_name("notifications-v3.bin")).reset()

    async def apply_config(self, cfg):
        if cfg == self.cfg:
            self.editor_note = "配置没有变化。"
            return
        changed = not self.cfg or cfg.binding != self.cfg.binding
        resume = self.options["enabled"]
        if changed and self.store.device.exists() and not self.cfg:
            raise Friendly("旧配置不可读，请先清除旧配置再重新设置。")
        await self.pause()
        try:
            self.store.save(cfg)
        except OSError:
            if resume and self.cfg: self.start()
            raise Friendly("保存失败，旧配置已保留。") from None
        if changed:
            try:
                await self.forget()
            except OSError:
                self.persist(enabled=False)
                self.cfg = cfg
                raise Friendly("已暂停连接，请清除旧配对后再试。") from None
        self.cfg = cfg
        self.problem = ""
        self.revision = secrets.token_hex(12)
        if resume: self.start()
        self.editor_note = "已保存，正在连接。" if resume else "已保存。开启「允许手机连接」后生效。"

    async def edit(self, proc, revision):
        try:
            data,_ = await proc.communicate()
            async with self.lock:
                if proc.returncode: raise Friendly("未能打开本机设置窗口，请检查 Python 的 Tk 组件。")
                if not data:
                    self.editor_note = "已取消，配置未变。"
                    return
                if self.revision != revision:
                    raise Friendly("设置已经变化，本次未保存，请重新打开配置。")
                obj=json.loads(protect(data,decrypt=True))
                await self.apply_config(settings(obj["pages"],obj["gid"],obj["token"]))
        except Friendly as exc:
            self.editor_note = str(exc)
        except Exception:
            self.editor_note = "未能应用设置，请检查本机配置和连接状态。"
        finally:
            self.editor = None

    def drafts(self,args):
        if not self.host or not self.state()["relay_ready"]:
            raise Friendly("请先连接手机服务。")
        b = self.host.bridge
        rows = [{"id":k,"title":b.describe(b.known[k])["title"][:48]+" · "+k[-6:]}
                for k in reversed(b.drafts) if k in b.known]
        tid = args.get("thread_id")
        if not tid and rows and "text" not in args: tid = rows[0]["id"]
        data = {"rows":rows,"id":tid,"draft":None}
        if tid and tid in b.drafts and tid in b.known:
            data["draft"] = b.draft(tid,args.get("text"),args.get("revision"))
        elif "text" in args:
            raise Friendly("手机草稿已关闭，未覆盖任何内容。")
        return {"_drafts":data}

    async def change(self, args):
        if args.get("revision") != self.revision:
            raise Friendly("其他窗口已更改设置，请刷新后再操作。")
        action = args.get("action")
        if self.editor:
            raise Friendly("请先保存或取消本机配置窗口。")
        if action == "probe_shared":
            if not self.host or not self.state()["connected"] or self.host.stop.is_set():
                raise Friendly("请等待电脑连接就绪再检测。")
            await self.host.probe_shared()
        elif action == "startup":
            enabled = args.get("enabled")
            if type(enabled) is not bool or (enabled and args.get("confirm")!="enable-startup"):
                raise Friendly("请确认登录 Windows 后启动插件后台。")
            startup.change(enabled)
            self.revision = secrets.token_hex(12)
        elif action == "configure":
            if self.temporary:
                raise Friendly("请先关闭当前设置窗口或结束单次连接。")
            proc = await asyncio.create_subprocess_exec(str(Path(sys.executable).with_name("python.exe")),
                str(Path(__file__).with_name("connection_form.py")), stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,creationflags=0x08000000)
            self.editor_note = ""
            self.editor = proc
            self.edit_task = asyncio.create_task(self.edit(proc,self.revision))
        elif action == "clear_config":
            if args.get("confirm") != "clear-local-config" or self.temporary:
                raise Friendly("请确认清除本机配置和配对。")
            self.persist(enabled=False)
            await self.pause()
            await self.forget()
            self.store.save(None)
            self.cfg = None
            self.editor_note = "已清除本机固定入口和配对。"
        elif action == "temporary":
            if args.get("confirm")!="start-temporary" or self.temporary:
                raise Friendly("请确认使用单次扫码。")
            self.persist(enabled=False)
            await self.pause()
            self.temporary = True
            self.start()
        elif action in ("notify_tasks","notify_approvals"):
            if type(args.get("enabled")) is not bool:
                raise Friendly("请指定是否打开提醒。")
            self.persist(**{action:args["enabled"]})
        elif action == "disconnect":
            self.persist(enabled=False)
            await self.pause()
            self.temporary = False
        elif action == "restart" and self.temporary:
            await self.pause()
            self.revision = secrets.token_hex(12)
            self.start()
        elif action in ("connect","restart"):
            self.cancel_retry()
            if not self.load_cfg():
                raise Friendly(self.problem or "请先配置固定入口。")
            self.temporary = False
            await self.pause()
            self.persist(enabled=True)
            self.start()
        elif action == "revoke":
            if args.get("confirm") != "forget-pairing" or not self.state()["paired"]:
                raise Friendly("请确认解除当前配对。")
            self.persist(enabled=False)
            await self.pause()
            self.temporary = False
            await self.forget()
        else:
            raise Friendly("未知设置项。")
        return self.state()

    async def handle(self, name, args):
        async with self.lock:
            if not self.cfg and (not self.problem or not self.options["enabled"]):
                self.load_cfg()
            if name == "pocket_settings":
                return await self.change(args)
            if self.task is None and self.options["enabled"] and self.cfg:
                self.start()
            if name in ("pocket_open","pocket_status"):
                return self.state()
            if name == "pocket_desktop_drafts":
                return self.drafts(args)
            if name == "pocket_pair_qr":
                state = self.state()
                if not state["relay_ready"] or (state["paired"] and not self.temporary):
                    raise Friendly("请等待连接就绪，仅未配对时可显示二维码。")
                code = qrcode.QRCode(border=4)
                code.add_data((self.host.url+"/#" if self.temporary else self.cfg.pages+"#pc3="+self.cfg.gid+".")+b64(self.host.key))
                return {"_qr":["".join("1" if x else "0" for x in row) for row in code.get_matrix()]}
            if not self.options["enabled"] and not self.temporary:
                raise Friendly("手机连接已关闭，请在 Pocket Codex 设置中重新开启。")
            if not self.task:
                raise Friendly(self.problem or "连接尚未配置。")
            for _ in range(160):
                if self.task.done():
                    raise Friendly(self.host.ui.error or "连接已关闭，请在设置中重新连接。")
                if self.host.bridge.alive:
                    return await self.dispatch(self.host,name,args)
                await asyncio.sleep(.15)
            raise Friendly("连接电脑超时，请刷新。")

