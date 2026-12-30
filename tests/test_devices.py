"""Offline integration: two independent browser profiles, real relay protocol, synthetic thread."""
import asyncio, queue, secrets, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestServer
from playwright.async_api import async_playwright

root=Path(__file__).resolve().parents[1]
runtime=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'plugin')/'runtime'
sys.path[:0]=[str(runtime),str(runtime/'vendor')]
from pocket import Host, b64
from pairing import Pairing
from locator import Store, Settings, encrypted

async def until(page,expr):
    for _ in range(80):
        if await page.evaluate(expr):return
        await asyncio.sleep(.1)
    raise AssertionError((expr,await page.locator('#gate').inner_text()))

async def run(folder):
    cfg=Settings('https://test.github.io/pocket/','a'*32,'offline')
    store=Store(folder)
    first=Pairing(store.device)
    first.save(cfg.binding,secrets.token_bytes(32))
    host=Host(queue.Queue(),cfg,store)
    host.ready=True
    host.url='https://synthetic.trycloudflare.com'
    host.bridge.known['thread']={'id':'thread'}
    host.bridge.listing=AsyncMock(return_value=[dict(id='thread',title='Offline',kind='desktop')])
    app=web.Application()
    app.router.add_get('/ws',host.socket)
    async with TestServer(app) as server, async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        errors=[]
        lookups=[]
        failures=[]
        async def serve(route):
            u=urlsplit(route.request.url)
            if u.hostname=='api.github.com':
                lookups.append(1)
                if failures:
                    return await route.fulfill(status=failures.pop(),body='',
                        headers={'Access-Control-Allow-Origin':cfg.origin,'Retry-After':'90'})
                content=encrypted(cfg,first.key,host.url,first.until)
                return await route.fulfill(json={'id':cfg.gid,'public':False,'files':{'pocket-codex.json':{'content':content}}},
                                           headers={'Access-Control-Allow-Origin':cfg.origin})
            f=root/'pages'/(Path(u.path).name if not u.path.endswith('/') else 'index.html')
            if u.hostname!='test.github.io' or not f.is_file():return await route.abort()
            if f.name=='index.html':
                doc=f.read_text(encoding='utf8').replace("connect-src 'self'",f"connect-src 'self' ws://127.0.0.1:{server.port}")
                return await route.fulfill(body=doc,content_type='text/html')
            if f.name=='app.js':
                js=f.read_text(encoding='utf8').replace("'wss://'+new URL(target).host+'/ws'",
                    repr(f'ws://127.0.0.1:{server.port}')+"+(target.startsWith('https://old.')?'/gone':'/ws')")
                return await route.fulfill(body=js,content_type='application/javascript')
            await route.fulfill(path=f)
        async def profile(width):
            page=await browser.new_page(viewport={'width':width,'height':940},has_touch=True,is_mobile=True)
            await page.context.grant_permissions(['local-network-access'],origin=cfg.origin)
            page.set_default_timeout(6000)
            page.on('pageerror',lambda e: errors.append(str(e)))
            await page.route('**/*',serve)
            return page
        phone,tablet=await profile(390),await profile(820)
        await phone.add_init_script('Object.defineProperty(navigator,"standalone",{value:true})')
        await phone.goto(cfg.pages)
        await phone.wait_for_selector('#joinHome')
        await phone.evaluate("""async ([secret,gid,until])=>{
            gist=gid;await remember({issued:secret,until});userClosed=false;await connect()
        }""",[b64(first.key),cfg.gid,first.until])
        await until(phone,"paired")
        # Exercise an existing home-screen pairing when storage temporarily
        # fails, stays unavailable, or never fires an open callback.
        await phone.add_init_script("""{
          const open=indexedDB.open.bind(indexedDB)
          indexedDB.open=(...args)=>{
            if(!String(args[0]).startsWith('pocket-codex-v3:'))return open(...args)
            const mode=sessionStorage.getItem('storageFault')
            if(mode==='hang')return {}
            if(mode==='once')sessionStorage.removeItem('storageFault')
            if(mode)throw new DOMException('storage unavailable','UnknownError')
            return open(...args)
          }
        }""")
        for mode in ('once','repeat','hang'):
            await phone.evaluate("mode=>sessionStorage.setItem('storageFault',mode)",mode)
            await phone.evaluate("userClosed=true;ws.close()")
            await until(phone,"ws===null")
            await phone.reload()
            if mode!='once':
                await phone.wait_for_selector('#retry',timeout=11000)
                assert await phone.locator('#joinHome').is_hidden()
                assert await phone.locator('#retry').inner_text()=='重新读取配对'
                await phone.evaluate("sessionStorage.removeItem('storageFault')")
                await phone.locator('#retry').click()
            await until(phone,"paired && homeSlot && !companion")
            assert host.pair.key==first.key and len(host.clients)==1
        print('PASS transient, persistent and stalled pairing reads preserve the original device')
        # The relay restarted within the previous lookup's cooldown. The cached
        # endpoint is dead and the first request for the new address fails.
        before=len(lookups)
        failures.append(503)
        await phone.evaluate("""()=>{
            lastURL='https://old.trycloudflare.com'
            nextRead=Date.now()+70000
            fastRetry=true;ws.pcDisconnect()
        }""")
        await until(phone,"paired && lastURL==='https://synthetic.trycloudflare.com'")
        assert len(lookups)==before+2 and await phone.evaluate("record.homeSlot")
        # Explicit reconnect must never bypass a server-directed cooldown.
        failures.append(429)
        await phone.evaluate("""()=>{
            lastURL='https://old.trycloudflare.com'
            nextRead=0
            fastRetry=true;ws.pcDisconnect()
        }""")
        await until(phone,"blockedUntil>Date.now()")
        before=len(lookups)
        await phone.evaluate("document.getElementById('drawerReconnect').click()")
        await asyncio.sleep(.4)
        assert len(lookups)==before
        await phone.evaluate("blockedUntil=0;document.getElementById('drawerReconnect').click()")
        await until(phone,"paired && lastURL==='https://synthetic.trycloudflare.com'")
        print('PASS stale relay, transient discovery failure, rate limits and manual refresh')
        await phone.evaluate('openDrawer()')
        await phone.locator('#drawerDevices').click()
        await phone.locator('.devicePanel > .solid').click()
        await phone.wait_for_selector('.deviceQR')
        qr=await phone.locator('.deviceQR').evaluate("c=>[c.width,c.clientWidth,c.getContext('2d').getImageData(34,34,1,1).data[0]]")
        assert qr[0]>300 and qr[1]>150 and qr[2]==0 and host.invite
        link=cfg.pages+'?v=63#device=PC35.synthetic.'+b64(host.invite[0])
        await tablet.goto(link)
        assert '#' not in tablet.url and await tablet.locator('#homeCode').input_value()
        await tablet.locator('#joinNow').click()
        await until(tablet,"paired && companion")
        assert len(host.clients)==2 and 'home' in host.slots and not host.invite
        assert await tablet.evaluate("!pushAvailable&&!canShare&&record.deviceId.length===16")
        saved=Pairing(store.device)
        assert saved.key==first.key and saved.until==first.until and saved.devices==host.pair.devices
        assert next(iter(saved.devices.values()))[0]!=first.key
        await tablet.evaluate("ask({op:'draft',id:'thread',text:'tablet',rev:0})")
        result=await phone.evaluate("ask({op:'draft',id:'thread',text:'phone',rev:0})")
        assert result.get('conflict') and result['text']=='tablet'
        for op in ('deviceInvite','devices','deviceRemove','handoff','pushOff','pushOn','pushPreview'):
            assert await tablet.evaluate("op=>ask({op}).then(()=>false,()=>true)",op)
        await tablet.evaluate("async()=>{delete record.relay;await dbOp('set',record)}")
        await tablet.reload()
        await until(tablet,"paired && companion")
        assert await phone.evaluate("ask({op:'ping'}).then(r=>r.ok)")
        replay=await profile(820)
        await replay.goto(link)
        await replay.locator('#joinNow').click()
        await until(replay,"!ticket && !paired && !document.getElementById('joinHome').hidden")
        assert len(host.clients)==2
        await phone.wait_for_selector('.deviceRow')
        phone.once('dialog',lambda dialog:dialog.accept())
        await phone.locator('.deviceRow button').click()
        await until(tablet,"!paired && record===null")
        assert len(host.clients)==1 and not Pairing(store.device).devices
        assert await phone.evaluate("ask({op:'ping'}).then(r=>r.ok)")
        # The original Safari-to-home flow must still issue the owner binding.
        await phone.evaluate("userClosed=true;ws.close()")
        await until(phone,"ws===null")
        classic=await profile(390)
        handoff=host.issue_handoff()
        await classic.goto(cfg.pages)
        await classic.locator('#homeCode').fill(handoff['code'])
        await classic.locator('#joinNow').click()
        await until(classic,"paired && homeSlot && !companion && canShare")
        assert not host.handoff and host.pair.key==first.key
        await classic.evaluate("userClosed=true;ws.close()")
        await until(classic,"ws===null")
        assert not errors,errors
        print('PASS phone + tablet, one-use QR, independent keys, shared drafts, permissions, rediscovery, revocation')
        await browser.close()

with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(Path(tmp)))
