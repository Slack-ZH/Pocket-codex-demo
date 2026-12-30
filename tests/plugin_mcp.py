"""Offline desktop settings tests. No live project data, external services or actual approvals."""
from pathlib import Path
import asyncio,os,sys,subprocess,json,tempfile
from unittest.mock import Mock,AsyncMock
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
p=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else root/'dist/PocketCodex-0.5.8-Windows-x64/pocket-codex'
sys.path.insert(0,str(p))
import server
from relay import Events
from settings_controller import Controller,DesktopHost,Store,Friendly
from locator import Settings
from pairing import Pairing
import aiohttp
from aiohttp import web
class LocalHost(DesktopHost):
    async def run(self,keep_bridge=False):
        assert keep_bridge
        self.bridge=Mock(alive=True,shared=False,close=AsyncMock())
        self.bridge.handle=AsyncMock(return_value={'ok':True})
        self.url='https://fixture.trycloudflare.com'
        app=web.Application();app.router.add_get('/ws',self.socket)
        self.runner=web.AppRunner(app,shutdown_timeout=1)
        await self.runner.setup()
        site=web.TCPSite(self.runner,'127.0.0.1',0)
        await site.start()
        self.address='http://127.0.0.1:'+str(self.runner.addresses[0][1])+'/ws'
        self.published=self.key;self.ready=True
        while not self.stop.is_set():await asyncio.sleep(.01)
        await self.runner.cleanup()

async def check(tmp):
    store=Store(tmp)
    cfg=Settings('https://test.github.io/app/','1'*32,'ghp_'+'x'*32)
    store.save(cfg)
    device=Pairing(store.device);device.save(cfg.binding,os.urandom(32))
    saved=store.device.read_bytes()
    def fresh():return Controller(Events,server.call_host,store,LocalHost)
    c=fresh()
    async def action(a,**kw):
        return await c.handle('pocket_settings',dict(action=a,revision=c.revision,**kw))
    s=await c.handle('pocket_open',{})
    await asyncio.sleep(.09)
    assert c.state()['relay_ready']
    old=c.revision
    await action('notify_tasks',enabled=False)
    c.host.push.notify=Mock()
    c.host.notify('completed');c.host.push.notify.assert_not_called()
    c.host.notify('approval');c.host.push.notify.assert_called_once()
    try:await c.handle('pocket_settings',dict(action='disconnect',revision=old))
    except Friendly:pass
    else:raise AssertionError('stale revision accepted')
    from pocket import packet
    async with aiohttp.ClientSession() as session:
        host=c.host
        ws=await session.ws_connect(host.address,origin=cfg.origin)
        nonce=await ws.receive_str()
        await ws.send_bytes(packet(device.key,nonce,'in',0,{'op':'hello'}))
        await ws.receive_bytes()
        assert c.state()['surfaces']==['browser']
        async def client_closed():
            await ws.receive(timeout=4)
        _,s=await asyncio.gather(client_closed(),action('disconnect'))
        assert ws.closed and not s['enabled'] and not s['mobile_clients'] and not s['relay_ready']
        assert s['paired'] and store.device.read_bytes()==saved
        assert not host.bridge.close.called
        try:await session.ws_connect(host.address,origin=cfg.origin)
        except aiohttp.ClientError:pass
        else:raise AssertionError('WebSocket still accessible while disconnected')
    assert (await c.handle('pocket_status',{}))['phase']=='paused'
    await c.close()
    c=fresh()
    state=await c.handle('pocket_open',{})
    assert state['phase']=='paused' and not state['notify_tasks'] and not c.task
    await action('connect');await asyncio.sleep(.09)
    assert c.state()['relay_ready'] and store.device.read_bytes()==saved
    await action('restart');await asyncio.sleep(.09)
    assert c.state()['relay_ready'] and store.device.read_bytes()==saved
    try:await action('revoke')
    except Friendly:pass
    else:raise AssertionError('unconfirmed revoke')
    assert store.device.read_bytes()==saved
    s=await action('revoke',confirm='forget-pairing')
    assert not s['paired'] and not s['enabled'] and not store.device.exists()
    await action('connect');await asyncio.sleep(.09)
    out=server.mcp_result(await c.handle('pocket_pair_qr',{}))
    assert out['content']==[] and out['_meta']['matrix'] and cfg.gid not in json.dumps(out)
    await c.close()
    print('PASS local WS close, deny reconnect, persist pause, preserve pairing and bridge, restart, notifications, confirm revoke, private QR')

