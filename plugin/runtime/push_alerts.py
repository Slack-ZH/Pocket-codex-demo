"""Opt-in Web Push. Never include thread IDs, filenames, messages or results."""
import asyncio,base64,json,os,re,time
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import webpush
import requests
from pairing import protect,encode

class NoRedirect(requests.Session):
    def post(self,url,**kwargs):
        kwargs['allow_redirects']=False
        return super().post(url,**kwargs)

def checked(sub):
    if not isinstance(sub,dict):raise ValueError
    endpoint=sub['endpoint']
    if not isinstance(endpoint,str) or len(endpoint)>4096 or re.search(r'[\s\\]',endpoint):raise ValueError
    u=urlsplit(endpoint)
    if u.scheme!='https' or not u.path.startswith('/') or u.fragment or u.query or u.netloc not in (
        'fcm.googleapis.com','updates.push.services.mozilla.com','web.push.apple.com','wns2-pn1p.notify.windows.com'
    ) and not re.fullmatch(r'[a-z0-9-]+\.notify\.windows\.com',u.netloc):raise ValueError
    keys={}
    for k,n in [('auth',16),('p256dh',65)]:
        val=sub['keys'][k]
        if not isinstance(val,str) or not re.fullmatch('[a-zA-Z0-9_-]{20,100}={0,2}',val) or len(base64.urlsafe_b64decode(val+'==='))!=n:raise ValueError
        keys[k]=val
    return dict(endpoint=endpoint,keys=keys)

class Push:
    def __init__(self,path):
        self.path=path;self.key=None;self.sub=None;self.binding=None;self.tasks=set();self.last_error=False
    def load(self,binding):
        if binding==self.binding:return
        self.key=None;self.sub=None;self.binding=binding
        try:
            info=json.loads(protect(self.path.read_bytes(),decrypt=True))
            if info['binding']==binding:
                self.key=Vapid.from_pem(info['private'].encode())
                if info.get('sub'):self.sub=checked(info['sub'])
        except Exception:self.key=None;self.sub=None
    def reset(self):
        self.key=self.sub=self.binding=None
        for task in list(self.tasks):task.cancel()
        self.path.unlink(missing_ok=True)
    def save(self):
        data=dict(binding=self.binding,private=self.key.private_pem().decode(),sub=self.sub)
        tmp=self.path.with_suffix('.tmp')
        tmp.write_bytes(protect(json.dumps(data).encode()))
        os.replace(tmp,self.path)
    def request(self,op,d):
        if op=='pushOff':
            self.reset();return {'ok':True}
        if not self.key:
            self.key=Vapid();self.key.generate_keys();self.save()
        if op=='pushKey':
            return {'key':encode(self.key.public_key.public_bytes(Encoding.X962,PublicFormat.UncompressedPoint))}
        if op!='pushOn':raise ValueError
        self.sub=checked(d['subscription']);self.save();self.last_error=False
        return {'ok':True}
    def deliver(self,sub,key,status,site):
        with NoRedirect() as session:
            session.trust_env=False
            response=webpush(subscription_info=sub,data=json.dumps({'status':status}),vapid_private_key=key,
                vapid_claims={'sub':'mailto:pocket-codex@localhost'},ttl=900,timeout=12,requests_session=session)
            if not 200<=response.status_code<300:raise ValueError
    def notify(self,status,site):
        if not self.sub or not self.key or status not in ('completed','failed','interrupted','approval'):return
        async def send():
            try:
                await asyncio.to_thread(self.deliver,self.sub,self.key,status,site)
                self.last_error=False
            except Exception:self.last_error=True
        t=asyncio.create_task(send());self.tasks.add(t);t.add_done_callback(self.tasks.discard)

