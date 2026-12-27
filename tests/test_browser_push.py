"""Real Chromium Web Notification API, isolated local origin and synthetic push."""
import json,threading,tempfile
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

worker=(Path(__file__).resolve().parents[1]/'pages'/'notify.js').read_bytes()
app=(Path(__file__).resolve().parents[1]/'pages'/'app.js').read_text(encoding='utf8')
checks=app[app.index('const workerURL='):app.index("if(isPages&&'serviceWorker' in navigator){",app.index('const workerURL='))]
class Server(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        is_worker=self.path.startswith('/notify.js')
        self.send_response(200)
        self.send_header('Content-Type','application/javascript' if is_worker else 'text/html')
        self.end_headers()
        if self.path=='/notify.js':
            return self.wfile.write(b"self.addEventListener('push',e=>e.waitUntil(self.registration.showNotification('old')))")
        self.wfile.write(worker if is_worker else b'<!doctype html><title>Local offline notification check</title>')

with tempfile.TemporaryDirectory() as profile, ThreadingHTTPServer(('127.0.0.1',0),Server) as srv, sync_playwright() as driver:
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    ctx=driver.chromium.launch_persistent_context(profile,channel='msedge',headless=True,
        args=['--disable-background-networking','--disable-sync','--no-first-run','--disable-features=NativeNotifications'])
    origin='http://127.0.0.1:'+str(srv.server_port)
    ctx.grant_permissions(['notifications'],origin=origin)
    page=ctx.new_page()
    page.goto(origin)
    print('test page permission',page.evaluate('Notification.permission'))
    session=ctx.new_cdp_session(page)
    ids=[]
    session.on('ServiceWorker.workerRegistrationUpdated',lambda e:ids.extend(r['registrationId'] for r in e['registrations'] if r['scopeURL']==origin+'/'))
    session.send('ServiceWorker.enable')
    page.evaluate("""async()=>{
      window.received=[]
      navigator.serviceWorker.addEventListener('message',e=>received.push(e.data))
      await navigator.serviceWorker.register('/notify.js',{scope:'/'})
      await navigator.serviceWorker.ready
    }""")
    page.evaluate("const pageURL=location.origin+'/';\n"+checks)
    assert page.evaluate("""async()=>{
        const r=await latestWorker()
        await checkWorker(r)
        if((await r.getNotifications()).length)throw Error('unexpected silent check notification')
        await checkWorker(r,true)
        const notes=await r.getNotifications()
        notes.forEach(n=>n.close())
        return notes.map(n=>[n.title,n.body])
    }""")==[['通知检查 53','这是回复预览。']]
    print('PASS old worker upgraded, version handshake, explicit local preview')
    page.wait_for_timeout(300)
    assert ids
    sample={'title':'测试任务名称','body':'1','layout':3,'status':'completed','target':'b'*32,'receipt':'f'*24}
    session.send('ServiceWorker.deliverPushMessage',{'registrationId':ids[-1],'origin':origin,'data':json.dumps(sample,ensure_ascii=False)})
    for _ in range(12):
        page.wait_for_timeout(120)
        if page.evaluate('received.length'):break
    if not page.evaluate('received.length'):
        # CDP can have push delivery disabled in an unbranded headless build.
        # Dispatch to the actual worker global and wait for its lifetime promise.
        sw=next(w for w in ctx.service_workers if w.url.endswith('v=53'))
        print('Using local worker event dispatch',flush=True)
        print(sw.evaluate("""async payload=>{
          const jobs=[]
          const event=new Event('push')
          event.data={json:()=>payload}
          event.waitUntil=p=>jobs.push(p)
          self.dispatchEvent(event)
          try {await Promise.all(jobs);return {handled:jobs.length}}
          catch(e){return {error:e.name,message:e.message}}
        }""",sample))
        page.wait_for_timeout(500)
    result=page.evaluate("""async()=>{
      const r=await navigator.serviceWorker.ready
      const all=await r.getNotifications()
      const rows=all.map(n=>[n.title,n.body,n.data.receipt])
      all.forEach(n=>n.close())
      return {rows,received}
    }""")
    srv.shutdown()
    assert result['received']==[{'type':'pocket-notice-shown','receipt':sample['receipt']}],result
    assert result['rows']==[[sample['title'],sample['body'],sample['receipt']]],result
    print('PASS browser showNotification, getNotifications, title, separate lines, client receipt')
    ctx.close()