def check_package():
    env=dict(os.environ,PYTHONUTF8='1');env.pop('PYTHONPATH',None)
    cfg=json.loads((p/'mcp.json').read_text())['mcpServers']['pocket_codex']
    assert cfg==json.loads((p/'.mcp.json').read_text())['mcpServers']['pocket_codex']
    req=[('initialize',{}),('tools/list',{}),('resources/list',{}),('resources/read',{'uri':server.UI_URI}),('resources/read',{'uri':'ui://invalid'})]
    cached = [f'ui://pocket-codex/settings-v{v}.html' for v in (50,51,52,53,54)]
    req.extend(('resources/read', {'uri':u}) for u in cached + ['ui://pocket-codex/../server.py', 'ui://pocket-codex/settings-v99.html', None])
    raw=''.join(json.dumps(dict(jsonrpc='2.0',id=i,method=m,params=a))+'\n' for i,(m,a) in enumerate(req))
    r=[json.loads(line) for line in subprocess.check_output([cfg['command'],*cfg['args']],input=raw,cwd=p,text=True,encoding='utf8',env=env,timeout=15).splitlines()]
    assert r[0]['result']['serverInfo']['version']=='0.5.8'
    tools={t['name']:t for t in r[1]['result']['tools']}
    assert len(tools)==12 and tools['pocket_settings']['_meta']['ui']['visibility']==['app']
    assert tools['pocket_pair_qr']['_meta']['ui']['visibility']==['app']
    assert tools['pocket_open']['_meta']['ui']['resourceUri']==server.UI_URI
    assert r[2]['result']['resources'][0]['uri']==server.UI_URI and 'error' in r[4]
    assert server.UI_URI == 'ui://pocket-codex/settings.html'
    assert len(r) == len(req)
    for i, cached_uri in enumerate(cached, start=5):
        content = r[i]['result']['contents'][0]
        assert content['uri'] == cached_uri and content['text'] == r[3]['result']['contents'][0]['text']
    assert all('error' in item for item in r[5+len(cached):])
    print('PASS stable sidebar resource, cached v50-v54 entries and invalid URI rejection')
    print('PASS installed stdio, 12 tools, three app-only, settings resource')
    return r[3]['result']['contents'][0]['text']

fixture="""<style>body{margin:0}iframe{border:0;width:100%;height:100%}</style><iframe></iframe><script>
const events=[],frame=document.querySelector('iframe');
let s={phase:'ready',enabled:true,paired:true,revision:'1',relay_ready:true,expires_at:1800000000,mobile_clients:1,surfaces:['browser'],notify_tasks:true,notify_approvals:true,subscribed:true,mobile_url:'https://example.github.io/Pocket-codex/'};
onmessage=e=>{
const m=e.data;
const reply=result=>e.source.postMessage({jsonrpc:'2.0',id:m.id,result},'*');
if(m.method==='ui/initialize')return reply({hostContext:{theme:innerWidth>500?'dark':'light'}});
if(m.method!=='tools/call')return;
const {name,arguments:a}=m.params;events.push([name,a]);
if(name==='pocket_settings'){
 if(a.revision!==s.revision)throw Error('bad revision');
 s.revision=String(Number(s.revision)+1);
 if(a.action.startsWith('notify'))s[a.action]=a.enabled;
 else{s.enabled=['connect','restart'].includes(a.action);s.relay_ready=s.enabled;s.phase=s.enabled?'ready':'paused';s.surfaces=[];s.mobile_clients=0;if(a.action==='revoke'&&a.confirm==='forget-pairing')s.paired=false}
}
if(name==='pocket_pair_qr')return reply({_meta:{matrix:['10','01']}});
reply({structuredContent:s})
};
</script>"""
def test_ui(html,tmp):
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True)
        for width in (980,375):
            page=b.new_page(viewport={'width':width,'height':860})
            page.set_default_timeout(4500)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.set_content('<!doctype html><html style="height:100%"><body style="height:100%">'+fixture+'</body></html>')
            page.evaluate('h=>frame.srcdoc=h',html)
            frame=page.frame_locator('iframe')
            def node(s):return frame.locator(s)
            def click(s):node('#'+s).click()
            node('#access[aria-checked=true]').wait_for()
            assert not node('textarea').count() and not node('#threads').count()
            assert node('body').evaluate('b=>b.scrollWidth<=innerWidth')
            page.screenshot(path=str(tmp/('settings-'+str(width)+'.png')))
            click('access');node('#access[aria-checked=false]').wait_for()
            assert node('#relay').inner_text()=='已断开'
            click('refresh');click('access');click('retry')
            click('notify_tasks');click('notify_approvals')
            click('forget');click('cancel')
            assert not page.evaluate("events.some(e=>e[1].action==='revoke')")
            click('forget');click('confirm');click('access');click('show')
            node('#qrBox').wait_for();click('show')
            assert not node('#qrBox').is_visible()
            assert page.evaluate("events.every(e=>['pocket_settings','pocket_status','pocket_pair_qr'].includes(e[0]))") and not errors,errors
            print('PASS UI',width,'connection, notifications, cancel, revoke, QR, no chat calls')
            page.close()
        b.close()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:asyncio.run(check(Path(d)))
    test_ui(check_package(),Path(sys.argv[2]) if len(sys.argv)>2 else root.parent)

