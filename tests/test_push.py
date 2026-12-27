"""Offline regression tests with fake data and a mocked push gateway."""
import asyncio, json, sys
from pathlib import Path
from unittest.mock import patch,AsyncMock,Mock
root=Path(__file__).resolve().parents[1]
real=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'plugin')/'runtime'
sys.path[:0]=[str(real.parent),str(real),str(real/'vendor')]
from bridge import Bridge,notice_target
from push_alerts import Push,notification_payload
from py_vapid import Vapid
from settings_controller import DesktopHost

async def test():
    b=Bridge()
    events=[]
    b.on_reply=lambda *e:events.append(e)
    with patch('bridge.published_replies',side_effect=[{'a':('old',False,'0')},None,{'a':('new',False,'1')},{'a':('new',True,'2')}]):
        await b.watch_replies()
        await b.watch_replies()
        assert not events
        await b.watch_replies()
        await b.watch_replies()
        b.tracking['a']=(None,0)
        b.finish('a','completed',{'id':'new'})
        assert len(events)==1 and b.phone_unread['a']=='new'
    b.call=AsyncMock(side_effect=[{'data':[{'name':'实验记录','id':'a'}]},
        {'data':[{'id':'other','status':'completed','items':[{'type':'agentMessage','text':'错的轮次'}]},
        {'id':'new','status':'completed','items':[{'type':'agentMessage','phase':'commentary','text':'进度'},
            {'type':'agentMessage','phase':'final_answer','text':'结果 **已完成**'}]}]}])
    detail=await b.reply_detail('a','new')
    assert detail['title']=='实验记录' and detail['body']=='结果 **已完成**'
    assert b.call.await_args_list[0].args[1]['currentAccountOnly']
    b.call=AsyncMock(return_value={'data':[]})
    assert await b.reply_detail('other','new') is None
    key=Vapid();key.generate_keys()
    push=Push(Path('unused'))
    with patch('push_alerts.webpush',return_value=Mock(status_code=201)) as send:
        push.deliver({},key,'completed','https://example.github.io/mobile/',detail)
        args=send.call_args.kwargs
        assert args['vapid_claims']['sub']=='https://example.github.io/mobile/'
        args['vapid_private_key'].sign({**args['vapid_claims'],'aud':'https://web.push.apple.com'})
        data=json.loads(args['data'])
        assert data.pop('web_push')==8030 and data.pop('mutable') is False
        native=data.pop('notification')
        assert native['body']==data['body'] and native['title']==data['title']
        assert native['navigate']=='https://example.github.io/mobile/#notice='+notice_target('a')
        assert native['data']['target']==notice_target('a')
        assert data==dict(title='实验记录',layout=3,body='结果 已完成',status='completed',target=notice_target('a'))
        assert not key.conf
    assert '结果' not in json.loads(notification_payload('approval',detail))['body']
    message=json.loads(notification_payload('completed',dict(title='对话'*50,body='开头\n'+'例'*80)))
    lines=[message['title'],message['body']]
    assert len(lines)==2 and lines[0].endswith('…') and lines[1].endswith('…') and lines[1].startswith('开头 ')
    assert json.loads(notification_payload('completed',dict(title='测试',body='1')))['body']=='1'
    from bridge import task_clock
    thread={'turns':[dict(id='id',status='interrupted',startedAt=10,completedAt=None)]}
    with patch('bridge.time.time',return_value=83):
        assert task_clock(thread,True)==dict(startedAt=10,elapsedMs=73000)
        assert not task_clock(thread,False) and not task_clock(thread,True,'other')
        thread['turns'][0]['completedAt']=82
        assert not task_clock(thread,True)
    assert len(notification_payload('completed',{**detail,'body':'例'*400}).encode())<1300
    assert 'PC34.' not in notification_payload('completed',{**detail,'body':'PC34.example.fake'})
    fake=Mock()
    fake.cfg.pages='https://example.github.io/mobile/'
    fake.options={'notify_tasks':True}
    fake.pair.valid.return_value=True
    fake.pair.key=fake.key
    fake.stop.is_set.return_value=False
    fake.reply_jobs=set()
    fake.bridge.reply_detail=AsyncMock(return_value=detail)
    with patch('relay.mark'):
        DesktopHost.enqueue_reply(fake,'a','new','completed',None)
        await asyncio.gather(*fake.reply_jobs)
    fake.push.notify.assert_called_once_with('completed',fake.cfg.pages,detail)
    fake.options['notify_tasks']=False
    DesktopHost.enqueue_reply(fake,'a','next','completed',None)
    assert not fake.reply_jobs
    fake.options['notify_tasks']=True
    fake.push=push
    push.key=key;push.sub={'safe':'mock'}
    with patch('relay.mark'),patch.object(push,'deliver',return_value=201) as send:
        push.notify('completed',fake.cfg.pages,detail)
        await asyncio.gather(*push.tasks)
        assert send.call_args.args[-1] is None and push.last_notice is None
    with patch('push_alerts.checked',side_effect=lambda x:x),patch.object(push,'save'):
        request={'subscription':push.sub,'enabled':True}
        assert push.request('pushPreview',request)['preview']
        assert push.request('pushOn',request)['preview']
        assert not push.request('pushOn',{'subscription':{'safe':'other'}})['preview']
        assert push.request('pushPreview',dict(subscription=push.sub,enabled=True))['preview']
    with patch('relay.mark') as mark,patch.object(push,'deliver',return_value=201):
        push.notify('completed',fake.cfg.pages,detail)
        await asyncio.gather(*push.tasks)
        assert push.last_result['http']==201
        receipt=push.last_notice['key']
        reply=DesktopHost.notice_state(fake,dict(pushVersion=51,surface='home',registered=True,
            worker=True,permission='granted',shown=receipt))
        assert reply['notice']['shown'] and fake.client_report['registered']
        assert reply['notice']['body']=='实验记录\n结果 已完成'
        assert mark.call_count==2
    from settings_controller import Controller
    from pairing import protect
    import tempfile,time,hashlib
    with tempfile.TemporaryDirectory() as folder:
        c=Mock();c.store.folder=Path(folder)
        fake.pair.key=b'x'*32;fake.bridge=Bridge()
        f=c.store.folder/'relay-handoff-v1.bin'
        data=dict(binding=hashlib.sha256(fake.pair.key).hexdigest(),created=time.time(),
            drafts={'t':dict(text='sample',rev='r')},
            queued={'t':dict(id='id',client='client',preview='sample',created=time.time())})
        f.write_bytes(protect(json.dumps(data).encode()))
        Controller.restore_handoff(c,fake)
        assert not f.exists() and fake.bridge.drafts['t']==data['drafts']['t']
        assert fake.bridge.queued['t'][:3]==('id','client','sample') and fake.bridge.tracking['t'][0]=='client'
    print('PASS new publication, no replay, dedup, user scope, exact preview, validated signing, opt-out')

asyncio.run(test())
