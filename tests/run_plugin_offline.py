"""Run the three plugin regression suites with memory-only user data."""
import asyncio
from pathlib import Path
import os
import sys
from unittest.mock import patch

from plugin_sandbox import MemoryStore, sandbox

if __name__ == '__main__':
    # plugin_mcp accepts an optional plugin directory as argv[1].
    import plugin_mcp as mcp
    import plugin_complete as complete
    import plugin_shared_retry as shared
    from playwright.sync_api import expect

    with sandbox() as (tmp, pair):
        for module in (mcp, complete, shared):
            module.Store, module.Pairing = MemoryStore, pair
        complete.protect = lambda data: data
        for name, fn in [('mcp', mcp.check), ('complete', complete.verify), ('handoff', shared.handoff),
                         ('watch', shared.watch)]:
            folder = tmp / name
            folder.mkdir()
            asyncio.run(fn(folder))
        complete.isolation()
        with patch.dict(os.environ, {'PATH': str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH']}):
            html = mcp.check_package()
        mcp.test_ui(html, tmp)
        complete.ui()
        shared.sidebar()
        with mcp.sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            for width in (375, 980):
                page = browser.new_page(viewport={'width':width,'height':820})
                fixture = mcp.fixture.replace("phase:'ready'", "phase:'retrying',retrying:true,retry_at:Date.now()/1000+8").replace(
                    'relay_ready:true', 'relay_ready:false').replace("if(name==='pocket_settings'){",
                    "if(name==='pocket_settings'){s.retrying=false;")
                page.set_content('<!doctype html><html style="height:100%"><body style="height:100%">'+fixture+'</body></html>')
                page.evaluate('h=>frame.srcdoc=h',html)
                frame = page.frame_locator('iframe')
                hint = frame.locator('#hint')
                expect(frame.locator('#relay')).to_have_text('等待重试')
                first = hint.inner_text()
                assert '连接中断，将在' in first and '秒后自动重试' in first
                expect(hint).not_to_have_text(first,timeout=2500)
                expect(frame.locator('#retry')).to_be_enabled()
                frame.locator('#retry').click()
                expect(frame.locator('#relay')).to_have_text('已就绪')
                assert page.evaluate("events.filter(e=>e[1].action==='restart').length===1")
                assert frame.locator('body').evaluate('b=>b.scrollWidth<=innerWidth')
                page.close()
                print('PASS countdown, immediate retry and layout',width)
            page = browser.new_page()
            fixture = fixture.replace('Date.now()/1000+8', 'Date.now()/1000+0.5').replace(
                'events.push([name,a]);', """events.push([name,a]);
                if(events.length>1){s.retrying=false;s.relay_ready=true;s.phase='ready'}""")
            page.set_content(fixture)
            page.evaluate('h=>frame.srcdoc=h',html)
            frame = page.frame_locator('iframe')
            expect(frame.locator('#relay')).to_have_text('已就绪', timeout=3000)
            assert page.evaluate("events.length>=2 && events.every(e=>e[0]==='pocket_status')")
            print('PASS retry deadline polls status without a duplicate restart')
            browser.close()
