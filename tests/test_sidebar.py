"""Regression tests for local-only metadata and native manual ordering."""
import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock

here = Path(__file__).resolve().parents[1]
runtime = (Path(sys.argv[1]) if len(sys.argv)>1 else here/'plugin') / 'runtime'
sys.path[:0] = [str(runtime), str(runtime / 'vendor')]
from bridge import Bridge, Friendly

async def run():
    b = Bridge()
    rows = [dict(id=str(i), name='同名对话', updatedAt=i, source='vscode',
                 cwd=str(here), modelProvider='old' if i < 100 else 'current')
            for i in range(142)]
    rows[40]['forkedFromId']='1'
    rows[10]['ephemeral']=True
    rows[11]['attachedToThreadId']='2'
    order=['141','40','1']
    async def rpc(method,params):
        if method=='project/list':
            return {'data':[dict(id='P',name='项目',roots=[{'path':str(here)}]),
                            dict(id='Q',name='空项目',roots=[])]}
        if method=='threadSection/list':
            return {'data':[dict(id='S',name='Pinned')]}
        assert method=='thread/list' and params['modelProviders']==[]
        assert params['currentAccountOnly'] and not params['archived'] and params['useStateDbOnly']
        if params.get('sectionId'):
            assert params['sortKey']=='section_position' and params['sortDirection']=='asc'
            return {'data':[rows[int(i)] for i in order]}
        return {'data':rows[100:]} if params.get('cursor') else {'data':rows[:100],'nextCursor':'page2'}
    b.call=AsyncMock(side_effect=rpc)
    a=await b.handle({'op':'list'})
    assert len(a['threads'])==140 and a['threads'][0]['id']=='141'
    assert a['sections'][0]['ids']==order and len(a['projects'])==2
    assert all(t['projectId']=='P' for t in a['threads'])
    assert next(t for t in a['threads'] if t['id']=='40')['originalId']=='1'
    assert all('cwd' not in t and 'path' not in t for t in a['threads'])
    assert all('roots' not in p for p in a['projects'])
    rows[3]['updatedAt']=500
    order.reverse()
    a=await b.handle({'op':'list'})
    assert a['threads'][0]['id']=='3' and a['sections'][0]['ids']==order
    try:await b.handle({'op':'read','id':'not-listed'})
    except Friendly:pass
    else:raise AssertionError('unlisted thread accepted')
    print('PASS pagination, provider filter, account scope, project roots, ordered pins, recency, fork IDs, metadata')

asyncio.run(run())
