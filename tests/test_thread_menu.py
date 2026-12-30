"""Touch regressions on synthetic threads only. No request leaves the browser."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parents[1]
WEB = Path(os.environ.get('POCKET_TEST_WEB', ROOT/'pages'))
FIXTURE = """
const sample={projects:[{id:'p0',name:'项目一'},{id:'p1',name:'项目二'}],
  threads:Array.from({length:18},(_,i)=>({id:'test'+i,title:'测试对话 '+i,kind:'desktop',pinned:i===0,projectId:'p0',time:1700000000+i,readVersion:'v1',target:String(i).padStart(32,'0'),published:'turn'+i})),
  sections:[{id:'pins',name:'置顶',pinned:true,ids:['test0']}]}
window.ops=[]
ask=async msg=>{
  if(msg.op==='list')return structuredClone(sample)
  if(msg.op==='read')return {...sample.threads.find(t=>t.id===msg.id),state:'idle',items:[{role:'bot',text:'回复'}],files:[],draft:{text:'',rev:0}}
  if(msg.op==='approvals')return {pending:[]}
  if(msg.op==='threadAction'){ops.push(msg);if(msg.action==='moveProject')sample.threads.find(t=>t.id===msg.id).projectId=msg.projectId;return structuredClone(sample)}
  return {}
}
paired=true;status('已连接',true);show('home');renderList(structuredClone(sample))
"""
def serve(route):
    name=Path(urlsplit(route.request.url).path).name or 'index.html'
    if name not in ['index.html','app.js','palette.js','style.css','manifest.webmanifest']:
        return route.abort()
    if name=='app.js':
        code=(WEB/name).read_text('utf8').rsplit('\nstartConnection()',1)[0]
        return route.fulfill(body=code+FIXTURE,content_type='application/javascript')
    route.fulfill(path=WEB/name)

def run(browser,w,h,style):
    ctx=browser.new_context(viewport=dict(width=w,height=h),has_touch=True,is_mobile=True,
        color_scheme='dark' if w==320 else 'light',service_workers='block')
    page=ctx.new_page()
    page.set_default_timeout(3000)
    page.add_init_script("localStorage.setItem('pocket-codex-appearance-v1','"+style+"')")
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('**/*',serve)
    page.goto('https://fixture.github.io/index.html' if w==390 else 'https://localhost/index.html')
    row=page.locator('[data-id="test0"] .threadName')
    row.wait_for()
    page.wait_for_timeout(290)
    cdp=ctx.new_cdp_session(page)
    def touch(kind,x=0,y=0):
        cdp.send('Input.dispatchTouchEvent',dict(type='touch'+kind,touchPoints=[] if kind in ('End','Cancel') else [dict(x=x,y=y,id=1)]))
    def start():
        b=row.bounding_box()
        x,y=int(b['x']+40),int(b['y']+b['height']/2)
        touch('Start',x,y)
        return x,y
    sheet=page.locator('#sheet')
    def hold(ms=620):
        x,y=start()
        page.wait_for_timeout(ms)
        assert sheet.is_visible(),('failed to open',w,errors)
        touch('End')
        page.wait_for_timeout(75)
        assert sheet.is_visible() and page.evaluate("activeView==='home'&&!ops.length"),('released menu',w,errors)
        # Some mobile browsers retarget a compatibility click to the newly opened dialog.
        page.evaluate("([x,y])=>document.querySelector('#sheet').dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,detail:1,clientX:x,clientY:y}))",[x,y])
        assert sheet.is_visible(),('backdrop closed on release',w)
        box=sheet.bounding_box()
        assert min(box['x'],box['y'])>=0 and box['x']+box['width']<=w and box['y']+box['height']<=h,(w,box)
    hold(1660 if w==390 else 670)
    assert page.locator('.threadAction:visible').count()==7
    assert page.locator('#dismiss').is_hidden()
    page.touchscreen.tap(w-5,8)
    assert not sheet.is_visible(),'intentional outside tap ignored'
    hold()
    page.locator('[data-action="moveProject"]').tap()
    page.locator('.threadProjectList button').last.tap()
    page.wait_for_timeout(80)
    assert page.evaluate("ops.length===1&&ops[0].id==='test0'&&ops[0].action==='moveProject'&&ops[0].projectId==='p1'"),'project not sent'
    assert not sheet.is_visible()
    page.evaluate('ops.length=0')
    hold()
    page.locator('[data-action="moveProject"]').tap()
    page.locator('.threadProjectList button').first.tap()
    assert page.evaluate("ops.length===1&&ops[0].projectId===null")
    page.evaluate('ops.length=0')
    hold()
    page.once('dialog',lambda d:d.dismiss())
    page.locator('[data-action="delete"]').tap()
    assert sheet.is_visible() and page.evaluate('ops.length===0')
    page.locator('[data-action="unpin"]').tap()
    assert page.evaluate("ops.length===1&&ops[0].action==='unpin'")
    assert not sheet.is_visible()
    page.evaluate("ops.length=0;seenReplies.set(sample.threads[0].target,{turn:'turn0'})")
    hold()
    page.locator('[data-action="markUnread"]').tap()
    page.wait_for_selector('[data-id="test0"].unread .replyDot')
    assert page.evaluate("ops.length===1&&ops[0].action==='markUnread'")
    x,y=start()
    touch('Cancel')
    page.wait_for_timeout(565)
    assert not sheet.is_visible()
    x,y=start()
    touch('Move',x+130,y)
    touch('End')
    page.wait_for_timeout(275)
    assert page.evaluate("drawerOpen&&activeView==='home'") and not sheet.is_visible()
    preview=page.locator('#drawerPreview')
    assert preview.is_hidden()
    if w==390:
        page.evaluate("""() => {
            pushAvailable=true; $('pushToggle').classList.add('on')
            latestWorker=async()=>({pushManager:{getSubscription:async()=>({toJSON:()=>({mock:true})})}})
            const original=ask; window.previewOps=[]
            ask=async m=>{if(m.op!=='pushPreview')return original(m)
                previewOps.push(m);return {preview:m.enabled}}
            syncDrawer()
        }""")
        assert preview.get_attribute('aria-pressed')=='false'
        page.once('dialog',lambda d:d.dismiss())
        preview.tap()
        assert page.evaluate('previewOps.length===0')
        page.once('dialog',lambda d:d.accept())
        preview.tap()
        page.wait_for_selector('#drawerPreview[aria-pressed="true"]')
        preview.tap()
        page.wait_for_selector('#drawerPreview[aria-pressed="false"]')
        assert page.evaluate('previewOps.length===2&&previewOps[0].enabled&&!previewOps[1].enabled&&previewOps.every(m=>m.subscription.mock)')
        page.evaluate("companion=true;syncDrawer()")
        assert preview.is_hidden()
        page.evaluate("companion=false;$('pushToggle').classList.remove('on');syncDrawer()")
    page.locator('#drawerAppearance').tap()
    assert sheet.is_visible()
    page.touchscreen.tap(w-3,5)
    assert not sheet.is_visible() and page.evaluate('drawerOpen')
    touch('Start',180,210)
    touch('Move',70,209)
    touch('End')
    page.wait_for_timeout(270)
    assert not page.evaluate('drawerOpen')
    assert not page.locator('#palette:visible,#pushToggle:visible,#pushCheck:visible').count()
    row.tap()
    page.wait_for_selector('#chat:not([hidden]) .msg.bot')
    assert page.evaluate("current==='test0'") and not errors,errors
    print('PASS',w,h,style,'hold/release, outside tap, project, cancel delete, unpin, drawer gestures, tap')
    ctx.close()

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    try:
        for w,h,style in [(390,844,'glass'),(320,650,'glass'),(820,1024,'classic')]:
            run(browser,w,h,style)
    finally:browser.close()
