"""Pairing state for a single Windows user. Never store keys in the source or EXE."""
import os, json, ctypes, base64, time, secrets
from ctypes import wintypes as w
from pathlib import Path

LIFE=30*24*60*60

class Blob(ctypes.Structure):
    _fields_=[('size',w.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]

def protect(body,*,decrypt=False):
    src=ctypes.create_string_buffer(body)
    inp=Blob(len(body),ctypes.cast(src,ctypes.POINTER(ctypes.c_ubyte)))
    out=Blob()
    dll=ctypes.WinDLL('crypt32',use_last_error=True)
    op=dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    op.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,w.DWORD,ctypes.POINTER(Blob)]
    op.restype=w.BOOL
    if not op(ctypes.byref(inp),None,None,None,None,1,ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:return ctypes.string_at(out.data,out.size)
    finally:
        free=ctypes.WinDLL('kernel32').LocalFree
        free.argtypes=[ctypes.c_void_p];free.restype=ctypes.c_void_p
        free(out.data)

def encode(b):return base64.urlsafe_b64encode(b).decode().rstrip('=')
class Pairing:
    MAX_DEVICES=4
    def __init__(self,path=None):
        self.devices={}
        self.path=path or Path(os.environ['LOCALAPPDATA'])/'PocketCodex'/'pairing-v3.bin'
        self.key=secrets.token_bytes(32)
        self.origin='';self.until=0;self.created=0
        try:
            obj=json.loads(protect(self.path.read_bytes(),decrypt=True))
            key=base64.urlsafe_b64decode(obj['key']+'=')
            now=time.time();created=int(obj['created']);until=int(obj['until'])
            if len(key)==32 and created-120<=now<until and until-created==LIFE:
                self.key=key;self.origin=obj['origin'];self.until=until;self.created=created
                for device in obj.get('devices',[])[:self.MAX_DEVICES]:
                    secret=base64.urlsafe_b64decode(device['secret']+'=')
                    if len(secret)==32 and isinstance(device['id'],str):
                        self.devices[device['id']]=(secret,int(device['added']))
        except (OSError,ValueError,TypeError,KeyError):pass
    def save(self,origin,key):
        created=int(time.time());until=created+LIFE
        obj=dict(origin=origin,key=encode(key),created=created,until=until)
        self._write(obj)
        self.key=key;self.origin=origin;self.created=created;self.until=until
        self.devices={}
    def _write(self,obj):
        enc=protect(json.dumps(obj).encode())
        self.path.parent.mkdir(exist_ok=True,parents=True)
        tmp=self.path.with_suffix('.'+secrets.token_hex(6)+'.tmp')
        try:
            tmp.write_bytes(enc)
            os.replace(tmp,self.path)
        finally:tmp.unlink(missing_ok=True)
    def set_devices(self,devices):
        # Keep the original expiry and commit changes only after the atomic write succeeds.
        if not self.valid() or len(devices)>self.MAX_DEVICES:raise ValueError
        rows=[dict(id=did,secret=encode(key),added=added) for did,(key,added) in devices.items()]
        self._write(dict(origin=self.origin,key=encode(self.key),created=self.created,until=self.until,devices=rows))
        self.devices=devices
    def revoke(self):
        self.path.unlink(missing_ok=True)
        self.devices={}
        self.key=secrets.token_bytes(32);self.until=0;self.origin='';self.created=0
    def valid(self):
        return self.created-120<=time.time()<self.until

