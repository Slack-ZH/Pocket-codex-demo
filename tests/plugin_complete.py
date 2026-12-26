"""Integration tests with isolated storage, a loopback relay and a simulated MPC Apps host."""
from plugin_mcp import *
from unittest.mock import patch
from pairing import protect
from bridge import Bridge
import startup,hashlib

async def verify(tmp):
    store=Store(tmp)
    c=Controller(Events,server.call_host,store,LocalHost)
    async def action(a,**kw):
        return await c.handle('pocket_settings',dict(action=a,revision=c.revision,**kw))
    async def denied(a,**kw):
        try: await action(a,**kw)
        except Friendly: return
        raise AssertionError(a)
    assert (await c.handle('pocket_open',{}))['phase']=='unconfigured'
    await denied('temporary')
    await action('temporary',confirm='start-temporary')
    await asyncio.sleep(.1)
    assert c.state()['relay_ready'] and c.host.cfg is None
    assert (await c.handle('pocket_pair_qr',{}))['_qr']
    await action('disconnect')
    assert not c.temporary and not c.state()['enabled']
    cfg=Settings('https://test.github.io/app/','1'*32,'ghp_'+'x'*32)
    proc=Mock(returncode=0,communicate=AsyncMock(return_value=(protect(json.dumps(vars(cfg)).encode()),None)))
    with patch('asyncio.create_subprocess_exec',AsyncMock(return_value=proc)):
        s=await action('configure')
        assert s['editing']
        await c.edit_task
    assert store.load()==cfg and c.state()['phase']=='paused'
    assert cfg.token not in json.dumps(c.state()) and cfg.gid not in json.dumps(c.state())
    device=Pairing(store.device);device.save(cfg.binding,os.urandom(32))
    original=store.device.read_bytes()
    await action('connect');await asyncio.sleep(.1)
    await c.apply_config(Settings(cfg.pages,cfg.gid,'ghp_'+'y'*32));await asyncio.sleep(.1)
    assert c.state()['paired'] and store.device.read_bytes()==original
    await action('temporary',confirm='start-temporary');await asyncio.sleep(.1)
    assert c.state()['paired'] and c.state()['temporary'] and c.state()['relay_ready']
    await action('disconnect');await action('connect');await asyncio.sleep(.1)
    assert c.state()['paired'] and store.device.read_bytes()==original
    b=Bridge();b.known={'t1':{'id':'t1','name':'test'}}
    b.draft('t1','draft',0)
    b0=c.host.bridge
    for attr in ('known','drafts','describe','draft'):setattr(b0,attr,getattr(b,attr))
    async def pad(**args):
        result=server.mcp_result(await c.handle('pocket_desktop_drafts',args))
        assert not result['content']
        return result['_meta']['drafts']['draft']
    r=await pad()
    assert r['text']=='draft'
    assert (await pad(thread_id='t1',text='changed',revision=r['rev']))['text']=='changed'
    assert (await pad(thread_id='t1',text='stale',revision=r['rev']))['conflict']
    await denied('startup',enabled=True)
    with patch.object(startup,'change') as change:
        await action('startup',enabled=True,confirm='enable-startup');change.assert_called_once_with(True)
        await action('startup',enabled=False);change.assert_called_with(False)
    await denied('clear_config')
    await action('clear_config',confirm='clear-local-config')
    assert not store.device.exists() and not store.file.exists() and not c.state()['enabled']
    await c.close()
    print('PASS temp QR, private config handoff, token rotation, pairing survives, draft conflicts, startup guards, clear')
def ui():
    html=server.UI_PATH.read_text(encoding='utf8')
    fake=fixture.replace("if(name==='pocket_settings'){", """
if(name==='pocket_desktop_drafts'){
 if(!window.d)window.d={rev:'1',text:'from phone'};
 if(a.text!=null&&a.revision===d.rev)d={rev:'2',text:a.text};
 return reply({_meta:{drafts:{id:'example',rows:[{id:'example',title:'test'}],draft:d}}});
}
if(name==='pocket_settings'){
 if(a.action==='startup')s.startup=a.enabled?'on':'off';
 if(a.action==='temporary'){s.temporary=true;s.enabled=true;return reply({structuredContent:s})}
""").replace("let s={","let s={startup:'off',has_config:true,configured:true,")
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True)
        for width in (1024,375):
            page=b.new_page(viewport={'width':width,'height':820})
            page.set_default_timeout(4000)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.set_content('<!doctype html><html style="height:100%"><body style="height:100%">'+fake+'</body></html>')
            page.evaluate('h=>frame.srcdoc=h',html)
            fr=page.frame_locator('iframe')
            def click(s):fr.locator('#'+s).click()
            fr.locator('#access[aria-checked=true]').wait_for()
            click('draft')
            field=fr.locator('textarea')
            from playwright.sync_api import expect
            expect(field).to_have_value('from phone')
            field.fill('from desktop')
            page.wait_for_function("window.d.text==='from desktop'")
            click('draft')
            click('clear_config');click('back')
            click('startup');click('skip')
            assert not page.evaluate("events.some(e=>e[1].action==='startup'||e[1].action==='clear_config')")
            click('temporary');click('proceed')
            fr.locator('#show').wait_for()
            assert fr.locator('body').evaluate('b=>b.scrollWidth<=innerWidth') and not errors,errors
            click('startup');click('allowStart')
            fr.locator('#startup[aria-checked=true]').wait_for()
            click('startup')
            fr.locator('#startup[aria-checked=false]').wait_for()
            print('PASS settings',width,'draft load/save, confirmation gates, temporary mode, startup on/off')
        b.close()
def isolation():
    assert Path(server.PROJECT).resolve()==p/'runtime'
    assert not (p/'PocketCodex.exe').exists()
    assert hashlib.sha256((p/'runtime/cloudflared.exe').read_bytes()).hexdigest()==__import__('pocket').HASH
    code="import server,connection_form,sys; from pathlib import Path; assert all(Path(sys.modules[m].__file__).resolve().is_relative_to(Path('runtime').resolve()) for m in ['bridge','locator','aiohttp','pywebpush','qrcode','cryptography'])"
    if sys.version_info[:2] != (3,14):
        # The published native backend targets CPython 3.14. Only preload the
        # matching ABI for this interpreter, keeping site-packages off sys.path.
        assert (p/'runtime/vendor/_cffi_backend.cp314-win_amd64.pyd').is_file()
        import _cffi_backend
        directory=str(Path(_cffi_backend.__file__).parent)
        code=f"import sys; sys.path.insert(0,{directory!r}); import _cffi_backend; sys.path.pop(0); "+code
        print('Using interpreter-compatible CFFI for the non-3.14 import check')
    subprocess.run([sys.executable,'-S','-c',code],cwd=p,check=True)
    print('PASS isolated imports, packaged tunnel hash, no old EXE')
if __name__=='__main__':
    isolation()
    with tempfile.TemporaryDirectory() as d:asyncio.run(verify(Path(d)))
    ui()
