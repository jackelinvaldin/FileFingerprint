import json
import os
import shutil
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.engine import Engine
from app.filesystem import locked_file,rename_handle,digest,signature,io_path

@pytest.fixture
def env(tmp_path):
    root=tmp_path/'资料';root.mkdir()
    e=Engine(tmp_path/'db')
    return e,root

def seed(root):
    (root/'原件.txt').write_bytes(b'original\x00data'*100)
    (root/'副本.txt').write_bytes((root/'原件.txt').read_bytes())
    (root/'同大小.txt').write_bytes(b'differentdata'*100)
    (root/'唯一文件.bin').write_bytes(b'single')

def scan(e,root,**kwargs):
    tid=e.start_scan(dict(roots=[str(root)],excludes=[],min_size=0,images=False,**kwargs),False)
    assert e.task(tid)['status']=='complete',e.task(tid)
    return tid,e.groups(tid)

def plan_one(e,tid,groups):
    a,b=groups[0]['files'][:2]
    return e.plan(tid,[dict(keeper=a['id'],targets=[b['id']])]),a,b

def test_windows_handle_move(env):
    e,r=env;source=r/'原.txt';source.write_bytes(b'abc');dest=r/'新.txt'
    with locked_file(source,True) as f:
        assert digest(f)==__import__('hashlib').sha256(b'abc').hexdigest()
        rename_handle(f,source,dest)
    assert dest.read_bytes()==b'abc' and not source.exists()

def test_exact_and_filters(env):
    e,r=env;seed(r);tid,groups=scan(e,r)
    assert len(groups)==1 and len(groups[0]['files'])==2
    assert e.task(tid)['stats']['found']==4
    assert e.task(tid)['stats']['hashed']==3
    tid2,g2=scan(e,r,strategy='full')
    assert len(g2)==1 and e.task(tid2)['stats']['hashed']==4
    assert e.task(tid2)['stats']['read_bytes']>e.task(tid)['stats']['read_bytes']

def test_size_not_sufficient(env):
    e,r=env;(r/'one').write_bytes(b'aaa');(r/'two').write_bytes(b'bbb')
    assert scan(e,r)[1]==[]

def test_changed_first_candidate_does_not_hide_later_duplicates(env,monkeypatch):
    import app.engine as engine
    e,r=env
    for name in ('a','b','c'):(r/name).write_bytes(b'same')
    calls=0
    def change_after_hash(*args):
        nonlocal calls
        result=digest(*args)
        calls+=1
        if calls==3:(r/'a').write_bytes(b'updated')
        return result
    monkeypatch.setattr(engine,'digest',change_after_hash)
    tid,groups=scan(e,r)
    assert e.task(tid)['stats']['errors']==1
    assert e.one('SELECT path FROM errors')['path']==str(r/'a')
    assert sorted(f['name'] for f in groups[0]['files'])==['b','c']

def test_same_name_different_contents_and_overlapping_roots(env):
    e,r=env
    other=r.parent/'其他资料';other.mkdir()
    sub=r/'原始';sub.mkdir()
    (sub/'说明.txt').write_bytes(b'abc')
    (other/'说明.txt').write_bytes(b'xyz')
    (other/'异名.txt').write_bytes(b'abc')
    tid=e.start_scan(dict(roots=[str(sub),str(other),str(r)],images=False),False)
    assert e.task(tid)['stats']['found']==3
    assert len(e.task(tid)['config']['roots'])==2
    assert {Path(f['path']) for f in e.groups(tid)[0]['files']}=={sub/'说明.txt',other/'异名.txt'}

def test_zero_and_unicode_overlap(env):
    e,r=env;sub=r/'子文件夹';sub.mkdir()
    (r/'空文件').touch();(sub/'空文件副本').touch()
    tid=e.start_scan(dict(roots=[str(r),str(sub)],excludes=[],images=False),False)
    assert len(e.task(tid)['config']['roots'])==1
    assert len(e.groups(tid))==1

