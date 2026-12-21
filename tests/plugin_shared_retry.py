"""Local-only tests for dynamic Codex server detection using a simulated shared server."""
from plugin_mcp import *
from bridge import Bridge, Friendly
from unittest.mock import patch
from playwright.sync_api import expect

class Private(Bridge):
    @property
    def alive(self): return not getattr(self,'closed',False)
    async def close(self):self.closed=True
    async def call(self,method,params):
        assert method=='thread/list' and params['currentAccountOnly']
        return {'data':[{'id':'desk','source':'vscode'}]}

async def handoff(folder):
    store=Store(folder)
    host=DesktopHost(Events(),None,store)
    old=host.bridge=Private()
    old.known['desk']={'id':'desk','source':'vscode','cwd':str(folder)}
    old.draft('desk','phone draft',0)
    old.files.pending['upload']={'at':0}
    history=[];loaded=[];wslist=[]
    async def endpoint(request):
        ws=web.WebSocketResponse()
        await ws.prepare(request);wslist.append(ws)
        async for frame in ws:
            msg=json.loads(frame.data);method=msg['method'];history.append(method)
            if method=='initialized':continue
            if method=='initialize':result={'codexHome':str(folder)}
            elif method=='thread/loaded/list':result={'data':loaded}
            elif method=='thread/list':
                assert msg['params']['currentAccountOnly']
                result={'data':[{'id':tid,'source':'vscode'} for tid in loaded]}
            else:raise AssertionError(method)
            await ws.send_json({'id':msg['id'],'result':result})
        return ws
    app=web.Application();app.router.add_get('/',endpoint)
    runner=web.AppRunner(app);await runner.setup()
    await web.TCPSite(runner,'127.0.0.1',0).start()
    try:
        with patch.dict(os.environ,{'CODEX_HOME':str(folder),'POCKET_CODEX_SHARED_ENDPOINT':'','POCKET_CODEX_DISABLE_SHARED':'0'}):
            await host.probe_shared()
            assert host.check_result=='missing' and host.bridge is old
            os.environ['POCKET_CODEX_SHARED_ENDPOINT']='ws://127.0.0.1:'+str(runner.addresses[0][1])
            await host.probe_shared()
            assert host.check_result=='unverified' and host.bridge is old and old.alive
            loaded.append('unrelated')
            await host.probe_shared()
            assert host.check_result=='unverified' and host.bridge is old
            loaded.append('desk')
            for k in ('active','approvals','queued','tracking','pending'):
                data=getattr(old,k);data['t']='test'
                await host.probe_shared()
                assert host.check_result=='busy' and old.alive
                data.clear()
            async with old.lock:
                await host.probe_shared()
                assert host.check_result=='busy'
            await host.probe_shared()
            new=host.bridge
            assert new.shared and new.alive and new is not old and not old.alive
            assert host.check_result=='loaded' and old.successor is new
            assert new.files.pending['upload'] and new.draft('desk')['text']=='phone draft'
            assert (await old.handle({'op':'draft','id':'desk'}))['text']=='phone draft'
            assert set(history)=={'initialize','initialized','thread/loaded/list','thread/list'}
            print('PASS late endpoint, wrong thread, busy guard, idle handoff, preserved draft + file, no thread writes')
    finally:
        await host.bridge.close()
        await runner.cleanup()

async def watch(tmp):
    b=Bridge();b.shared=True
    t={'source':'vscode','id':'desk','cwd':str(tmp),'turns':[{'id':'live','status':'inProgress','items':[]}],'status':{'type':'active'}}
    b.known['desk']=t
    loaded=[];methods=[]
    async def call(method,params):
        methods.append(method)
        if method=='thread/loaded/list':return {'data':loaded}
        if method in ('thread/read','thread/resume'):return {'thread':t}
        if method=='thread/unsubscribe':return {}
        raise AssertionError(method)
    b.call=call
    assert not (await b.snapshot('desk'))['sharedTurn'] and 'thread/resume' not in methods
    loaded.append('desk')
    assert (await b.snapshot('desk'))['sharedTurn']=='live'
    async def delta(turn,text):
        await b.event({'method':'item/agentMessage/delta','params':dict(threadId='desk',turnId=turn,itemId='m',delta=text)})
    await delta('wrong','wrong');await delta('live','one');await delta('live','two')
    assert (await b.snapshot('desk'))['items'][-1]['text']=='onetwo'
    await b.event({'method':'turn/completed','params':{'threadId':'desk','turn':{'id':'live','status':'completed'}}})
    assert not b.shared_watch and not b.stream
    await b.close()
    print('PASS loaded-thread check, live delta filtering, completion cleanup')

def sidebar():
    html=server.UI_PATH.read_text(encoding='utf8')
    mock=fixture.replace("let s={","let s={backend_mode:'private',connected:true,shared_check:'missing',").replace(
        "if(name==='pocket_settings'){","if(a.action==='probe_shared'){s.backend_mode='shared';s.shared_check='loaded';return reply({structuredContent:s})}if(name==='pocket_settings'){")
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True)
        for width in (375,980):
            page=b.new_page(viewport={'width':width,'height':820})
            page.set_content('<!doctype html><html style="height:100%"><body style="height:100%">'+mock+'</body></html>')
            page.evaluate('h=>frame.srcdoc=h',html)
            fr=page.frame_locator('iframe')
            expect(fr.locator('#backend')).to_have_text('独立连接')
            fr.locator('#probe').click()
            expect(fr.locator('#backend')).to_have_text('共享接口')
            assert page.evaluate("events.every(e=>!e[1].action||e[1].action==='probe_shared')")
            assert fr.locator('body').evaluate('b=>b.scrollWidth<=innerWidth')
        b.close()
    print('PASS desktop and narrow settings, mode label and manual retry without phone restart')
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(handoff(Path(d)));asyncio.run(watch(Path(d)))
    sidebar()
