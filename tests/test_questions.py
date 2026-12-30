"""Question transport and mobile rendering with synthetic data and a loopback relay."""
import asyncio, json, queue, secrets, sys, tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit
from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright
root=Path(__file__).resolve().parents[1]
runtime=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'plugin')/'runtime'
sys.path[:0]=[str(runtime),str(runtime/'vendor')]
from pocket import Host, b64
from bridge import Friendly, WriterBusy, reply_rows, pending_async, messages
from pairing import Pairing
from locator import Store, Settings, encrypted

async def reject(bridge,data):
    try:await bridge.handle(data)
    except Friendly:return
    raise AssertionError('unexpected answer accepted')

async def run(tmp):
    tid='11111111-1111-1111-1111-111111111111'
    tr=dict(id='T',status='inProgress',items=[dict(type='userMessage',content=[dict(type='text',text='帮我优化一下手机版。')]),
        dict(type='agentMessage',text='我先确认一下你最常遇到的问题，再按优先级调整。',phase='commentary')])
    record=dict(id=tid,cwd=str(tmp/'Pocket Codex'),name='手机端交互测试',source='vscode',turns=[tr],status={'type':'active'})
    def question(call):
        return dict(id=call,type='agentMessage',delivery='async',text='问题原文',questions=[
            dict(title='接下来先优化哪一项？',options=['手机端图片预览','对话同步与连接稳定性','消息通知']),
            dict(title='还有什么补充？',options=None)])
    tr['items'].append(question('call A'))
    calls=[];queue_items=[]
    async def rpc(method,params):
        assert params['threadId']==tid
        if method=='thread/read':return {'thread':record}
        if method=='thread/queue/list':return dict(data=queue_items)
        if method=='thread/queue/add':
            receipt=dict(params,id='queue-id');queue_items.append(receipt)
            return dict(queuedSubmission=receipt)
        assert method=='turn/steer' and params['expectedTurnId']==tr['id'],method
        calls.append(params)
        tr['items'].append(dict(type='userMessage',content=params['input']))
        return dict(turnId=tr['id'])
    cfg=Settings('https://test.github.io/pocket/','a'*32,'offline')
    store=Store(tmp)
    first=Pairing(store.device)
    first.save(cfg.binding,secrets.token_bytes(32))
    host=Host(queue.Queue(),cfg,store)
    host.ready=True
    host.url='https://synthetic.trycloudflare.com'
    host.bridge.known[tid]=record
    b=host.bridge;b.call=rpc;b.active[tid]="T"
    host.bridge.listing=AsyncMock(return_value=[dict(id=tid,title='Offline',kind='desktop')])
    app=web.Application()
    app.router.add_get('/ws',host.socket)
    async with TestServer(app) as server, async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        errors=[]
        async def serve(route):
            u=urlsplit(route.request.url)
            if u.hostname=='api.github.com':
                content=encrypted(cfg,first.key,host.url,first.until)
                return await route.fulfill(json={'id':cfg.gid,'public':False,'files':{'pocket-codex.json':{'content':content}}},
                                           headers={'Access-Control-Allow-Origin':cfg.origin})
            f=root/'pages'/(Path(u.path).name if not u.path.endswith('/') else 'index.html')
            if u.hostname!='test.github.io' or not f.is_file():return await route.abort()
            if f.name=='index.html':
                docstring=f.read_text(encoding='utf8').replace("connect-src 'self'",f"connect-src 'self' ws://127.0.0.1:{server.port}")
                return await route.fulfill(body=docstring,content_type='text/html')
            if f.name=='app.js':
                js=f.read_text(encoding='utf8').replace("'wss://'+new URL(target).host+'/ws'",repr(f'ws://127.0.0.1:{server.port}/ws'))
                return await route.fulfill(body=js,content_type='application/javascript')
            await route.fulfill(path=f)
        page=await browser.new_page(viewport={'width':390,'height':844},has_touch=True,is_mobile=True)
        await page.context.grant_permissions(['local-network-access'],origin=cfg.origin)
        page.set_default_timeout(10000)
        page.on('pageerror',lambda e: errors.append(str(e)))
        await page.route('**/*',serve)
        await page.goto(cfg.pages)
        await page.wait_for_selector('#joinHome')
        await page.evaluate("""async ([secret,gid,until])=>{
            gist=gid;await remember({issued:secret,until});userClosed=false;await connect()
        }""",[b64(first.key),cfg.gid,first.until])
        await page.wait_for_selector('.thread')
        await page.evaluate('id=>openChat(id)',tid)
        send=page.locator('.choiceSend')
        await send.wait_for()
        await page.evaluate("$('toast').hidden=true")
        assert await send.is_disabled() and not calls
        await page.locator('.choiceOption').nth(1).tap()
        await page.evaluate('refresh()')
        assert await page.locator('.choiceOption[aria-pressed=true]').inner_text()=='对话同步与连接稳定性'
        await page.locator('.choiceTop').tap()
        await page.locator('.choiceTop').tap()
        assert not await send.is_disabled()
        for width,height in [(320,568),(820,1024),(390,844)]:
            await page.set_viewport_size(dict(width=width,height=height))
            await page.wait_for_timeout(350)
            await page.screenshot(path=root/'dist'/f'choice-{width}.png')
            print(width,await page.evaluate("()=>{let c=$('choiceCard');return [c.scrollWidth,c.clientWidth,c.getBoundingClientRect().bottom,innerHeight]}"))
            assert await page.evaluate("()=>{let c=$('choiceCard');return c.scrollWidth<=c.clientWidth+1&&c.getBoundingClientRect().bottom<=innerHeight}")
        await page.screenshot(path=root/'dist'/'choice-preview.png')
        key=await page.evaluate('snapshot.choice.key')
        d=dict(op='answer',id=tid,key=key,mode='direct',answers=[{'index':1},{'text':'自定义回答'}])
        await reject(b,{**d,'id':'other'})
        await reject(b,{**d,'answers':[{'index':True},{'text':'bad'}]})
        await reject(b,{**d,'mode':'queue','queue':True})
        await send.tap()
        await page.locator('.choiceText').fill('自定义回答')
        await page.locator('.choicePrev').tap()
        assert await send.inner_text()=='下一题'
        await send.tap()
        assert await page.locator('.choiceText').input_value()=='自定义回答'
        await send.tap()
        await page.wait_for_selector('#choiceCard',state='hidden')
        await page.wait_for_function("document.querySelectorAll('.msg.me').length===2")
        assert len(calls)==1
        rows=reply_rows(calls[0]['input'][0]['text'])
        assert rows[0]['questionItemId']=='["request_user_input_async","call A",0]'
        assert [r['answer'] for r in rows]==['对话同步与连接稳定性','自定义回答']
        assert not pending_async(record) and 'questionItemId' not in messages(record)[-1]['text']
        await reject(b,d)
        print('PASS mobile card, preserved selection, custom answer, same turn, exact item ids, no replay')
        b.write=AsyncMock()
        event=dict(method='item/tool/requestUserInput',id=17,params=dict(threadId=tid,turnId='T',itemId='x',questions=[
            dict(id='item1',question='采用哪个版本？',options=[dict(label='甲',description='保留原版本'),dict(label='乙',description='更新版本')])]))
        await b.event(event)
        await page.evaluate('refresh()')
        await page.wait_for_selector('.choiceOption')
        assert not await page.locator('.choiceText').count()
        native=await page.evaluate('snapshot.choice.key')
        await reject(b,dict(op='decide',id=tid,key=native,decision='accept'))
        assert len((await b.handle({'op':'approvals'}))['questions'])==1
        await page.locator('.choiceOption').first.tap()
        await send.tap()
        await page.wait_for_selector('#choiceCard',state='hidden')
        b.write.assert_awaited_once_with({'id':17,'result':{'answers':{'item1':{'answers':['甲']}}}})
        await b.event({**event,'id':18})
        await b.event({'method':'serverRequest/resolved','params':{'requestId':18,'threadId':tid}})
        assert not b.inputs
        print('PASS native request, no approval crossover, resolved request cleanup')
        b.active.clear()
        tr['items'].append(question('call B'))
        tr['status']='interrupted'
        await page.evaluate('refresh()')
        await page.wait_for_selector('.choiceOption')
        assert await page.evaluate('snapshot.choice.mode')=='queue'
        queued={**d,'mode':'queue','key':await page.evaluate('snapshot.choice.key')}
        await reject(b,queued)
        assert not queue_items
        await page.locator('.choiceOption').first.tap()
        await send.tap()
        await page.locator('.choiceText').fill('保留')
        assert await send.inner_text()=='排队发送' and not queue_items
        await send.tap()
        await page.wait_for_selector('#pendingBar:not([hidden])')
        assert len(queue_items)==1 and len(calls)==1
        await reject(b,{**queued,'queue':True})
        assert len(queue_items)==1
        print('PASS explicit queue only, private desktop, one receipt, no duplicate')
        b.queued.clear();b.tracking.clear();queue_items.clear()
        tr['items'].append(question('test after final'))
        await page.evaluate('refresh()')
        await page.wait_for_selector('.choiceOption')
        await page.locator('.choiceOption').nth(1).tap()
        pending_key=await page.evaluate('snapshot.choice.key')
        tr['items'].append(dict(type='agentMessage',phase='final_answer',text='请在手机上选择。'))
        tr['status']='completed'
        tr['completedAt']=123456
        record['status']={'type':'idle'}
        with patch('bridge.check_disk',return_value='idle'):
            await page.evaluate('refresh()')
            await page.get_by_text('本轮已结束，回答将继续原对话',exact=True).wait_for()
            assert await page.evaluate('snapshot.choice.mode')=='followup'
            assert pending_key==await page.evaluate('snapshot.choice.key')
            assert await page.locator('.choiceOption[aria-pressed=true]').inner_text()=='对话同步与连接稳定性'
            await send.tap()
            await page.locator('.choiceText').fill('保留我的回答')
            await page.evaluate('refresh()')
            assert await send.inner_text()=='发送到原对话'
            assert await page.locator('.choiceText').input_value()=='保留我的回答'
            assert not queue_items and len(calls)==1
            b.owned.add(tid)
            start=AsyncMock(return_value={'turn':{'id':'followup'}})
            async def followup(method,params):
                if method=='turn/start':return await start(params)
                return await rpc(method,params)
            b.call=followup
            await send.tap()
            await page.wait_for_selector('#choiceCard',state='hidden')
            start.assert_awaited_once()
            params=start.await_args.args[0]
            assert params['threadId']==tid and [a['answer'] for a in reply_rows(params['input'][0]['text'])]==['对话同步与连接稳定性','保留我的回答']
            b.call=rpc;b.active.clear();b.owned.clear()
        assert not errors,errors
        print('PASS final answer preserves card, selected option, free text and same-thread followup')
        await page.evaluate('userClosed=true;ws.close()')
        await page.wait_for_function('ws===null')
        await browser.close()
        b.queued.clear();b.tracking.clear();queue_items.clear()
        tr['items'].append(question('call C'))
        stale=b.choice_for(record,True)
        tr['items'].append(dict(type='userMessage',content=[dict(type='text',text=calls[0]['input'][0]['text'].replace('call A','call C'))]))
        await reject(b,{**queued,'queue':True,'key':stale['key']})
        assert not queue_items
        tr['items'].append(question('call D'))
        tr['status']='completed'
        assert b.choice_for(record,False)['mode']=='followup'
        tr['items'].append(dict(type='agentMessage',phase='final_answer',text='已完成'))
        assert b.choice_for(record,False)['call']=='call D'
        async def desktop_busy(method,params):
            if method=='thread/resume':raise WriterBusy('Desktop owns this thread')
            return await rpc(method,params)
        b.call=desktop_busy
        with patch('bridge.check_disk',return_value='idle'):
            group=(await b.snapshot(tid))['choice']
            response={**d,'key':group['key'],'mode':'followup'}
            await reject(b,response)
            fallback=(await b.snapshot(tid))['choice']
            assert fallback['key']==group['key'] and fallback['mode']=='queue' and fallback['canQueue']
            await reject(b,{**response,'mode':'queue'})
            assert not queue_items
        print('PASS busy writer preserves question and requires a separate queue action')
        record['turns'].append(dict(id='next',status='inProgress',items=[]))
        assert not b.choice_for(record,True)
        record['turns'].pop()
        for terminal in ('failed','interrupted'):
            tr['status']=terminal
            assert not b.choice_for(record,False)
        tr['status']='completed'
        b.active[tid]='T'
        await b.event({**event,'id':20})
        await b.event({'method':'turn/completed','params':{'threadId':tid,'turn':tr}})
        assert not b.inputs
        print('PASS desktop answer wins, inactive questions and completed requests cleared')

with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(Path(tmp)))
