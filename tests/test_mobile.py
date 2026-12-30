"""Run against only synthetic data. No connection is made to a real relay."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
WEB=ROOT/'pages'
(ROOT/'dist').mkdir(exist_ok=True)
FIXTURE="""
const demoProjects=['课程设计','天气助手','实验记录','资料归档'].map((name,i)=>({id:'p'+i,name}))
const demoRows=['风机选型与工况分析','课程答辩材料','手机端布局优化','远程连接测试','机械原理复习','整理实验笔记','换热器计算',
  '传热学基础','设计报告第二版','整理第一章参考文献','运行天气数据示例','风洞实验与测量','测量记录','实验对比','第四轮测量','第五轮测量','周五补测','新的独立对话']
  .map((title,i)=>({id:'demo'+i,title,folder:'示例',kind:i===2?'fork':'desktop',time:1700000000+i,projectId:i<10?'p0':i===10?'p1':i<17?'p2':null}))
const sample={projects:demoProjects,threads:demoRows,sections:[{name:'Pinned',pinned:true,id:'pins',ids:[0,1,2,3,4,5,6,7].map(i=>'demo'+i)}]}
demoRows.forEach((t,i)=>Object.assign(t,{target:i.toString(16).padStart(32,'0'),published:'turn-'+i,readVersion:'r1',unread:[2,8,11].includes(i)}))
window.listCalls=0
ask=async msg=>{
  if(msg.op==='list'){listCalls++;return structuredClone(sample)}
  if(msg.op==='read'){const row=demoRows.find(t=>t.id===msg.id);return {...row,shownTurn:row.published,state:'idle',items:[{role:'me',text:'测试原对话'},{role:'bot',text:'内容已更新'}],files:[],draft:{text:'',rev:0}}}
  if(msg.op==='approvals')return {pending:[]}
  return {}
}
paired=true;status('已连接',true);show('home');refresh()
"""
def serve(route):
    f=WEB/(Path(urlsplit(route.request.url).path).name or 'index.html')
    if not f.is_file():return route.abort()
    if f.name=='app.js':
        code=f.read_text(encoding='utf8').rsplit('\nstartConnection()',1)[0]+FIXTURE
        return route.fulfill(body=code,content_type='application/javascript')
    route.fulfill(path=f)

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for w,h in [(390,844),(320,700),(820,1024)]:
        ctx=browser.new_context(viewport={'width':w,'height':h},has_touch=True,is_mobile=True,device_scale_factor=1)
        page=ctx.new_page()
        if w==320:
            # v53 only saved threads explicitly read. Missing entries are
            # historical, not evidence of a new reply.
            page.add_init_script("""localStorage.setItem('pc-seen-v1:'+location.pathname,
                JSON.stringify([['0'.repeat(32),{turn:'turn-0',version:'r1'}]]))""")
        if w==820:
            # The old first thread has a genuinely newer publication. The
            # third was read on this phone despite its desktop unread flag.
            page.add_init_script("""localStorage.setItem('pc-seen-v1:'+location.pathname,
                JSON.stringify([['0'.repeat(32),{turn:'older',version:null}],
                  ['2'.padStart(32,'0'),{turn:'turn-2',version:'r1'}]]))""")
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('**/*',serve)
        page.goto('https://localhost/index.html')
        page.set_default_timeout(4200)
        page.wait_for_selector('.projectRow')
        page.wait_for_timeout(350)
        assert page.locator('.groupTitle').all_text_contents()==['置顶','项目','聊天']
        assert page.locator('.projectRow').all_text_contents()==['课程设计','天气助手','实验记录','资料归档']
        assert page.locator('.thread').evaluate_all('xs=>xs.slice(0,8).map(x=>x.dataset.id)')==['demo'+str(i) for i in range(8)]
        assert page.locator('.projectEmpty').inner_text()=='暂无聊天'
        assert page.evaluate('home.scrollWidth<=home.clientWidth+1')
        count=page.locator('.thread.unread').count()
        assert count==3,(w,'expected 3 unread, got',count)
        if w==820:
            assert page.locator('[data-id="demo0"].unread').count()==1
            assert page.locator('[data-id="demo2"].unread').count()==0
        assert page.locator('.thread.unread .replyDot:visible').count()==3
        assert page.locator('.thread.unread .replyDot').first.evaluate("""x=>{
          const dot=x.getBoundingClientRect(),row=x.parentElement.getBoundingClientRect()
          return dot.width===9&&dot.height===9&&row.right-dot.right<13&&getComputedStyle(x).backgroundColor==='rgb(22, 132, 255)'
        }""")
        if w==390:page.screenshot(path=ROOT/'dist'/'preview-v54.png')
        page.locator('.projectRow').first.tap()
        assert not page.locator('[data-id="demo8"]').count()
        assert page.locator('.projectRow.unread').count()==1
        page.locator('.projectRow').first.tap()
        page.locator('.moreRows').first.tap()
        assert page.locator('[data-id="demo16"]').count()==1
        page.locator('#find').fill('周五')
        assert page.locator('.thread').count()==1
        page.locator('#clearFind').tap()
        page.locator('[data-id="demo2"]').tap()
        page.wait_for_selector('#chat:not([hidden]) .msg.bot')
        assert page.evaluate("current==='demo2'")
        page.locator('#back').tap()
        page.wait_for_selector('.thread[aria-current=true]')
        assert page.locator('[data-id="demo2"].unread').count()==0
        page.evaluate("demoRows[2].unread=false;demoRows[2].published='answer2';demoRows[2].readVersion='r2'")
        page.evaluate("sample.sections[0].ids.reverse();sample.threads[0].title='新的置顶标题'")
        page.locator('#refreshList').tap()
        page.wait_for_selector('#list > .groupTitle:first-child + [data-id="demo7"]')
        page.wait_for_selector('[data-id="demo2"].unread')
        page.evaluate("demoRows[2].readVersion='r3';renderList(structuredClone(sample))")
        assert page.locator('[data-id="demo2"] .replyDot').is_visible()
        page.evaluate("sample.threads.unshift({id:'new0',title:'新建对话',kind:'desktop',projectId:'p0',time:1900000000})")
        page.wait_for_selector('[data-id="new0"]',timeout=6000)
        assert page.locator('[data-id="demo2"]').count()==1
        page.evaluate("noticeId=demoRows.find(t=>t.id==='demo8').target;followNotice()")
        page.wait_for_selector('#chat:not([hidden]) .msg.bot')
        assert page.evaluate("current==='demo8'")
        assert page.locator('#back.hasReplies').is_visible()
        page.evaluate("""()=>{window.oldAsk=ask;ask=async msg=>{
          const x=await oldAsk(msg)
          if(msg.op==='read')Object.assign(x,{state:'desktop',working:true,startedAt:123,elapsedMs:73500})
          return x
        };return refresh()}""")
        page.wait_for_selector('#activity:not([hidden])')
        assert page.locator('#thinkingTime').inner_text().startswith('已思考 1 分 13 秒')
        if w==390:
            page.wait_for_timeout(1100)
            assert page.locator('#thinkingTime').inner_text().startswith('已思考 1 分 14 秒')
            page.screenshot(path=ROOT/'dist'/'preview-v50.png')
        assert page.evaluate("thinkingText(3665)==='已思考 1 小时 1 分 5 秒'")
        page.evaluate("()=>{ask=oldAsk;return refresh()}")
        page.wait_for_selector('#activity',state='hidden')
        assert page.evaluate("thinkingTimer===0&&!thinkingClock")
        page.evaluate("""()=>{
          $('pushToggle').classList.add('on')
          window.demoNotice={target:demoRows.find(t=>t.id==='demo2').target,key:'a'.repeat(24),body:'课程答辩材料\\n已经整理好，可以查看了。'}
          replyBanner(demoNotice)
        }""")
        page.wait_for_selector('#replyBanner:not([hidden])')
        assert page.locator('#replyBanner strong').inner_text()=='课程答辩材料'
        if w==390:page.screenshot(path=ROOT/'dist'/'preview-v51.png')
        page.locator('#replyBanner').tap()
        page.wait_for_timeout(200)
        assert page.evaluate("current==='demo2'")
        page.evaluate("replyBanner(demoNotice)")
        assert not page.locator('#replyBanner').is_visible()
        assert not errors, errors
        print('PASS mobile',w,'pins, empty projects, fold, search, original ID, refresh, new chat')
        ctx.close()
    browser.close()
