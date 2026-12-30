"""Exercise the real controller, subprocess monitor and publisher offline."""
import asyncio
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from plugin_sandbox import MemoryStore, sandbox

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get('POCKET_TEST_PLUGIN', root/'dist/PocketCodex-0.5.8-Windows-x64/pocket-codex')).resolve()))
import server
import locator
REAL_PUBLISH = locator.publish
import pocket
import relay
import settings_controller as sc


class Process:
    def __init__(self, code=None, lines=b''):
        self.stderr = asyncio.StreamReader()
        self.stderr.feed_data(lines)
        self.returncode = code
        if code is not None:
            self.stderr.feed_eof()

    def terminate(self):
        self.returncode = 1
        self.stderr.feed_eof()

    async def wait(self):
        return self.returncode


class Host(sc.DesktopHost):
    async def public_route(self):
        return True

    def __init__(self, *args):
        super().__init__(*args)
        self.bridge = Mock(alive=True, shared=False, close=AsyncMock())

    async def monitor(self):
        await asyncio.Event().wait()


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder, _ = self.enterContext(sandbox())
        self.store = MemoryStore(self.folder)
        self.store.save(locator.Settings('https://fixture.invalid/', 'fixture', 'unused'))
        self.controller = sc.Controller(relay.Events, None, self.store, Host)
        self.addAsyncCleanup(self.controller.close)
        self.delays = asyncio.Queue()
        async def wait(delay):
            gate = asyncio.Event()
            self.delays.put_nowait((delay,gate))
            await gate.wait()
        clock = Mock(wraps=asyncio)
        clock.sleep = wait
        self.enterContext(patch.object(sc, 'asyncio', clock))
        self.launch = self.enterContext(patch.object(asyncio,'create_subprocess_exec',new_callable=AsyncMock))
        self.launch.side_effect = lambda *a,**kw: Process(1,b'network unreachable\n')
        self.publish = self.enterContext(patch.object(locator,'publish',new_callable=AsyncMock))
        self.encrypt = self.enterContext(patch.object(locator,'encrypted',return_value='offline'))
        # A short local fixture exercises the real SHA check without spawning an executable.
        self.binary = self.folder/'cloudflared.exe'
        self.binary.write_bytes(b'fixture')
        self.enterContext(patch.object(pocket,'ROOT',self.folder))
        self.enterContext(patch.object(pocket,'HASH',pocket.hashlib.sha256(b'fixture').hexdigest()))

    async def action(self, action, **kw):
        c = self.controller
        return await c.handle('pocket_settings',dict(revision=c.revision,action=action,**kw))

    async def waiting(self, delay=5):
        observed, gate = await asyncio.wait_for(self.delays.get(), 3)
        self.assertEqual(observed, delay)
        state = self.controller.state()
        self.assertTrue(state['retrying'])
        self.assertEqual(state['phase'],'retrying')
        self.assertAlmostEqual(state['retry_at']-time.time(),delay,delta=1)
        return gate

    async def until(self, condition):
        async with asyncio.timeout(3):
            while not condition():
                await asyncio.sleep(.01)

    async def test_background_backoff_republish_and_reset(self):
        c = self.controller
        service = Mock(guard=True, call=AsyncMock(side_effect=c.handle), close=AsyncMock())
        with patch.object(server,'Service',return_value=service):
            background = asyncio.create_task(server.background())
            try:
                for count, delay in enumerate((5,10,30,60,60),1):
                    gate = await self.waiting(delay)
                    self.assertEqual(c.state()['retry_count'],count)
                    self.assertEqual(self.launch.await_count,count)
                    if count < 5:
                        gate.set()
                process = Process(lines=b'https://fixture.trycloudflare.com\nRegistered tunnel connection\n')
                self.launch.side_effect = [process]
                publish_gate = asyncio.Event()
                async def delayed(*args):
                    await publish_gate.wait()
                self.publish.side_effect = delayed
                gate.set()
                await self.until(lambda:self.publish.await_count)
                self.assertTrue(c.host.ready)
                self.assertFalse(c.state()['relay_ready'])
                self.assertEqual(c.state()['retry_count'],5)
                publish_gate.set()
                await self.until(lambda:c.state()['relay_ready'])
                self.assertEqual(c.state()['retry_count'],0)
                self.assertIsNone(c.state()['retry_at'])
                self.assertEqual(self.encrypt.call_args.args[2],'https://fixture.trycloudflare.com')
                self.publish.assert_awaited_once_with(self.store.load(),'offline')
                process.terminate()
                await self.waiting(5)
                self.assertEqual(c.state()['retry_count'],1)
                service.call.assert_awaited_once_with('pocket_status',{})
                self.assertFalse(background.done())
            finally:
                background.cancel()
                await asyncio.gather(background,return_exceptions=True)
                service.close.assert_awaited_once()

    async def test_disconnect_cancels_even_if_timer_wakes(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        async with c.lock:
            gate.set()
            await asyncio.sleep(0)
            await c.change(dict(action='disconnect',revision=c.revision))
        await asyncio.sleep(0)
        self.assertEqual(c.state()['phase'],'paused')
        self.assertFalse(c.state()['retrying'])
        self.assertEqual(self.launch.await_count,1)
        await c.handle('pocket_status',{})
        self.assertEqual(self.launch.await_count,1)

    async def test_temporary_never_retries(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        await self.action('temporary',confirm='start-temporary')
        gate.set()
        await c.task
        self.assertTrue(c.temporary)
        self.assertEqual(self.launch.await_count,2)
        self.assertIsNone(c.retry_task)
        self.assertEqual(c.retry_count,0)

    async def test_disabled_at_login_never_starts(self):
        self.controller.persist(enabled=False)
        fresh = sc.Controller(relay.Events, None, self.store, Host)
        self.addAsyncCleanup(fresh.close)
        state = await fresh.handle('pocket_status',{})
        self.assertEqual(state['phase'],'paused')
        self.assertFalse(state['retrying'])
        self.launch.assert_not_called()

    async def test_abnormal_exit_joins_pending_stderr_reader(self):
        stopped = asyncio.Event()
        async def stalled_reader(host):
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        with patch.object(Host,'read_tunnel',stalled_reader):
            self.controller.start()
            await self.waiting()
        self.assertTrue(stopped.is_set())

    async def test_manual_restart_interrupts_timer(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        old = c.retry_task
        await self.action('restart')
        gate.set()
        await self.waiting()
        self.assertTrue(old.cancelled())
        self.assertEqual(self.launch.await_count,2)
        self.assertEqual(c.retry_count,1)

    async def test_configuration_change_restarts_immediately(self):
        c = self.controller
        c.start()
        await self.waiting()
        old = c.retry_task
        cfg = locator.Settings(c.cfg.pages,c.cfg.gid,'changed-fixture')
        async with c.lock:
            await c.apply_config(cfg)
        await self.waiting()
        self.assertTrue(old.cancelled())
        self.assertEqual(c.host.cfg,cfg)
        self.assertEqual(self.launch.await_count,2)

    async def test_close_cancels_timer(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        await c.close()
        gate.set()
        await asyncio.sleep(0)
        self.assertIsNone(c.retry_task)
        self.assertEqual(self.launch.await_count,1)

    async def test_invalid_hash_and_missing_binary_are_terminal(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        self.binary.write_bytes(b'bad')
        gate.set()
        await c.retry_task
        await c.task
        self.assertEqual(c.state()['phase'],'error')
        self.assertIsNone(c.retry_task)
        self.assertEqual(c.retry_count,0)
        self.binary.unlink()
        await self.action('restart')
        await c.task
        self.assertIsNone(c.retry_task)
        self.assertEqual(self.launch.await_count,1)

    async def test_unreadable_configuration_stops_retry(self):
        c = self.controller
        c.start()
        gate = await self.waiting()
        self.store.load = Mock(side_effect=OSError())
        gate.set()
        await c.retry_task
        self.assertFalse(c.state()['retrying'])
        self.assertFalse(c.state()['configured'])
        self.assertTrue(c.state()['problem'])
        self.assertEqual(self.launch.await_count,1)

    async def test_launch_timeout_retries_but_permission_error_stops(self):
        c = self.controller
        self.launch.side_effect = [TimeoutError(), PermissionError()]
        c.start()
        gate = await self.waiting()
        gate.set()
        await c.retry_task
        await c.task
        self.assertIsNone(c.retry_task)
        self.assertEqual(self.launch.await_count,2)

    async def test_stalled_first_registration_times_out(self):
        process = Process()
        self.launch.side_effect = [process]
        with patch.object(pocket,'time',Mock(monotonic=Mock(side_effect=[0,61]))):
            self.controller.start()
            await self.waiting()
        self.assertIsNotNone(process.returncode)
        self.assertIn('tunnel-reason-timeout',(self.folder/'plugin-events.log').read_text())

    async def test_invalid_publication_is_terminal(self):
        process = Process(lines=b'https://fixture.trycloudflare.com\nRegistered tunnel connection\n')
        self.launch.side_effect = [process]
        self.publish.side_effect = locator.PublishError('invalid fixture')
        c = self.controller
        c.start()
        await self.until(lambda:c.host.publish_blocked)
        process.terminate()
        await c.task
        self.assertIsNone(c.retry_task)
        self.publish.assert_awaited_once()

    async def test_only_allowlisted_diagnostics_reach_disk(self):
        noise = 'https://private.invalid/?token=FAKE_SECRET GIST_FIXTURE 123456'
        self.launch.side_effect = [Process(17,('lookup example: no such host '+noise+'\n').encode())]
        c = self.controller
        c.start()
        await self.waiting()
        for event in ('tunnel-exit','tunnel-reason','error','failed','qr','remembered'):
            c.host.ui.put((event,noise))
        relay.mark(noise)
        relay.mark('tunnel-exit-123456')
        relay.mark('tunnel-reason-network\n'+noise)
        log = (self.folder/'plugin-events.log').read_text()
        events = [line.split(' ',2)[2] for line in log.splitlines()]
        self.assertIn('tunnel-exit-17',events)
        self.assertIn('tunnel-reason-dns',events)
        self.assertTrue(set(events) <= relay.EVENT_NAMES | {'tunnel-exit-17'})
        for marker in ('https','token','FAKE_SECRET','GIST_FIXTURE','123456','lookup','example'):
            self.assertNotIn(marker,log)

    def test_reason_categories(self):
        for text, expected in [(b'lookup server','dns'),(b'x509 certificate','tls'),
                               (b'i/o timeout','timeout'),(b'connection refused','network'),
                               (b'other','unknown')]:
            self.assertEqual(pocket.tunnel_reason(text),expected)

    async def test_zombie_tunnel_rebuilds_and_republishes(self):
        p1 = Process(lines=b'https://old-fixture.trycloudflare.com\nRegistered tunnel connection\n')
        p2 = Process(lines=b'https://new-fixture.trycloudflare.com\nRegistered tunnel connection\n')
        self.launch.side_effect = [p1, p2]
        real_sleep = asyncio.sleep
        clock = Mock(wraps=asyncio)
        async def fast_wait(delay):
            gate = asyncio.Event()
            self.delays.put_nowait((delay, gate))
            await gate.wait()
        clock.sleep = fast_wait
        results = iter([True, False, False, False])
        async def fake_probe(host):
            if host is c.host and host.tunnel is p1:
                try:
                    return next(results)
                except StopIteration:
                    return False
            return True
        c = self.controller
        with (patch.object(pocket, 'HEALTH_INTERVAL', 0.01),
              patch.object(Host, 'probe_tunnel_ready', fake_probe),
              patch.object(sc, 'asyncio', clock)):
            c.start()
            await self.until(lambda: c.state()['relay_ready'] and self.publish.await_count == 1)
            self.assertEqual(self.encrypt.call_args.args[2], 'https://old-fixture.trycloudflare.com')
            gate = await self.waiting(5)
            self.assertIsNotNone(p1.returncode)
            self.assertFalse(c.state()['relay_ready'])
            self.assertIn('tunnel-reason-unhealthy', (self.folder/'plugin-events.log').read_text())
            gate.set()
            await self.until(lambda: self.publish.await_count == 2 and c.state()['relay_ready'])
            self.assertEqual(self.encrypt.call_args.args[2], 'https://new-fixture.trycloudflare.com')
            self.assertEqual(c.state()['retry_count'], 0)
            self.assertEqual(self.launch.await_count, 2)
            # Ensure real event loop yields cleanly before teardown.
            await real_sleep(0)

    async def test_missing_public_dns_never_publishes_then_retries(self):
        c=self.controller
        p1=Process(lines=b'https://broken.trycloudflare.com\nRegistered tunnel connection\n')
        p2=Process(lines=b'https://fresh.trycloudflare.com\nRegistered tunnel connection\n')
        self.launch.side_effect=[p1,p2]
        async def route(host):
            return host.tunnel is p2
        async def metrics(host):
            host.next_route_check=0
            return True
        with (patch.object(pocket,'DNS_STARTUP_GRACE',0),
              patch.object(pocket,'HEALTH_INTERVAL',.01),
              patch.object(Host,'probe_tunnel_ready',metrics),
              patch.object(Host,'public_route',route)):
            c.start()
            gate=await self.waiting(5)
            self.publish.assert_not_awaited()
            self.assertTrue(c.host.tunnel_stale)
            self.assertFalse(c.state()['relay_ready'])
            gate.set()
            await self.until(lambda:c.state()['relay_ready'])
            self.assertEqual(self.encrypt.call_args.args[2],'https://fresh.trycloudflare.com')
            self.assertEqual(self.publish.await_count,1)

    async def test_late_dns_preserves_unpublished_route_but_not_dead_route(self):
        host=Host(relay.Events(),self.store.load(),self.store)
        host.public_route=AsyncMock(return_value=False)
        host.awaiting_route=True
        for _ in range(4):self.assertFalse(await host.route_usable())
        self.assertFalse(host.tunnel_stale)
        self.assertFalse(host.healthy)
        host.public_route.return_value=True
        self.assertTrue(await host.route_usable())
        self.assertIsNone(host.missing_since)
        host.public_route.return_value=False
        await host.route_usable()
        host.missing_since-=pocket.DNS_STARTUP_GRACE+1
        for _ in range(2):self.assertFalse(await host.route_usable())
        self.assertTrue(host.tunnel_stale)

    async def test_dns_propagation_and_connected_phone(self):
        host=Host(relay.Events(),self.store.load(),self.store)
        host.public_route=AsyncMock(side_effect=[False,None,True,False])
        self.assertFalse(await host.route_usable())
        self.assertFalse(await host.route_usable())
        self.assertTrue(await host.route_usable())
        self.assertEqual(host.route_failures,0)
        self.assertFalse(await host.route_usable())
        host.clients.add(object())
        self.assertTrue(await host.route_usable())
        self.assertEqual(host.route_failures,0)
        self.assertEqual(host.public_route.await_count,4)
        self.assertFalse(host.tunnel_stale)

    async def test_transient_health_blip_does_not_restart(self):
        p1 = Process(lines=b'https://blip-fixture.trycloudflare.com\nRegistered tunnel connection\n')
        self.launch.side_effect = [p1]
        seq = iter([False, False, True])
        probed = asyncio.Event()
        count = 0
        async def fake_probe(host):
            nonlocal count
            count += 1
            try:
                val = next(seq)
            except StopIteration:
                probed.set()
                return True
            return val
        c = self.controller
        with (patch.object(pocket, 'HEALTH_INTERVAL', 0.01),
              patch.object(Host, 'probe_tunnel_ready', fake_probe)):
            c.start()
            await self.until(lambda: c.state()['relay_ready'] and probed.is_set())
            self.assertIsNone(p1.returncode)
            self.assertEqual(self.launch.await_count, 1)
            self.assertEqual(c.host.health_failures, 0)
            self.assertTrue(c.host.healthy)

    async def test_403_rate_limit_is_transient_but_permission_403_is_terminal(self):
        class FakeResp:
            def __init__(self, status, headers):
                self.status = status
                self.headers = headers
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
        class FakeSession:
            def __init__(self, resp): self.resp = resp
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def request(self, *args, **kwargs): return self.resp
        cfg = self.store.load()
        with self.assertRaises(locator.TransientPublishError):
            await REAL_PUBLISH(cfg, '{}', session_factory=lambda **kw: FakeSession(FakeResp(403, {'X-RateLimit-Remaining': '0'})))
        with self.assertRaises(locator.TransientPublishError):
            await REAL_PUBLISH(cfg, '{}', session_factory=lambda **kw: FakeSession(FakeResp(403, {'Retry-After': '60'})))
        try:
            await REAL_PUBLISH(cfg, '{}', session_factory=lambda **kw: FakeSession(FakeResp(403, {})))
        except locator.TransientPublishError:
            self.fail('plain 403 must remain terminal PublishError')
        except locator.PublishError:
            pass
        else:
            self.fail('expected PublishError for plain 403')

    async def test_expanded_reason_categories_and_metrics_arg(self):
        for text, expected in [
            (b'context canceled', 'timeout'),
            (b'failed to dial edge', 'network'),
            (b'Unregistered tunnel connection', 'network'),
            (b'bad certificate', 'tls'),
            (b'server misbehaving', 'dns'),
        ]:
            self.assertEqual(pocket.tunnel_reason(text), expected)
        c = self.controller
        c.start()
        await self.waiting()
        args = self.launch.call_args.args
        self.assertIn('--metrics', args)
        idx = args.index('--metrics')
        self.assertRegex(args[idx + 1], r'^127\.0\.0\.1:\d+$')
        self.assertEqual(c.host.ui.state, '正在建立临时外网连接…')


if __name__ == '__main__':
    unittest.main(verbosity=2)

