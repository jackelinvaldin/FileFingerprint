"""Integration checks use only generated data inside pytest's temporary folder."""
import os
import stat
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.engine import Engine
from app.filesystem import BIN_DIR, SKIP_DIRS, locked_file, rename_handle
from app.server import create_app


def batch(tmp_path, copies=2):
    api = create_app(tmp_path/'db', tmp_path/'web', 'test')
    e = api.state.engine
    root = tmp_path/'我的资料'
    root.mkdir()
    for n in range(copies):
        (root/f'样本{n}.txt').write_bytes(b'private test data')
    (root/'other').write_bytes(b'unrelated')
    tid = e.start_scan(dict(roots=[str(root)], images=False), False)
    a, *targets = e.groups(tid)[0]['files']
    p = e.plan(tid,[dict(keeper=a['id'],targets=[t['id'] for t in targets])])
    return api, e, root, tid, p, a, targets


def test_independent_storage_and_legacy_routes_removed(tmp_path, monkeypatch):
    api, e, root, tid, p, a, targets = batch(tmp_path,3)
    if os.name == 'nt':
        monkeypatch.setattr(os, 'startfile', lambda *a: pytest.fail('External file open'))
    with TestClient(api) as c:
        c.post('/api/bootstrap',json={'token':'test'})
        c.headers.update({'X-Session':'test'})
        assert c.post('/api/recycle/open',json={}).status_code==404
        assert c.get('/api/legacy').status_code==404
        assert c.get('/api/bin').json()==[]
        result=c.post('/api/plans/'+p['id']+'/execute',json={'confirm':'移到回收站'}).json()
        assert len(result)==2 and all(i['ok'] for i in result)
        entries=c.get('/api/bin').json()
        assert {q['original'] for q in entries}=={i['path'] for i in targets}
        assert all(q['state']=='isolated' for q in entries)
        for q in entries:
            path=Path(q['path'])
            assert path.parent==root/BIN_DIR
            assert path.suffix=='.bin' and path.read_bytes()==Path(a['path']).read_bytes()
            assert not Path(q['original']).exists()
            if os.name=='nt':
                assert path.parent.stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN
        tid2=e.start_scan(dict(roots=[str(root)], images=False),False)
        assert e.groups(tid2)==[] and e.task(tid2)['stats']['found']==2
        assert c.post('/api/history/clear',json={'confirm':'清空全部记录'}).json()['ok']
        assert c.get('/api/scans').json()==[] and c.get('/api/operations').json()==[]
        assert c.get('/api/scans/'+tid).status_code==400
        assert c.get('/api/scans/'+tid+'/photos').json()==[]
        assert c.get('/api/bin').json()==entries
        q=entries[0]
        uri='/api/bin/'+q['id']+'/restore'
        for payload in ({},{'path':'stale'},{'path':q['path'],'rename':'../outside'}):
            assert c.post(uri,json=payload).status_code==400
        Path(q['original']).write_bytes(b'new file')
        assert c.post(uri,json={'path':q['path']}).status_code==409
        restored=c.post(uri,json={'path':q['path'],'rename':'改名.txt'}).json()
        assert restored=={'ok':True,'path':str(root/'改名.txt')}
        assert Path(q['original']).read_bytes()==b'new file'
        assert (root/'改名.txt').read_bytes()==Path(a['path']).read_bytes()
        assert c.get('/api/operations').json()[0]['original']==q['original']
        q=entries[1]
        uri='/api/bin/'+q['id']+'/purge'
        assert c.post(uri,json={'confirm':'彻底删除'}).status_code==400
        assert c.post(uri,json={'path':q['path']}).status_code==400
        assert c.post(uri,json={'path':q['path'],'confirm':'彻底删除'}).json()=={'ok':True}
        assert not Path(q['path']).exists() and c.get('/api/bin').json()==[]
        assert not e.rows('SELECT * FROM bin_files') and not e.rows('SELECT * FROM bin_tasks')


def test_clear_history_survives_restarts_and_keeps_only_group_ids(tmp_path):
    api, e, root, tid, p, a, targets=batch(tmp_path,3)
    assert all(x['ok'] for x in e.run_plan(p['id']))
    before=e.quarantine()
    assert e.clear_history()['ok'] and e.clear_history()['ok']
    e=Engine(e.data_dir)
    assert e.quarantine()==before and e.task(tid) is None
    assert not e.operations() and not e.rows('SELECT * FROM files')
    assert len(e.rows('SELECT * FROM bin_files'))==3
    first,last=before
    Path(a['path']).rename(root/'moved')
    with pytest.raises(ValueError, match='可用副本'):
        e.restore_or_purge(last['id'],'purge',confirm='彻底删除')
    assert e.restore_or_purge(first['id'],'restore','改名保留.txt')['ok']
    assert e.clear_history()['ok']
    e=Engine(e.data_dir)
    assert e.restore_or_purge(last['id'],'purge',confirm='彻底删除')['ok']
    assert not e.quarantine() and not e.rows('SELECT * FROM bin_files')
    assert (root/'改名保留.txt').read_bytes()==(root/'moved').read_bytes()
    assert e.operations()[0]['kind']=='purge' and e.operations()[0]['original']==last['original']


def test_interrupted_restore_after_history_clear(tmp_path):
    api, e, root, tid, p, a, targets=batch(tmp_path)
    assert e.run_plan(p['id'])[0]['ok']
    q,=e.quarantine()
    e.clear_history()
    e.log_op('simulated',tid,q['id'],'restore',q['path'],q['original'],q['sha'],q['size'])
    with locked_file(q['path'],True) as f:
        rename_handle(f,q['path'],q['original'])
    e=Engine(e.data_dir)
    assert not e.quarantine() and e.operations()[0]['state']=='complete'
    assert not e.rows('SELECT * FROM bin_files') and not e.rows('SELECT * FROM bin_tasks')
    assert Path(q['original']).read_bytes()==Path(a['path']).read_bytes()


def test_reserved_folder_collision_never_hides_or_reuses_user_directory(tmp_path):
    api, e, root, tid, p, a, targets=batch(tmp_path)
    folder=root/BIN_DIR
    folder.mkdir()
    (folder/'other').write_bytes(b'untouched')
    before=folder.stat()
    assert not e.run_plan(p['id'])[0]['ok']
    assert Path(targets[0]['path']).exists() and not e.quarantine()
    assert list(folder.iterdir())==[folder/'other'] and (folder/'other').read_bytes()==b'untouched'
    if os.name=='nt':
        assert folder.stat().st_file_attributes==before.st_file_attributes


@pytest.mark.parametrize('name',sorted(SKIP_DIRS))
def test_protected_folders_are_excluded_recursively(tmp_path,name):
    e=Engine(tmp_path/'db')
    root=tmp_path/'test'
    protected=root/name.upper()/'nested'
    protected.mkdir(parents=True)
    (root/'visible').write_bytes(b'same')
    (protected/'second').write_bytes(b'same')
    tid=e.start_scan(dict(roots=[str(root)],images=False),False)
    assert not e.groups(tid) and e.task(tid)['stats']['found']==1
    with pytest.raises(ValueError,match='回收站'):
        e.start_scan(dict(roots=[str(protected)],images=False),False)
