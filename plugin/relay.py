"""Share one phone relay between local Codex MCP sessions on Windows."""
import asyncio, ctypes, json, os, secrets, threading, time
from multiprocessing.connection import Listener, Client
from locator import Store
from pairing import protect
from pocket import Friendly
from settings_controller import Controller

FOLDER = Store().folder
ADDRESS = FOLDER / "plugin-pipe.bin"
EVENT_NAMES = frozenset({
    "stdio", "background", "tools/list", "resources/read", "request-error",
    "pocket_open", "pocket_settings", "pocket_list_threads", "pocket_read_thread",
    "error", "failed", "ended", "remembered", "connection",
    "push-seen", "push-detail-missing", "push-monitor-error", "push-shown",
    "tunnel-reason-network", "tunnel-reason-dns", "tunnel-reason-tls",
    "tunnel-reason-timeout", "tunnel-reason-unhealthy", "tunnel-reason-unknown",
})

def mark(event, code=None):
    # Fixed event names only. Never log arguments, URLs, drafts or pairing data.
    if event == "tunnel-exit" and type(code) is int and -(2**31) <= code < 2**32:
        event = f"tunnel-exit-{code}"
    elif event in ('push-accepted','push-failed'):
        if type(code) is int and 100<=code<=599:event=f'{event}-{code}'
    elif type(event) is not str or event not in EVENT_NAMES:
        return
    try:
        FOLDER.mkdir(exist_ok=True, parents=True)
        path = FOLDER / "plugin-events.log"
        if path.exists() and path.stat().st_size > 100000:
            path.replace(path.with_suffix(".old"))
        with path.open("a", encoding="utf8") as out:
            print(time.strftime("%H:%M:%S"), os.getpid(), event, file=out)
    except OSError:
        pass

class Events:
    error = failure = state = None
    def put(self, item):
        if item[0] == "state" and type(item[1]) is str:
            self.state = item[1]
        if item[0] == "tunnel-exit":
            mark("tunnel-exit", item[1])
        if item[0] == "tunnel-reason" and type(item[1]) is str:
            mark("tunnel-reason-" + item[1])
        if item[0] == "failed":
            self.failure = item[1]
        if item[0] in ("remembered","qr"):
            self.failure = None
        if item[0] == "error":
            self.error = item[1]
        if item[0] in ("error","failed","ended","remembered","connection"):
            mark(item[0])

def forward(name, args):
    try:
        info = json.loads(protect(ADDRESS.read_bytes(), decrypt=True))
        if not info["pipe"].startswith("\\\\.\\pipe\\pocket-codex-"):
            raise ValueError()
        with Client(info["pipe"], family="AF_PIPE", authkey=bytes.fromhex(info["key"])) as conn:
            conn.send_bytes(json.dumps([name,args]).encode())
            if not conn.poll(85):
                raise TimeoutError()
            result = json.loads(conn.recv_bytes(4*1024*1024))
    except Exception:
        raise Friendly("插件后台正在切换，请稍后刷新。") from None
    if "error" in result:
        raise Friendly(result["error"])
    return result["data"]

class Service:
    def __init__(self, dispatch):
        self.dispatch = dispatch
        self.guard = self.listener = None
        self.controller = Controller(Events, dispatch)
        self.kernel = ctypes.WinDLL("kernel32",use_last_error=True)
        self.kernel.CreateMutexW.restype = ctypes.c_void_p
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]

    def serve(self, listener, loop):
        while self.listener is listener:
            try:
                with listener.accept() as conn:
                    if not conn.poll(5):
                        continue
                    name,args=json.loads(conn.recv_bytes(256*1024))
                    try:
                        result=asyncio.run_coroutine_threadsafe(self.local(name,args),loop).result(80)
                        reply={"data":result}
                    except Friendly as exc:
                        reply={"error":str(exc)}
                    except Exception:
                        reply={"error":"未收到操作回执，请核对原对话。"}
                    conn.send_bytes(json.dumps(reply,ensure_ascii=False).encode())
            except Exception:
                if self.listener is listener:
                    time.sleep(.1)

    async def local(self, name, args):
        return await self.controller.handle(name,args)

    async def call(self,name,args):
        if name in {"pocket_open","pocket_settings","pocket_list_threads","pocket_read_thread"}:
            mark(name)
        if not self.guard:
            FOLDER.mkdir(exist_ok=True,parents=True)
            ctypes.set_last_error(0)
            handle=self.kernel.CreateMutexW(None,False,"Local\\PocketCodexSingleV2")
            if not handle:
                raise Friendly("无法检查桌面连接。")
            if ctypes.get_last_error()==183:
                self.kernel.CloseHandle(handle)
                return await asyncio.wait_for(asyncio.to_thread(forward,name,args),90)
            self.guard=handle
            key=secrets.token_bytes(32)
            pipe="\\\\.\\pipe\\pocket-codex-"+secrets.token_hex(16)
            self.listener=Listener(pipe,family="AF_PIPE",authkey=key)
            tmp=ADDRESS.with_suffix(".tmp")
            tmp.write_bytes(protect(json.dumps({"pipe":pipe,"key":key.hex()}).encode()))
            tmp.replace(ADDRESS)
            threading.Thread(target=self.serve,args=(self.listener,asyncio.get_running_loop()),daemon=True).start()
        return await self.local(name,args)

    async def close(self):
        if self.guard:
            listener,self.listener=self.listener,None
            await self.controller.close()
            ADDRESS.unlink(missing_ok=True)
            if listener:
                listener.close()
            self.kernel.CloseHandle(self.guard)
            self.guard=None