def test_min_extensions_exclusion(env):
    e,r=env;seed(r);sub=r/'排除';sub.mkdir();(sub/'file.txt').write_bytes(b'x')
    tid=e.start_scan(dict(roots=[str(r)],excludes=[str(sub)],min_size=100,extensions='txt',images=False),False)
    assert e.task(tid)['stats']['found']==3

def test_move_to_bin_and_replay_prevented(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    assert not (r/'.filefingerprint-bin').exists()
    assert e.run_plan(p['id'])[0]['ok']
    dest=Path(e.quarantine()[0]['path'])
    assert dest.read_bytes()==Path(a['path']).read_bytes()
    assert not Path(b['path']).exists() and dest.parent==r/'.filefingerprint-bin'
    assert signature(dest.stat())=={k:b[k] for k in signature(dest.stat())}
    assert e.groups(tid)[0]['files'][1]['availability']=='isolated'
    assert '已移到回收站' in e.export_csv(tid).decode('utf-8-sig')
    assert scan(e,r)[1]==[]
    with pytest.raises(ValueError):e.run_plan(p['id'])
    with pytest.raises((OSError,ValueError)):plan_one(e,tid,gs)
    assert e.one("SELECT * FROM operations WHERE state='complete'")['kind']=='bin'

def test_http_bin_purge_guards_and_totals(tmp_path):
    """Exercise the native rename and final deletion on fresh test data only."""
    from fastapi.testclient import TestClient
    from app.server import create_app
    root=tmp_path/'临时测试';root.mkdir()
    seed(root)
    api=create_app(tmp_path/'data',tmp_path/'web','secret')
    e=api.state.engine
    tid,groups=scan(e,root)
    a,b=groups[0]['files']
    with TestClient(api) as c:
        assert c.post('/api/bootstrap',json={'token':'secret'}).status_code==200
        c.headers.update({'X-Session':'secret'})
        assert c.get('/api/session').json()['version']=='3.3.0'
        preview=c.post('/api/plans',json={'task':tid,'selections':[{'keeper':a['id'],'targets':[b['id']]}]}).json()
        assert (preview['count'],preview['bytes'])==(1,b['size'])
        run='/api/plans/'+preview['id']+'/execute'
        assert c.post(run,json={'confirm':'未确认'}).status_code==400
        assert Path(b['path']).exists()
        assert c.post(run,json={'confirm':'移到回收站'}).json()[0]['ok']
        q,=c.get('/api/bin').json()
        source=Path(q['path'])
        assert source.is_file() and q['original']==b['path']
        assert c.post('/api/history/clear',json={'confirm':'无效确认'}).status_code==400
        purge='/api/bin/'+b['id']+'/purge'
        assert c.post(purge,json={}).status_code==400
        assert c.post(purge,json={'confirm':'彻底删除','path':'stale'}).status_code==400
        assert source.is_file()
        payload={'confirm':'彻底删除','path':q['path']}
        assert c.post(purge,json=payload).json()=={'ok':True}
        assert not source.exists() and Path(a['path']).is_file() and not c.get('/api/bin').json()
        assert c.post(purge,json=payload).status_code==400
        assert e.groups(tid)[0]['files'][1]['availability']=='purged'
        ops=c.get('/api/operations').json()
        assert all(o['original']==b['path'] for o in ops)
        assert [o['kind'] for o in ops if o['state']=='complete']==['purge','bin']
        for uri in ('/api/export','/api/export?task='+tid):
            text=c.get(uri).content.decode('utf-8-sig')
            assert f"累计移到回收站,1,{b['size']}" in text and f"累计彻底删除,1,{b['size']}" in text
            assert '当前回收站,0,0' in text and b['path'] in text

def test_purge_requires_verified_surviving_copy(env):
    e,r=env;seed(r);tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert e.run_plan(plan['id'])[0]['ok']
    q,=e.quarantine()
    original=Path(a['path'])
    st=original.stat()
    original.write_bytes(b'x'*a['size'])
    os.utime(original,ns=(st.st_atime_ns,st.st_mtime_ns))
    with pytest.raises(ValueError,match='可用副本'):
        e.restore_or_purge(q['id'],'purge',confirm='彻底删除')
    assert Path(q['path']).exists()
    assert e.restore_or_purge(q['id'],'restore')['ok']
    assert Path(b['path']).read_bytes()==b'original\x00data'*100

def test_renames_conflicts_and_stale_dialog(env):
    e,r=env;seed(r);tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert e.run_plan(plan['id'])[0]['ok']
    first,=e.quarantine()
    for bad in ('..','../escape.txt','x:y','x.','路径/文件','*.zip','.fingerprint-quarantine'):
        with pytest.raises(ValueError):
            e.restore_or_purge(b['id'],'restore',bad)
    assert e.restore_or_purge(b['id'],'restore')['ok']
    with pytest.raises(ValueError):
        e.restore_or_purge(b['id'],'restore')
    new,_,_=plan_one(e,tid,groups)
    assert e.run_plan(new['id'])[0]['ok']
    current,=e.quarantine()
    assert current['path']!=first['path']
    with pytest.raises(ValueError):
        e.restore_or_purge(b['id'],'purge',confirm='彻底删除',expected_path=first['path'])
    assert Path(current['path']).is_file() and Path(a['path']).is_file()

@pytest.mark.parametrize('present',[True,False])
def test_interrupted_purge_never_retries(env,present):
    e,r=env;seed(r);tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert e.run_plan(plan['id'])[0]['ok']
    q,=e.quarantine()
    oid=e.log_op('crash',tid,b['id'],'purge',q['path'],'',q['sha'],q['size'])
    if not present:Path(q['path']).rename(r/'用户移走的文件')
    restarted=Engine(e.data_dir)
    assert restarted.one('SELECT * FROM operations WHERE id=?',(oid,))['state']==('failed' if present else 'review')
    assert len(restarted.quarantine())==1
    if present:
        assert restarted.clear_history()['ok']
    else:
        with pytest.raises(ValueError):restarted.clear_history()
    assert Path(a['path']).exists()
    assert Path(q['path'] if present else r/'用户移走的文件').exists()

def test_interrupted_rename_restore_reconciles(env):
    e,r=env;seed(r);tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert e.run_plan(plan['id'])[0]['ok']
    q,=e.quarantine();target=r/'改名找回.txt'
    oid=e.log_op('crash',tid,b['id'],'restore',q['path'],target,q['sha'],q['size'])
    with locked_file(q['path'],True) as f:rename_handle(f,q['path'],target)
    restarted=Engine(e.data_dir)
    assert not restarted.quarantine()
    assert restarted.one('SELECT * FROM operations WHERE id=?',(oid,))['state']=='complete'
    assert restarted.groups(tid)[0]['files'][1]['availability']=='renamed'
    assert target.read_bytes()==Path(a['path']).read_bytes()

def legacy_move(e,r,tid,b):
    dest=r/'.fingerprint-quarantine'/b['id'];dest.parent.mkdir()
    e.log_op('previous',tid,b['id'],'isolate',b['path'],dest,b['sha'],b['size'])
    with locked_file(b['path'],True) as f:rename_handle(f,b['path'],dest)
    e.reconcile()
    return dest

def test_legacy_restore_and_clear(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    q=legacy_move(e,r,tid,b)
    assert len(e.quarantine())==1
    Path(b['path']).write_bytes(b'new content')
    with pytest.raises(FileExistsError):e.restore_or_purge(b['id'],'restore')
    e.restore_or_purge(b['id'],'restore','恢复副本.txt')
    assert Path(b['path']).read_bytes()==b'new content'
    assert (r/'恢复副本.txt').read_bytes()==Path(a['path']).read_bytes()
    assert e.groups(tid)[0]['files'][1]['availability']=='renamed'
    assert e.clear_history()['ok']
    assert not e.tasks() and not e.rows('SELECT * FROM quarantine')
    assert Path(a['path']).exists() and not q.exists()

def test_move_failure_never_falls_back_to_delete(env,monkeypatch):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    def fail(*args):raise OSError('无法写入软件回收站')
    monkeypatch.setattr('app.engine.rename_handle',fail)
    assert not e.run_plan(p['id'])[0]['ok']
    assert e.one('SELECT * FROM operations')['state']=='failed'
    for f in (a,b):assert Path(f['path']).exists()
    assert not e.quarantine() and not list((r/'.filefingerprint-bin').glob('*.bin'))

def test_clear_history_does_not_touch_files(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    e.log_op('test',tid,a['id'],'recycle',a['path'],'',a['sha'],a['size'],'failed','no')
    with e.work_lock:
        with pytest.raises(ValueError):e.clear_history()
    assert e.clear_history()['ok']
    assert not e.tasks() and not e.jobs and not e.progress
    for name in ('image_reviews','operations','plans','files','errors','quarantine','tasks'):
        assert not e.rows('SELECT * FROM '+name)
    with pytest.raises(ValueError):e.run_plan(p['id'])
    assert Path(a['path']).exists() and Path(b['path']).exists()

def test_reconcile_recycle_never_retries(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    for f in (a,b):
        e.log_op('lost',tid,f['id'],'recycle',f['path'],'',f['sha'],f['size'])
    Path(b['path']).rename(r/'moved.txt')
    restarted=Engine(e.data_dir)
    assert restarted.one('SELECT * FROM operations WHERE file_id=?',(a['id'],))['state']=='failed'
    assert restarted.one('SELECT * FROM operations WHERE file_id=?',(b['id'],))['state']=='review'
    assert Path(a['path']).exists() and (r/'moved.txt').exists()

@pytest.mark.parametrize('change',['keeper','candidate'])
def test_change_after_preview(env,change):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    Path((a if change=='keeper' else b)['path']).write_bytes(b'changed')
    result=e.run_plan(p['id']);assert not result[0]['ok']
    assert Path(a['path']).exists() and Path(b['path']).exists()

def test_no_all_removed_plan(env):
    e,r=env;seed(r);tid,gs=scan(e,r);a,b=gs[0]['files']
    with pytest.raises(ValueError):e.plan(tid,[dict(keeper=a['id'],targets=[a['id'],b['id']])])
    with pytest.raises(ValueError):e.plan(tid,[dict(keeper=a['id'],targets=[b['id']]),dict(keeper=b['id'],targets=[a['id']])])

def test_tampered_quarantine(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs);legacy_move(e,r,tid,b)
    q=e.one('SELECT * FROM quarantine');Path(q['path']).write_bytes(b'tampered')
    with pytest.raises(ValueError):e.restore_or_purge(q['id'],'restore')
    assert Path(q['path']).exists()

def test_reconcile_move_before_db_commit(env):
    e,r=env;seed(r);tid,gs=scan(e,r);a,b=gs[0]['files'];target=r/'.fingerprint-quarantine'/'interrupted.txt';target.parent.mkdir()
    oid=e.log_op('crash',tid,b['id'],'isolate',b['path'],target,b['sha'],b['size'])
    with locked_file(b['path'],True) as f:rename_handle(f,b['path'],target)
    restarted=Engine(e.data_dir)
    assert restarted.one('SELECT * FROM operations WHERE id=?',(oid,))['state']=='complete'
    assert restarted.one('SELECT * FROM quarantine')['state']=='isolated'
    restarted.restore_or_purge(b['id'],'restore');assert Path(b['path']).exists()

def test_reconcile_ambiguous_keeps_both(env):
    e,r=env;seed(r);tid,gs=scan(e,r);a,b=gs[0]['files'];target=r/'ambiguous';shutil.copy2(b['path'],target)
    oid=e.log_op('crash',tid,b['id'],'isolate',b['path'],target,b['sha'],b['size'])
    Engine(e.data_dir)
    assert e.one('SELECT * FROM operations WHERE id=?',(oid,))['state']=='review'
    assert Path(b['path']).exists() and target.exists()

def test_hardlinks_skipped(env):
    e,r=env;(r/'a').write_bytes(b'test');os.link(r/'a',r/'b')
    tid,gs=scan(e,r);assert gs==[] and e.task(tid)['stats']['errors']==2

@pytest.mark.skipif(os.name!='nt',reason='Windows sharing test')
def test_busy_writer_rejected(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    with open(b['path'],'ab') as writer:
        result=e.run_plan(p['id'])
    assert not result[0]['ok'] and Path(b['path']).exists()

@pytest.mark.skipif(os.name!='nt',reason='Windows sharing test')
def test_busy_writer_does_not_block_other_scan_results(env):
    e,r=env
    for name in ('a','b','c'):(r/name).write_bytes(b'abc')
    with (r/'a').open('ab'):
        tid,groups=scan(e,r)
    assert e.task(tid)['stats']['errors']==1
    assert e.one('SELECT path FROM errors')['path']==str(r/'a')
    assert [f['name'] for f in groups[0]['files']]==['b','c']

def test_move_interrupted_before_commit_does_not_continue(env,monkeypatch):
    e,r=env
    for name in ('a','b','c'):(r/name).write_bytes(b'same')
    tid,groups=scan(e,r)
    a,b,c=groups[0]['files']
    plan=e.plan(tid,[{'keeper':a['id'],'targets':[b['id'],c['id']]}])
    def move_then_error(*args):
        rename_handle(*args)
        raise OSError('模拟移动完成后、写入完成状态前异常')
    monkeypatch.setattr('app.engine.rename_handle',move_then_error)
    assert [item['ok'] for item in e.run_plan(plan['id'])]==[False,False]
    assert e.one('SELECT state FROM operations')['state']=='review'
    assert not Path(b['path']).exists() and Path(c['path']).exists() and Path(a['path']).exists()
    with pytest.raises(ValueError):e.clear_history()
    restarted=Engine(e.data_dir)
    assert restarted.one('SELECT state FROM operations')['state']=='complete'
    assert restarted.quarantine()[0]['id']==b['id']

def test_changed_isolated_file_with_same_metadata_stays_in_quarantine(env):
    e,r=env;seed(r);tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert e.run_plan(plan['id'])[0]['ok']
    q,=e.quarantine()
    path=Path(q['path'])
    st=path.stat()
    path.write_bytes(b'!'*st.st_size)
    os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
    assert signature(path.stat())==signature(st)
    with pytest.raises(ValueError,match='内容已变化'):e.restore_or_purge(b['id'],'restore')
    with pytest.raises(ValueError,match='内容已变化'):e.restore_or_purge(b['id'],'purge',confirm='彻底删除')
    assert path.is_file() and Path(a['path']).is_file() and not Path(b['path']).exists()

def test_empty_file_quarantine_and_restore(env):
    e,r=env
    (r/'空文件').touch()
    (r/'副本').touch()
    tid,groups=scan(e,r);plan,a,b=plan_one(e,tid,groups)
    assert plan['bytes']==0 and plan['count']==1
    assert e.run_plan(plan['id'])[0]['ok']
    assert e.restore_or_purge(b['id'],'restore')['ok']
    assert Path(b['path']).read_bytes()==Path(a['path']).read_bytes()==b''

def test_cancel_discards_partial_groups(env,monkeypatch):
    e,r=env;seed(r)
    import app.engine as m
    original=m.digest
    def cancel(f,on_read=None,cancelled=None):
        next(iter(e.jobs.values())).set()
        return original(f,on_read,cancelled)
    monkeypatch.setattr(m,'digest',cancel)
    tid=e.start_scan(dict(roots=[str(r)],excludes=[],images=False),False)
    assert e.task(tid)['status']=='cancelled' and e.groups(tid)==[]

def test_phash_different_size(env):
    from PIL import Image,ImageDraw
    e,r=env;im=Image.new('RGB',(320,240),'white');d=ImageDraw.Draw(im);d.ellipse((30,50,150,190),fill='blue');d.rectangle((170,70,260,200),fill='red')
    im.save(r/'原图.png');im.resize((160,120)).save(r/'缩放.jpg',quality=80)
    tid=e.start_scan(dict(roots=[str(r)],excludes=[],images=True),False)
    assert e.task(tid)['status']=='complete'
    assert len(e.similar(tid,16)['pairs'])==1

def test_manual_review_survives_restart_and_cannot_isolate(env):
    from PIL import Image,ImageDraw
    e,r=env
    im=Image.new('RGB',(180,160),'white')
    ImageDraw.Draw(im).ellipse((10,10,160,120),fill='green')
    im.save(r/'图.png')
    im.resize((90,80)).save(r/'小图.jpg',quality=85)
    tid=e.start_scan(dict(roots=[str(r)],excludes=[],images=True),False)
    pair=e.similar(tid,24)['pairs'][0]
    a,b=pair['a']['id'],pair['b']['id']
    assert pair['decision']==''
    assert e.review(tid,b,a,'similar')=={'decision':'similar'}
    e=Engine(e.data_dir)
    assert e.similar(tid,24)['pairs'][0]['decision']=='similar'
    e.review(tid,a,b,'different')
    assert e.similar(tid,24)['pairs'][0]['decision']=='different'
    report=e.export_csv(tid).decode('utf-8-sig')
    assert '扫描概况' in report and '人工标注' in report and '不同' in report
    with pytest.raises(ValueError):e.review(tid,a,b,'delete')
    with pytest.raises(ValueError):e.plan(tid,[dict(keeper=a,targets=[b])])
    e.review(tid,b,a,'')
    assert not e.rows('SELECT * FROM image_reviews')
    assert len(list(r.iterdir()))==2 and not e.rows('SELECT * FROM operations')

def test_atomic_preflight_catches_late_same_metadata_change(env):
    e,r=env
    for name in ('a','b','c'):(r/name).write_bytes(b'12345')
    tid,gs=scan(e,r)
    a,b,c=gs[0]['files']
    p=e.plan(tid,[dict(keeper=a['id'],targets=[b['id'],c['id']])])
    last=Path(c['path']);st=last.stat()
    last.write_bytes(b'1234!')
    os.utime(last,ns=(st.st_atime_ns,st.st_mtime_ns))
    assert signature(last.stat())=={k:c[k] for k in signature(st)}
    assert all(not x['ok'] for x in e.run_plan(p['id']))
    assert all(Path(f['path']).is_file() for f in (a,b,c))
    assert not e.rows('SELECT * FROM quarantine')
    assert e.one("SELECT * FROM operations WHERE state='failed'")['file_id']==c['id']
    with pytest.raises(ValueError):e.run_plan(p['id'])
    assert len(e.rows("SELECT * FROM operations WHERE state='failed'"))==2

def test_emoji_long_path_move_restore(env):
    e,r=env
    for i in range(4):
        r=r/(('课设资料📂'*10)+str(i))
        io_path(r).mkdir()
    assert len(str(r).encode('utf-16-le'))//2>260
    io_path(r/'🍊原件📖.txt').write_bytes(b'123')
    io_path(r/'🍒副本🍂.txt').write_bytes(b'123')
    tid,gs=scan(e,r)
    p,a,b=plan_one(e,tid,gs)
    assert e.run_plan(p['id'])[0]['ok']
    e.restore_or_purge(b['id'],'restore','📗完整恢复🔖.txt')
    assert io_path(r/'📗完整恢复🔖.txt').read_bytes()==io_path(a['path']).read_bytes()

def test_invalid_path_or_excluded_root(env):
    e,r=env
    with pytest.raises(ValueError):e.validate_roots([''],[])
    with pytest.raises(ValueError):e.validate_roots([str(r)],[str(r)])
    with pytest.raises(ValueError):e.validate_roots([str(r)],[str(r/'不存在')])
    q=r/'.Fingerprint-Quarantine'
    q.mkdir()
    (q/'unknown').write_bytes(b'abcd')
    with pytest.raises(ValueError):e.validate_roots([str(q)],[])
    tid,gs=scan(e,r)
    assert not gs and e.task(tid)['stats']['found']==0

def test_replaced_quarantine_copy_kept_even_if_identical(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    assert legacy_move(e,r,tid,b)
    q=Path(e.one('SELECT * FROM quarantine')['path'])
    backup=q.with_name('backup')
    q.rename(backup)
    shutil.copy2(backup,q)
    with pytest.raises(ValueError):e.restore_or_purge(b['id'],'restore')
    with pytest.raises(ValueError):e.restore_or_purge(b['id'],'purge',confirm='彻底删除')
    assert q.exists() and backup.exists()

def test_cancel_during_last_verification_is_not_file_error(env,monkeypatch):
    e,r=env;seed(r)
    import app.engine as engine
    def cancel(*args):
        next(iter(e.jobs.values())).set()
        raise InterruptedError('扫描已取消')
    monkeypatch.setattr(engine,'equal',cancel)
    tid=e.start_scan(dict(roots=[str(r)],excludes=[],images=False),False)
    assert e.task(tid)['status']=='cancelled'
    assert not e.rows('SELECT * FROM errors') and not e.groups(tid)

def test_csv_formula_safe(env):
    e,r=env;(r/'=危险.csv').write_bytes(b'one');(r/'副本.csv').write_bytes(b'one')
    tid,gs=scan(e,r);data=e.export_csv(tid)
    assert data.startswith(b'\xef\xbb\xbf') and 'SHA-256' in data.decode('utf-8-sig')
    assert '\\=危险.csv' in data.decode('utf-8-sig') if os.name=='nt' else True

def test_http_session_and_origin(tmp_path):
    from fastapi.testclient import TestClient
    from app.server import create_app
    api=create_app(tmp_path/'data',tmp_path/'web','secret')
    with TestClient(api) as c:
        assert c.get('/api/scans').status_code==401
        assert c.post('/api/bootstrap',json={'token':'wrong'}).status_code==403
        assert c.post('/api/bootstrap',json={'token':'secret'}).status_code==200
        assert c.get('/api/scans').status_code==200
        assert c.post('/api/exit',json={}).status_code==403
        assert c.get('/api/scans',headers={'Origin':'https://evil.example'}).status_code==403
        assert c.post('/api/exit',json={},headers={'X-Session':'secret'}).status_code==200

def test_symlink_or_junction_rejected(env):
    import subprocess
    e,r=env;outside=r.parent/'outside';outside.mkdir();(outside/'real').write_bytes(b'abc')
    link=r/'链接目录'
    if os.name=='nt':
        subprocess.run(['cmd','/c','mklink','/J',str(link),str(outside)],capture_output=True,check=True)
    else:link.symlink_to(outside,target_is_directory=True)
    try:
        with pytest.raises(ValueError):e.validate_roots([str(link)],[])
        tid,gs=scan(e,r);assert gs==[] and e.task(tid)['stats']['found']==0
    finally:
        if os.name=='nt':os.rmdir(link)
        else:link.unlink()

def test_expired_plan_and_invalid_keeper(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    with e.connection() as c:c.execute('UPDATE plans SET expires=0 WHERE id=?',(p['id'],))
    with pytest.raises(ValueError):e.run_plan(p['id'])
    with pytest.raises(ValueError):e.plan(tid,[{'targets':[b['id']]}])
    assert Path(a['path']).exists() and Path(b['path']).exists()

def test_one_worker_and_restart_invalidates_plan(env):
    e,r=env;seed(r);tid,gs=scan(e,r);p,a,b=plan_one(e,tid,gs)
    e.work_lock.acquire()
    try:
        with pytest.raises(ValueError):e.start_scan(dict(roots=[str(r)],excludes=[]),False)
        with pytest.raises(ValueError):e.run_plan(p['id'])
    finally:e.work_lock.release()
    restarted=Engine(e.data_dir)
    with pytest.raises(ValueError):restarted.run_plan(p['id'])

def test_desktop_export_non_overwrite(env,monkeypatch):
    from app.desktop import DesktopBridge
    e,r=env;bridge=DesktopBridge(e);target=r/'报告.csv'
    monkeypatch.setattr(bridge,'_dialog',lambda *a,**kw:(str(target),))
    result=bridge.export_report()
    assert result['path']==str(target) and target.read_bytes().startswith(b'\xef\xbb\xbf')
    target.write_bytes(b'keep existing report')
    assert 'error' in bridge.export_report() and target.read_bytes()==b'keep existing report'

def test_desktop_export_cancel_and_extension(env,monkeypatch):
    from app.desktop import DesktopBridge
    e,r=env;bridge=DesktopBridge(e)
    monkeypatch.setattr(bridge,'_dialog',lambda *a,**kw:None)
    assert bridge.export_report()['cancelled']
    monkeypatch.setattr(bridge,'_dialog',lambda *a,**kw:(str(r/'报告.exe'),))
    assert 'error' in bridge.export_report() and not (r/'报告.exe').exists()

def test_legacy_db_snapshot_and_migration(tmp_path):
    import sqlite3
    directory=tmp_path/'旧数据'
    directory.mkdir()
    db=directory/'records.sqlite3'
    c=sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE quarantine(id TEXT PRIMARY KEY,task TEXT,original TEXT,path TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT);
        INSERT INTO quarantine VALUES('a','t','原文件','隔离路径','指纹',1024,'restored','昨天','今天');
    """)
    c.close()
    e=Engine(directory)
    backups=list(directory.glob('records-before-2.0-*.sqlite3'))
    assert len(backups)==1 and e.one('SELECT * FROM quarantine')['original']=='原文件'
    assert 'restored_path' in e.one('SELECT * FROM quarantine')
    c=sqlite3.connect(backups[0])
    assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert len(c.execute('PRAGMA table_info(quarantine)').fetchall())==9
    assert c.execute('SELECT original FROM quarantine').fetchone()[0]=='原文件'
    c.close()
    Engine(directory)
    assert len(list(directory.glob('records-before-2.0-*.sqlite3')))==1

def test_preferences_and_confirmation_guards(tmp_path):
    from fastapi.testclient import TestClient
    from app.server import create_app
    def client():
        return TestClient(create_app(tmp_path/'db',tmp_path/'web','secret'))
    headers={'X-Session':'secret'}
    with client() as c:
        assert c.post('/api/bootstrap',json={'token':'secret'}).status_code==200
        assert c.post('/api/display',json={'scale':125,'motion':False},headers=headers).status_code==200
        assert c.post('/api/plans/none/execute',json={},headers=headers).status_code==400
        assert c.post('/api/bin/none/purge',json={'confirm':'彻底删除'},headers=headers).status_code==400
        assert c.post('/api/history/clear',json={},headers=headers).status_code==400
        assert c.post('/api/history/clear',json={'confirm':'清空全部记录'},headers=headers).status_code==200
        assert c.post('/api/scans/none/review',json={'decision':'other'},headers=headers).status_code==400
    with client() as c:
        assert c.post('/api/bootstrap',json={'token':'secret'}).status_code==200
        assert c.get('/api/session').json()['display']=={'scale':125,'motion':False,'mode':'auto','theme':'ocean','sound':True,'fireworks':True}
