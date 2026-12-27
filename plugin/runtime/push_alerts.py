"""Opt-in encrypted Web Push. Only the task title and final answer preview are shown."""
import asyncio,base64,json,os,re,time,unicodedata
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import webpush
import requests
from pairing import protect,encode
from locator import PAGE

def preview(text,limit):
    text=' '.join(str(text or '').split())
    text=re.sub(r'!?(?:\[([^\]]+)\])\([^)]+\)',r'\1',text)
    text=re.sub(r'(?i)(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{12,}|PC34\.[\w.-]+|\S*#pc3=\S+','[已隐藏]',text)
    text=text.replace('**','').replace('`','').strip('# ')
    # Keep each line short enough for a compact lock-screen banner. An
    # ideograph is roughly twice as wide as a typical Latin letter.
    width=0
    cut=0
    for i,ch in enumerate(text):
        if ch=='\u200d' or unicodedata.category(ch) in ('Mn','Me','Cf'):continue
        width+=2 if unicodedata.east_asian_width(ch) in ('F','W') else 1
        if width<=limit-2:cut=i+1
        if width>limit:return text[:cut].rstrip(' …\u200d')+'…'
    return text

def notification_payload(status,detail=None,site=None):
    payload={'status':status}
    if detail:
        # iOS provides the source line itself. Reserve title for the thread.
        name=preview(detail.get('title'),30) or '新对话'
        reply=preview(detail.get('body'),32) if status=='completed' else ''
        summary=reply or {'failed':'任务未完成，点此查看详情。','interrupted':'任务已停止。',
                          'approval':'有操作等待审批。'}.get(status,'任务已完成。')
        payload.update(title=name,body=summary,layout=3)
        if re.fullmatch(r'[a-f0-9]{24}',detail.get('receipt','')):payload['receipt']=detail['receipt']
        if re.fullmatch(r'[a-f0-9]{32}',detail.get('target','')):payload['target']=detail['target']
    if site is not None:
        if not isinstance(site,str) or not PAGE.fullmatch(site):raise ValueError('Invalid push site')
        # Apple Declarative Web Push. Keep the original top-level fields so
        # older engines can still render exactly the same content in notify.js.
        dest=site
        if 'target' in payload:dest+='#notice='+payload['target']
        fallback={'approval':'有操作等待审批，点此查看。','failed':'任务未完成，点此查看详情。',
                  'interrupted':'任务已停止。','completed':'任务已完成，点此查看回复。'}
        title=payload.get('title') or {'approval':'等待审批','failed':'任务未完成','interrupted':'任务已停止'}.get(status,'任务更新')
        notification={'title':title,'body':payload.get('body') or fallback.get(status,'任务状态已更新。'),
                      'navigate':dest,'lang':'zh-CN','silent':False}
        notification['data']={k:payload[k] for k in ('target','receipt') if k in payload}
        payload.update(web_push=8030,notification=notification,mutable=False)
    return json.dumps(payload,ensure_ascii=False,separators=(',',':'))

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
        self.last_result={};self.last_notice=None;self.preview=False
    def load(self,binding):
        if binding==self.binding:return
        self.key=None;self.sub=None;self.binding=binding;self.last_notice=None;self.last_result={};self.preview=False
        try:
            info=json.loads(protect(self.path.read_bytes(),decrypt=True))
            if info['binding']==binding:
                self.key=Vapid.from_pem(info['private'].encode())
                if info.get('sub'):self.sub=checked(info['sub'])
                self.preview=bool(self.sub and info.get('preview') is True)
        except Exception:self.key=None;self.sub=None
    def reset(self):
        self.key=self.sub=self.binding=None;self.preview=False
        self.last_notice=None;self.last_result={};self.last_error=False
        for task in list(self.tasks):task.cancel()
        self.path.unlink(missing_ok=True)
    def save(self):
        data=dict(binding=self.binding,private=self.key.private_pem().decode(),sub=self.sub,preview=self.preview)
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
        if op=='pushPreview':
            if not self.sub or checked(d['subscription'])!=self.sub or type(d.get('enabled')) is not bool:
                raise ValueError
            old=self.preview
            self.preview=d['enabled']
            try:self.save()
            except Exception:
                self.preview=old
                raise
            if not self.preview:self.last_notice=None
            return {'ok':True,'preview':self.preview}
        if op!='pushOn':raise ValueError
        current=checked(d['subscription'])
        if self.sub!=current:
            old,previous=self.sub,self.preview
            self.sub=current;self.preview=False
            try:self.save()
            except Exception:
                self.sub=old;self.preview=previous
                raise
            self.last_error=False;self.last_notice=None
        return {'ok':True,'preview':self.preview}
    def deliver(self,sub,key,status,site,detail=None):
        # This version of py-vapid only recognizes mailto by default. Accept
        # the same validated HTTPS Pages contact URI used by pairing.
        if not isinstance(site,str) or not PAGE.fullmatch(site):raise ValueError('Invalid push site')
        signer=Vapid(private_key=key.private_key,conf={'no-strict':True})
        with NoRedirect() as session:
            session.trust_env=False
            response=webpush(subscription_info=sub,data=notification_payload(status,detail,site),vapid_private_key=signer,
                vapid_claims={'sub':site},ttl=900,timeout=12,requests_session=session)
            if not 200<=response.status_code<300:raise ValueError
            return response.status_code
    def notify(self,status,site,detail=None):
        if not self.sub or not self.key or status not in ('completed','failed','interrupted','approval'):return
        sub,key=self.sub,self.key
        if not self.preview:detail=None
        started=int(time.time())
        receipt={'at':started,'stage':'sending','status':status}
        self.last_result=receipt
        if detail and status=='completed':
            detail={**detail,'receipt':os.urandom(12).hex()}
            payload=json.loads(notification_payload(status,detail))
            # In-app banners still read two lines from a single field.
            self.last_notice={'at':started,'target':payload.get('target'),'body':payload['title']+'\n'+payload['body'],
                              'key':detail['receipt']}
        async def send():
            try:
                if self.sub is not sub or self.key is not key:return
                code=await asyncio.to_thread(self.deliver,sub,key,status,site,detail if self.preview else None)
                receipt.update(stage='accepted',http=code)
            except Exception as error:
                code=getattr(getattr(error,'response',None),'status_code',None)
                receipt.update(stage='failed',http=code,error=type(error).__name__)
            if self.last_result is receipt:self.last_error=receipt['stage']=='failed'
            # Diagnostic event contains only a fixed label and an HTTP status.
            # No endpoints, identifiers, reply text, or keys are logged.
            try:
                from relay import mark
                mark('push-'+receipt['stage'],receipt.get('http'))
            except (ImportError,AttributeError):pass
        t=asyncio.create_task(send());self.tasks.add(t);t.add_done_callback(self.tasks.discard)

