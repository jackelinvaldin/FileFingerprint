"""Real offline inference and reversible preferences against disposable albums."""
from pathlib import Path
import shutil
import sys
import threading
import time
import tempfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.server import create_app
from app import ai_vision
from app.ai_assist import TABLES


@pytest.fixture
def album():
    base=ROOT/'.qa'
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base,prefix='ai-') as name:
        folder=Path(name)/'测试相册'
        folder.mkdir()
        with Image.new('RGB',(640,420),'#dbeafe') as im:
            pen=ImageDraw.Draw(im)
            for i in range(10):
                x=25+i*61
                pen.rectangle((x,80+i*37%180,x+42,350),fill='#1e4574')
            pen.ellipse((460,25,535,100),fill='#f0ba43')
            im.save(folder/'图表.png')
            im.crop((64,42,576,378)).save(folder/'局部.png')
            ImageOps.mirror(im).save(folder/'镜像.png')
            im.resize((256,168)).save(folder/'小图.jpg',quality=90)
        shutil.copyfile(folder/'图表.png',folder/'完全副本.png')
        Image.new('RGB',(60,60),'white').save(folder/'无关.png')
        app=create_app(folder.parent/'db',folder.parent/'web','token')
        with TestClient(app) as client:
            client.post('/api/bootstrap',json={'token':'token'})
            client.headers.update({'X-Session':'token'})
            engine=app.state.engine
            tid=engine.start_scan({'roots':[str(folder)],'images':True,'distance':6},False)
            yield app,client,engine,tid,folder
            assert engine.work_lock.acquire(timeout=10)
            engine.work_lock.release()


def url(tid):
    return '/api/scans/'+tid+'/ai'


def finished(client,tid):
    for _ in range(600):
        data=client.get(url(tid)).json()
        if data['status']!='running':
            return data
        time.sleep(.025)
    pytest.fail('AI timed out')


def run(client,tid):
    first=client.post(url(tid)+'/start',json={})
    assert first.status_code==200,first.text
    data=finished(client,tid)
    assert data['status']=='complete',data
    return data


def label(pair,decision):
    return dict(a=pair['b']['id'],b=pair['a']['id'],decision=decision)


def test_ai_complements_original_and_never_changes_files(album):
    app,client,engine,tid,folder=album
    originals={f.name:f.read_bytes() for f in folder.iterdir()}
    before=engine.similar(tid,6)
    assert not engine.rows('SELECT * FROM ai_cache')
    assert client.get(url(tid)).json()['status']=='idle'
    data=run(client,tid)
    assert data['total']==5 and data['skipped']==data['cached']==0
    assert data['model']=='MobileNetV2'
    assert before==engine.similar(tid,6)
    assert len(engine.groups(tid))==1
    assert len(data['pairs'])>=3 and any(p['distance']>6 for p in data['pairs'])
    assert all('无关.png' not in (p['a']['name'],p['b']['name']) for p in data['pairs'])
    pair=next(p for p in data['pairs'] if p['distance']>6)
    with pytest.raises(ValueError):
        engine.plan(tid,[dict(keeper=pair['a']['id'],targets=[pair['b']['id']])])
    assert run(client,tid)['cached']==5
    assert originals=={f.name:f.read_bytes() for f in folder.iterdir()}
    assert not engine.operations() and not engine.quarantine()


def test_learning_adjusts_unseen_pairs_pause_reset_and_export(album):
    app,client,engine,tid,folder=album
    data=run(client,tid)
    pair=data['pairs'][0]
    teach=url(tid)+'/review'
    settings=url(tid)+'/learning'
    def post(path,body):
        r=client.post(path,json=body)
        assert r.status_code==200,r.text
        return r.json()
    positive=post(teach,label(pair,'similar'))
    assert positive['learning']==dict(enabled=True,similar=1,different=0)
    assert any(not p['decision'] and p['score']>p['base'] for p in positive['pairs'])
    report=engine.export_csv(tid).decode('utf-8-sig')
    assert 'AI 辅助识别' in report and '当前匹配分' in report and '相似' in report
    negative=post(teach,label(pair,'different'))
    assert negative['learning']==dict(enabled=True,similar=0,different=1)
    assert any(not p['decision'] and p['score']<p['base'] for p in negative['pairs'])
    off=post(settings,{'enabled':False})
    assert all(p['score']==p['base'] for p in off['pairs'])
    other=data['pairs'][1]
    post(teach,label(other,'similar'))
    again=create_app(engine.data_dir,engine.data_dir/'web','second')
    saved=again.state.ai.status(tid)
    assert saved['learning']==dict(enabled=False,different=1,similar=0)
    assert len([p for p in saved['pairs'] if p['decision']])==2
    post(settings,{'enabled':True})
    replay=post(teach,label(other,'similar'))
    assert replay['learning']==dict(enabled=True,different=1,similar=1)
    undo=post(teach,label(other,''))
    assert undo['learning']['similar']==0
    reset=post(settings,{'reset':True})
    assert reset['learning']==dict(enabled=True,different=0,similar=0)
    assert any(p['decision']=='different' for p in reset['pairs'])
    assert all(p['score']==p['base'] and not p['learned'] for p in reset['pairs'])


