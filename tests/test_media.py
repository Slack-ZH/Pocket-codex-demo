"""Offline paired transfer test. Synthetic records and files only."""
import asyncio, queue, secrets, sys, tempfile, struct, zlib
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
from transfers import Files, TransferError
from bridge import messages

def png():
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    pixels=b''.join(b'\0'+secrets.token_bytes(3*1024) for _ in range(1024))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1024,1024,8,2,0,0,0))
            +chunk(b'IDAT',zlib.compress(pixels,1))+chunk(b'IEND',b''))

async def run(tmp):
    home=tmp/'workspace'
    home.mkdir()
    tid='12345678-1111-2222-3333-111111111111'
    image=home/'测试 图(1).png'
    image.write_bytes(png())
    doc=home/'实验报告.docx'
    doc.write_bytes(b'PK\x03\x04'+secrets.token_bytes(760023))
    other=home/'other'
    other.mkdir()
    (other/doc.name).write_bytes(b'other')
    (home/'secret.txt').write_text('no')
    (tmp/'outside.txt').write_text('no')
    generated=tmp/'generated_images'
    (generated/tid).mkdir(parents=True)
    saved=generated/tid/'result.png'
    saved.write_bytes(image.read_bytes())
    (generated/tid/'private.txt').write_text('no')
    record=dict(id=tid,cwd=str(home),source='vscode',name='测试')
    files=Files(tmp/'uploads')
    msg=messages(dict(turns=[dict(items=[dict(type='imageGeneration',savedPath=str(saved))])]))
    assert files.outputs(tid,record,msg,generated)[0]['name']==saved.name
    bad=[dict(role='me',text=f'[x]({doc})'),dict(role='bot',text=
        f'[x](../outside.txt) [s](secret.txt) [a]({saved.parent/"private.txt"}) [x](https://example.org/实验报告.docx)')]
    assert files.outputs(tid,record,bad,generated)==[]
    assert files.outputs('aaaaaaaa-1111-2222-3333-111111111111',record,msg,generated)==[]
    pair=[dict(role='bot',text=f'[one]({doc}) [two]({other/doc.name})')]
    rows=files.outputs(tid,record,pair,generated)
    assert len(rows)==2 and rows[0]['key']!=rows[1]['key']
    assert [r['key'] for r in rows]==[r['key'] for r in pair[0]['fileRefs']]
    (other/doc.name).write_bytes(b'changed file')
    for thread,key in [(tid,rows[1]['key']),('other',rows[0]['key'])]:
        try:files.read(thread,key,0)
        except TransferError:pass
        else:raise AssertionError('scope or freshness check failed')
    print('PASS generated image, duplicate names, stale files, thread and workspace boundaries')
    cfg=Settings('https://test.github.io/pocket/','a'*32,'offline')
    store=Store(tmp)
    first=Pairing(store.device)
    first.save(cfg.binding,secrets.token_bytes(32))
    host=Host(queue.Queue(),cfg,store)
    host.ready=True
    host.url='https://synthetic.trycloudflare.com'
    host.bridge.known[tid]=record
    host.bridge.files=files
    host.bridge.listing=AsyncMock(return_value=[dict(id=tid,title='Offline',kind='desktop')])
    async def snapshot(t):
        items=[dict(role='bot',text='图片和文档\n![]('+image.as_uri()+')\n[报告]('+doc.as_posix()+')')]
        return dict(id=t,title='测试',state='idle',items=items,files=files.outputs(t,record,items,generated))
    host.bridge.snapshot=snapshot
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
        await page.wait_for_selector('.replyFile img:not([hidden])')
        await page.locator('.replyFile img').evaluate('img=>img.decode()')
        assert await page.locator('.replyFile img').evaluate('img=>img.naturalWidth===1024')
        assert await page.locator('.replyFile').count()==2
        assert await page.evaluate("messages.scrollWidth<=messages.clientWidth+1")
        await page.evaluate("""()=>{
            Object.defineProperty(navigator,'canShare',{value:p=>p.files.length===1,configurable:true})
            Object.defineProperty(navigator,'share',{value:async p=>{
                const f=p.files[0];window.shared=[f.name,f.size,f.type,navigator.userActivation.isActive]
            },configurable:true})
        }""")
        for index,path in enumerate([image,doc]):
            await page.locator('.replyFile').nth(index).click()
            await page.wait_for_selector('.saveDirect')
            if index==0:assert await page.locator('.originalImage').is_visible()
            await page.locator('.saveActions button').click()
            meta=await page.evaluate('window.shared')
            assert meta[:2]==[path.name,path.stat().st_size] and meta[3],meta
            async with page.expect_download() as info:await page.locator('.saveDirect').click()
            result=await info.value
            assert result.suggested_filename==path.name and (await result.path()).read_bytes()==path.read_bytes()
            await page.locator('#dismiss').click()
        await page.evaluate('delete navigator.canShare; delete navigator.share')
        await page.locator('.replyFile').last.click()
        await page.wait_for_selector('.saveActions a.solid')
        await page.locator('#dismiss').click()
        print('PASS inline preview, activated share with original files, download bytes and fallback')
        await page.set_input_files('#picker',image)
        stats=await page.evaluate("""async()=>{
            const real=ask,keys=[]
            let active=0,peak=0,count=0
            ask=async m=>{
                if(m.op!=='uploadChunk')return real(m)
                count++;active++;peak=Math.max(peak,active)
                const [r]=await Promise.all([real(m),new Promise(ok=>setTimeout(ok,80))])
                active--;return r
            }
            const start=performance.now()
            try{await transfer(current,chosen(),keys)}finally{ask=real}
            return {peak,count,elapsed:Math.round(performance.now()-start),keys}
        }""")
        assert 1<stats['peak']<=10 and stats['count']>60
        assert files.prepare(tid,stats['keys'])[0].read_bytes()==image.read_bytes()
        print('PASS 3 MiB PNG byte-identical, simulated 80 ms ack delay, chunks',stats['count'],
              'peak in flight',stats['peak'],'elapsed ms',stats['elapsed'])
        await page.evaluate("goBack()")
        assert await page.evaluate('inlineImages.size===0')
        assert not errors,errors
        await page.evaluate("userClosed=true;ws.close()")
        await asyncio.sleep(.15)
        await browser.close()

with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(Path(tmp)))
