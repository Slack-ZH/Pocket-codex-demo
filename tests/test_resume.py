"""Phone lifecycle regression. A synthetic WebSocket responds locally. No real relay."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

web=Path(__file__).resolve().parents[1]/'pages'
fixture=r"""
window.sockets=[];window.ops=[];window.serverDrafts={}
window.row={id:'t1',target:'e'.repeat(32),published:'first',unread:false,title:'测试会话',kind:'desktop'}
window.other={...row,id:'t2',target:'f'.repeat(32),title:'其他任务',published:sessionStorage.getItem('other')||'first'}
window.sleepApp=v=>{
  Object.defineProperty(document,'hidden',{configurable:true,value:v})
  document.dispatchEvent(new Event('visibilitychange'))
}
window.WebSocket=class {
  constructor(){
    sockets.push(this);this.readyState=1;this.queue=Promise.resolve()
    setTimeout(()=>this.onmessage({data:'challenge'}),5)
  }
  close(){this.readyState=2}
  send(bytes){
    if(this.dead)return
    this.queue=this.queue.then(async()=>{
      const n=this.seq||0;this.seq=n+1
      const alg=(dir,iv)=>({name:'AES-GCM',iv,additionalData:encoder.encode('challenge|'+dir+'|'+n)})
      const msg=JSON.parse(decoder.decode(await crypto.subtle.decrypt(alg('in',bytes.slice(0,12)),record.key,bytes.slice(12))))
      ops.push(msg.op)
      const t=msg.id===other.id?other:row
      if(msg.op==='draft'&&msg.text!==undefined)serverDrafts[msg.id]={text:msg.text,rev:'version-'+ops.length}
      const draft=serverDrafts[msg.id]||{rev:0,text:''}
      const result=msg.op==='draft'?draft:msg.op==='read'?{...t,shownTurn:t.published,state:'idle',items:[{role:'bot',text:'已回复'}],draft}:
        msg.op==='list'?{threads:[row,other]}:{ok:true,features:32}
      const iv=crypto.getRandomValues(new Uint8Array(12))
      const data=await crypto.subtle.encrypt(alg('out',iv),record.key,encoder.encode(JSON.stringify({seq:n,result})))
      const packet=new Uint8Array(12+data.byteLength);packet.set(iv);packet.set(new Uint8Array(data),12)
      this.onmessage({data:packet.buffer})
    })
  }
}
;(async()=>{
  record={until:Math.floor(Date.now()/1000)+2000,relay:{},key:await aes(crypto.getRandomValues(new Uint8Array(32)),['encrypt','decrypt'])}
  lastURL='https://example.trycloudflare.com'
  await connect()
})()
"""
def serve(route):
    name=urlsplit(route.request.url).path.split('/')[-1]
    path=web/(name or 'index.html')
    if path.name=='app.js':
        return route.fulfill(body=path.read_text(encoding='utf8').rsplit('\nstartConnection()',1)[0]+fixture,content_type='application/javascript')
    if path.is_file():return route.fulfill(path=path)
    route.abort()

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    page=browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    errors=[]
    page.on('pageerror',lambda e: (print(e),errors.append(str(e))))
    page.route('**/*',serve)
    page.goto('https://test.github.io/pocket/')
    page.set_default_timeout(6500)
    page.wait_for_selector('[data-id="t1"]')
    assert page.locator('.thread.unread').count()==0
    page.evaluate("sleepApp(true);other.published='next';sessionStorage.setItem('other','next');sleepApp(false)")
    page.wait_for_selector('[data-id="t2"].unread .replyDot')
    assert page.evaluate("sockets.length===1&&ops.includes('ping')")
    page.locator('[data-id="t1"]').tap()
    page.wait_for_selector('.msg.bot')
    page.locator('#input').fill('保留的草稿')
    page.wait_for_timeout(500)
    page.evaluate("sleepApp(true);ws.dead=true;sleepApp(false)")
    page.wait_for_function("()=>paired && sockets.length===2 && ops.filter(x=>x==='read').length>=2")
    assert page.evaluate("current==='t1'&&activeView==='chat'&&ops.filter(x=>x==='hello').length===2")
    assert page.locator('#input').input_value()=='保留的草稿'
    page.evaluate("sleepApp(true);ws.onclose({code:1006});sleepApp(false)")
    page.wait_for_function("()=>paired && sockets.length===3")
    page.evaluate("sockets[0].onclose({code:4002})")
    assert page.evaluate("paired&&ws===sockets[2]&&!userClosed&&activeView==='chat'&&!ops.includes('send')")
    page.evaluate("sleepApp(true);ws.onclose({code:4002})")
    assert page.evaluate("userClosed&&!paired&&sockets.length===3")
    page.evaluate("sleepApp(false)")
    page.wait_for_function("()=>paired && sockets.length===4 && current==='t1' && !userClosed")
    page.locator('#back').tap()
    page.wait_for_selector('[data-id="t2"].unread')
    page.reload()
    page.wait_for_selector('[data-id="t2"].unread')
    page.evaluate("sleepApp(true);ws.dead=true;sleepApp(false)")
    page.locator('[data-id="t1"]').tap()
    page.wait_for_selector('[data-id="t1"].waiting')
    page.locator('[data-id="t2"]').tap()
    assert page.locator('[data-id="t2"].waiting').count()==1
    assert page.locator('[data-id="t1"].waiting').count()==0
    page.wait_for_selector('.msg.bot')
    assert page.evaluate("current==='t2'&&sockets.length===2&&ops.filter(x=>x==='read').length===1&&!ops.includes('send')")
    page.locator('#back').tap()
    page.wait_for_selector('[data-id="t2"]:not(.unread)')
    assert not errors,errors
    print('PASS healthy resume, stale OPEN and closed recovery, no replay, draft, persistent unread and clear')
    browser.close()