def test_prefers_latest_label_without_recounting_retaught_images(album):
    app,client,engine,tid,folder=album
    first=run(client,tid)['pairs'][0]
    assert client.post(url(tid)+'/review',json=label(first,'different')).status_code==200
    nxt=engine.start_scan(dict(roots=[str(folder)],images=True),False)
    data=run(client,nxt)
    assert data['cached']==5 and all(not p['decision'] for p in data['pairs'])
    pair=next(p for p in data['pairs'] if all(p[k]['name']==first[k]['name'] for k in ('a','b')))
    assert pair['score']<pair['base']
    r=client.post(url(nxt)+'/review',json=label(pair,'similar')).json()
    assert r['learning']==dict(enabled=True,similar=1,different=0)
    assert client.post(url(nxt)+'/review',json=label(pair,'')).json()['learning']['different']==1
    assert client.post('/api/history/clear',json={'confirm':'清空全部记录'}).json()['ok']
    assert client.get(url(tid)).status_code==400
    assert all(not engine.rows('SELECT * FROM '+table) for table in TABLES)
    assert len(list(folder.iterdir()))==6


def test_self_selected_pair_is_not_a_lesson_until_reviewed(album):
    app,client,engine,tid,folder=album
    ids={f['name']:f['id'] for f in engine.rows('SELECT name,id FROM files WHERE task=?',(tid,))}
    path=url(tid)+'/pair'
    choice={'a':ids['无关.png'],'b':ids['局部.png']}
    assert client.post(path,json=choice).status_code==400
    data=run(client,tid)
    for a,b in [(ids['图表.png'],ids['完全副本.png']),(choice['a'],choice['a']),('missing',choice['b'])]:
        assert client.post(path,json=dict(a=a,b=b)).status_code==400
    new=client.post(path,json=choice).json()
    assert len(new['pairs'])==len(data['pairs'])+1
    assert not engine.rows('SELECT * FROM ai_lessons')
    manual,=[p for p in new['pairs'] if p['manual']]
    assert manual['decision']==''
    r=client.post(url(tid)+'/review',json=label(manual,'different')).json()
    assert r['learning']['different']==1
    assert any(p['manual'] and p['decision']=='different' for p in run(client,tid)['pairs'])
    assert client.post(url(tid)+'/review',json=label(manual,'')).json()['learning']['different']==0
    assert not engine.operations()


def test_original_mode_undo_and_candidate_validation(album):
    app,client,engine,tid,folder=album
    data=run(client,tid)
    pair=next(p for p in data['pairs'] if p['distance']<=32)
    assert client.post(url(tid)+'/review',json=label(pair,'different')).status_code==200
    assert any(p['decision']=='different' for p in engine.similar(tid,32)['pairs'])
    engine.review(tid,pair['a']['id'],pair['b']['id'],'')
    assert client.get(url(tid)).json()['learning']['different']==0
    forged=label(pair,'similar')
    forged['a']=engine.one("SELECT id FROM files WHERE name='无关.png'")['id']
    assert client.post(url(tid)+'/review',json=forged).status_code==400
    assert client.post(url(tid)+'/learning',json={'enabled':'no'}).status_code==422
    assert client.post(url(tid)+'/learning',json={}).status_code==400
    assert client.post(url(tid)+'/learning',json={'reset':True,'enabled':True}).status_code==400
    assert client.post(url(tid)+'/review',json=label(pair,'delete')).status_code==422
    assert not engine.rows('SELECT * FROM image_reviews')
    client.headers.clear()
    assert client.post(url(tid)+'/start',json={}).status_code==403


def test_skip_changed_and_missing_files_no_stale_cache(album):
    app,client,engine,tid,folder=album
    pair=run(client,tid)['pairs'][0]
    (folder/pair['a']['name']).write_bytes(b'changed')
    (folder/pair['b']['name']).unlink()
    assert client.post(url(tid)+'/review',json=label(pair,'different')).status_code in (400,409)
    again=run(client,tid)
    assert again['skipped']==2 and again['cached']==3
    assert all(f['name'] not in (pair['a']['name'],pair['b']['name']) for p in again['pairs'] for f in (p['a'],p['b']))


def test_cancel_releases_lock_and_model_failure_does_not_break_phash(album,monkeypatch):
    app,client,engine,tid,folder=album
    entered,release=threading.Event(),threading.Event()
    def delayed():
        entered.set()
        release.wait(timeout=8)
    before=engine.similar(tid,6)
    with monkeypatch.context() as m:
        m.setattr(ai_vision,'ready',delayed)
        assert client.post(url(tid)+'/start').json()['status']=='running'
        assert entered.wait(timeout=5)
        assert client.get('/api/ai/activity').json()['task']==tid
        assert client.post(url(tid)+'/start').status_code==400
        assert client.post('/api/history/clear',json={'confirm':'清空全部记录'}).status_code==400
        assert client.post(url(tid)+'/cancel').status_code==200
        release.set()
        assert finished(client,tid)['status']=='cancelled'
    def failed():
        raise RuntimeError('no model')
    with monkeypatch.context() as m:
        m.setattr(ai_vision,'ready',failed)
        client.post(url(tid)+'/start')
        assert finished(client,tid)['status']=='failed'
    assert not engine.work_lock.locked()
    assert engine.similar(tid,6)==before
    assert not engine.rows('SELECT * FROM ai_candidates')
    assert run(client,tid)['pairs']
    off=engine.start_scan(dict(roots=[str(folder)],images=False),False)
    assert client.post(url(off)+'/start').status_code==400
    assert not engine.work_lock.locked()

