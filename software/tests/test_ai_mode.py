"""One job from directory selection through trained image-pair retrieval."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageOps
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app import ai_assist, ai_matcher, ai_rank, ai_vision, engine as scan_engine
from app.server import create_app


@pytest.fixture
def workspace():
    base=ROOT/'.qa'
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base,prefix='standalone-ai-') as tmp:
        folder=Path(tmp)/'临时相册'
        folder.mkdir()
        app=create_app(folder.parent/'db',folder.parent/'web','test-session')
        with TestClient(app) as client:
            client.post('/api/bootstrap',json={'token':'test-session'})
            client.headers.update({'X-Session':'test-session'})
            yield folder,app.state.engine,client
            assert app.state.engine.work_lock.acquire(timeout=10)
            app.state.engine.work_lock.release()


def pictures(folder):
    with Image.new('RGB',(640,420),'#dbeafe') as im:
        pen=ImageDraw.Draw(im)
        for i in range(10):
            x=25+i*61
            pen.rectangle((x,80+i*37%180,x+42,350),fill='#1e4574')
        pen.ellipse((460,25,535,100),fill='#f0ba43')
        im.save(folder/'原图.PNG')
        ImageOps.mirror(im).save(folder/'翻转.png')
    shutil.copyfile(folder/'原图.PNG',folder/'副本.png')


def start(client,folder,**config):
    response=client.post('/api/scans',json={'mode':'ai','roots':[str(folder)],**config})
    assert response.status_code==200,response.text
    return '/api/scans/'+response.json()['id']


def finished(client,path,expected='complete'):
    for _ in range(70):
        task=client.get(path+'/progress?wait=true').json()
        if task['status']!='running':
            assert task['status']==expected,task
            return task
    pytest.fail('AI job did not finish')


def test_single_job_image_only_matching_and_read_only_report(workspace,monkeypatch):
    folder,engine,client=workspace
    pictures(folder)
    private=folder/'不扫描'
    private.mkdir()
    pictures(private)
    (folder/'说明.txt').write_text('ignored')
    (folder/'损坏.jpeg').write_bytes(b'broken')
    originals={f:f.read_bytes() for f in folder.rglob('*') if f.is_file()}
    # Reuse the content-key cache even for exact copies, while keeping both
    # paths selectable for manual comparison. There is no cleanup phase.
    monkeypatch.setattr(scan_engine,'ordered_results',lambda *a,**kw:pytest.fail('regular scan started'))
    path=start(client,folder,excludes=[str(private)],images=False,extensions='txt',
               min_size=10**8,strategy='full')
    task=finished(client,path)
    stats,tid=task['stats'],task['id']
    assert task['has_ai'] is True and task['config']['mode']=='ai' and task['config']['images']
    assert stats['found']==4 and stats['ai_valid']==3 and stats['ai_skipped']==stats['errors']==1
    assert stats['ai_cached']==1 and stats['groups']==stats['removable']==stats['redundant']==0
    assert len(client.get('/api/scans').json())==1
    assert client.get(path+'/errors').json()[0]['path'].endswith('损坏.jpeg')
    assert client.get(path+'/gallery').json()['total']==3
    assert len(client.get(path+'/photos').json())==3
    data=client.get(path+'/ai').json()
    assert data['status']=='complete' and data['matcher']==ai_assist.MATCHER
    assert data['elapsed']==stats['elapsed'] and stats['elapsed']>0
    assert data['total']==4 and data['skipped']==1 and data['cached']==1
    assert stats['ai_pairs']==len(data['pairs'])>=1
    features=[json.loads(row['features']) for row in engine.rows('SELECT features FROM ai_candidates')]
    assert all(len(f)==ai_rank.FEATURE_DIM+1 for f in features)
    assert sorted(p['base'] for p in data['pairs'])==sorted(round(f[-1]*100,2) for f in features)
    duplicate=next(p for p in data['pairs'] if {p['a']['name'],p['b']['name']}=={'原图.PNG','副本.png'})
    a,b=duplicate['a']['id'],duplicate['b']['id']
    assert client.get('/api/images/'+a).status_code==200
    assert client.post(path+'/ai/pair',json={'a':a,'b':b}).status_code==200
    assert not client.get(path+'/results').json()['groups']
    plan=client.post('/api/plans',json={'task':tid,'selections':[{'keeper':a,'targets':[b]}]})
    assert plan.status_code==400 and '仅供核对' in plan.json()['detail']
    assert client.post(path+'/ai/start').status_code==400
    report=engine.export_csv(tid).decode('utf-8-sig')
    assert 'AI 图片扫描' in report and ai_assist.MATCHER in report
    assert '自动推荐对数' in report and '当前匹配分' in report and '可处理逻辑容量' not in report
    assert not engine.operations() and not engine.quarantine() and not engine.rows('SELECT * FROM plans')
    assert originals=={f:f.read_bytes() for f in folder.rglob('*') if f.is_file()}


def test_cached_repeated_scan_restart_and_content_key_teaching(workspace,monkeypatch):
    folder,engine,client=workspace
    pictures(folder)
    first=start(client,folder)
    task=finished(client,first)
    pair=client.get(first+'/ai').json()['pairs'][0]
    payload={'a':pair['a']['id'],'b':pair['b']['id'],'decision':'similar'}
    assert client.post(first+'/ai/review',json=payload).json()['learning']['similar']==1
    monkeypatch.setattr(Image,'open',lambda *a,**kw:pytest.fail('cached file unnecessarily decoded'))
    second=start(client,folder)
    assert finished(client,second)['stats']['ai_cached']==3
    rerun=client.get(second+'/ai').json()
    assert rerun['learning']['similar']==1
    by_name={r['name']:r['id'] for r in client.get(second+'/photos').json()}
    relabel={k:by_name[pair[k]['name']] for k in ('a','b')}
    taught=client.post(second+'/ai/review',json={**relabel,'decision':'different'}).json()
    assert taught['learning']==dict(enabled=True,similar=0,different=1)
    restored=client.post(second+'/ai/review',json={**relabel,'decision':''}).json()
    assert restored['learning']==dict(enabled=True,similar=1,different=0)
    reopened=create_app(engine.data_dir,folder.parent/'web','another-session')
    assert reopened.state.engine.task(task['id'])==task
    entries=reopened.state.ai.status(task['id'])
    assert entries['learning']['similar']==1 and entries['matcher']==ai_assist.MATCHER
    assert client.post('/api/history/clear',json={'confirm':'清空全部记录'}).status_code==200
    assert not engine.tasks() and not engine.rows('SELECT * FROM ai_cache')
    assert not engine.rows('SELECT * FROM ai_lessons') and len(list(folder.iterdir()))==3


@pytest.mark.parametrize('stage',['ai_load','ai_extract','ai_match','save'])
def test_scan_cancel_inference_and_atomic_publication(workspace,monkeypatch,stage):
    folder,engine,client=workspace
    pictures(folder)
    target,name={'ai_load':(ai_vision,'ready'),'ai_extract':(ai_vision,'describe'),
                 'ai_match':(ai_rank,'candidates'),'save':(ai_assist,'publish')}[stage]
    original=getattr(target,name)
    entered,release=threading.Event(),threading.Event()
    def delayed(*args,**kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args,**kwargs)
    monkeypatch.setattr(target,name,delayed)
    path=start(client,folder)
    try:
        assert entered.wait(10)
        progress=client.get(path+'/progress').json()
        assert progress['status']=='running' and progress['stats']['stage']==stage
        assert not progress['has_ai']
        time.sleep(.04)
        assert client.get(path+'/progress').json()['stats']['elapsed']>progress['stats']['elapsed']
        assert client.get('/api/ai/activity').json()['task'] is None
        assert client.post('/api/scans',json={'roots':[str(folder)]}).status_code==400
        assert client.post('/api/history/clear',json={'confirm':'清空全部记录'}).status_code==400
        assert client.post(path+'/cancel').json()['ok']
    finally:
        release.set()
    task=finished(client,path,'cancelled')
    assert not task['has_ai'] and not task['stats']['ai_pairs']
    assert not engine.work_lock.locked()
    assert not engine.rows('SELECT * FROM ai_runs') and not engine.rows('SELECT * FROM ai_candidates')
    assert client.get(path+'/ai').status_code==400
    again=start(client,folder,mode='standard')
    normal=finished(client,again)
    assert normal['stats']['groups']==1 and not normal['has_ai']


def test_empty_corrupt_and_model_failure_are_distinct(workspace,monkeypatch):
    folder,engine,client=workspace
    assert client.post('/api/scans',json={'roots':[str(folder)],'mode':'other'}).status_code==422
    (folder/'无图片.txt').write_text('no images')
    path=start(client,folder)
    empty=finished(client,path)
    assert empty['has_ai'] and empty['stats']['found']==0
    assert not client.get(path+'/ai').json()['pairs']
    (folder/'坏图.png').write_bytes(b'bad')
    path=start(client,folder)
    skipped=finished(client,path)
    assert skipped['stats']['found']==skipped['stats']['ai_skipped']==1
    assert skipped['stats']['ai_valid']==0
    def broken():
        raise RuntimeError('无法加载本机 AI 模型，请重新安装。')
    monkeypatch.setattr(ai_vision,'ready',broken)
    pictures(folder)
    path=start(client,folder)
    failed=finished(client,path,'failed')
    assert not failed['has_ai'] and '模型' in failed['stats']['ai_error']
    assert not engine.work_lock.locked()
    assert finished(client,start(client,folder,mode='standard'))['stats']['groups']==1


def test_single_photo_still_checks_trained_weights(workspace,monkeypatch):
    folder,engine,client=workspace
    def broken():
        raise RuntimeError('无法加载本机 AI 模型，请重新安装文件指纹。常规扫描仍可使用。')
    monkeypatch.setattr(ai_matcher,'load',broken)
    Image.new('RGB',(50,50),'white').save(folder/'一张图片.png')
    path=start(client,folder)
    task=finished(client,path,'failed')
    assert '模型' in task['stats']['ai_error'] and not task['has_ai']
    assert not engine.rows('SELECT * FROM ai_cache')
    assert finished(client,start(client,folder,mode='standard'))['stats']['found']==1


def test_legacy_cache_and_summary_upgrade_without_relabelling(workspace):
    folder,engine,client=workspace
    pictures(folder)
    path=start(client,folder)
    task=finished(client,path)
    tid=task['id']
    pair=client.get(path+'/ai').json()['pairs'][0]
    payload={'a':pair['a']['id'],'b':pair['b']['id'],'decision':'similar'}
    assert client.post(path+'/ai/review',json=payload).json()['learning']['similar']==1
    # Simulate an existing 2.7 database without the optional pHash cache,
    # matcher label, or scan mode. Migration must be additive and idempotent.
    with engine.connection() as db:
        db.execute('ALTER TABLE ai_cache DROP COLUMN phash')
        db.execute('ALTER TABLE ai_cache DROP COLUMN crop')
        config=task['config']
        del config['mode']
        db.execute('UPDATE tasks SET config=?',(json.dumps(config),))
        db.execute("UPDATE ai_runs SET summary=json_remove(summary,'$.matcher')")
        db.execute("UPDATE ai_candidates SET features=json_remove(features,'$[#-1]')")
        db.execute("UPDATE ai_lessons SET features=json_remove(features,'$[#-1]')")
    app=create_app(engine.data_dir,folder.parent/'web','legacy')
    reopened=app.state.engine
    assert reopened.tasks()[0]['has_ai'] and reopened.task(tid)['has_ai']
    assert app.state.ai.status(tid)['matcher']==''
    assert '旧版 AI 评分' in reopened.export_csv(tid).decode('utf-8-sig')
    before=len(reopened.rows('SELECT * FROM ai_cache'))
    again=reopened.start_scan(dict(roots=[str(folder)],mode='ai'),False)
    assert reopened.task(again)['status']=='complete'
    assert len(reopened.rows('SELECT * FROM ai_cache WHERE phash IS NOT NULL AND crop IS NOT NULL'))==before==2
    assert app.state.ai.status(again)['matcher']==ai_assist.MATCHER
    assert app.state.ai.status(again)['learning']['similar']==1
