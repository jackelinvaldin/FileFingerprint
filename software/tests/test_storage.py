"""Storage analysis on generated folders only. Moves stay inside the generated root."""
import os
import re
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.filesystem import BIN_DIR
from app.server import create_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def work(monkeypatch):
    # The default Windows temp directory is in AppData, which is view-only on purpose.
    base = ROOT / '.qa'
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix='storage-') as directory:
        top = Path(directory)
        root = top / '资料'
        for folder, name, size in [('视频', '答辩.mp4', 900_000), ('视频/旧', '旧录像.MKV', 300_000),
                                   ('文档', '论文.docx', 120_000), ('文档', '无扩展名', 50_000), ('', '安装.exe', 200_000)]:
            (root / folder).mkdir(parents=True, exist_ok=True)
            (root / folder / name).write_bytes(os.urandom(size))
        (root / '空').mkdir()
        selected = []
        monkeypatch.setattr(storage, '_select_in_explorer', selected.append)
        app = create_app(top / 'db', top / 'web', 'key')
        with TestClient(app) as c:
            assert c.get('/api/storage').status_code == 401
            c.post('/api/bootstrap', json={'token': 'key'})
            assert c.post('/api/storage/start', json={'all': True}).status_code == 403
            c.headers.update({'X-Session': 'key'})
            yield c, app, root, selected


def analyse(c, app, *roots):
    r = c.post('/api/storage/start', json={'roots': list(map(str, roots))})
    assert r.status_code == 200, r.text
    app.state.storage.job.thread.join(timeout=10)
    state = c.get('/api/storage').json()
    assert state['status'] == 'complete' and state['id'] == r.json()['id'], state
    return state


def moved(c, job, ids):
    r = c.post('/api/storage/move', json={'job': job, 'ids': ids, 'confirm': '移到回收站'})
    assert r.status_code == 200, r.text
    for _ in range(200):
        state = c.get('/api/storage/move').json()
        if state['status'] != 'running':
            return state
        time.sleep(.02)
    raise AssertionError('not finished')


def test_kinds_equal_the_interface():
    text = (ROOT / 'frontend/src/lib/fileTypes.js').read_text(encoding='utf-8')
    shown = {k: v.split() for k, v in re.findall(r"\['(\w+)','[^']+',\w+,'([^']+)'\]", text)}
    assert shown == {k: v.split() for k, v in storage.KINDS.items() if k in shown} and len(shown) == 6


def test_totals_folders_and_kinds(work):
    c, app, root, _ = work
    state = analyse(c, app, root)
    view = state['view']
    disk = sum(f.stat().st_size for f in root.rglob('*') if f.is_file())
    assert state['files'] == 5 and state['folders'] == 4 and state['percent'] == 100
    assert disk <= view['size'] <= disk + 5 * 65536      # allocated in whole clusters
    assert [i['name'] for i in view['items']] == ['视频', '安装.exe', '文档', '空']
    assert view['size'] == sum(i['size'] for i in view['items']) == sum(k['size'] for k in view['kinds'])
    assert {k['id']: k['files'] for k in view['kinds'] if k['files']} == {'doc': 1, 'video': 2, 'app': 1, 'other': 1}
    child = c.get('/api/storage', params={'node': view['items'][0]['node'], 'limit': 1}).json()['view']
    assert [x['name'] for x in child['crumbs']] == [str(root), '视频'] and child['path'] == str(root / '视频')
    assert child['count'] == 2 and len(child['items']) == 1
    assert child['rest'] + child['items'][0]['size'] == child['size'] == view['items'][0]['size']
    assert c.get('/api/storage', params={'node': 99}).status_code == 400


def test_several_folders_share_one_overview(work):
    c, app, root, _ = work
    state = analyse(c, app, root / '视频', root / '文档', root / '视频/旧')
    assert len(state['roots']) == 2 and state['folders'] == 1
    assert {i['name'] for i in state['view']['items']} == {str(root / '视频'), str(root / '文档')}


def test_links_and_hard_links_are_not_counted_twice(work):
    c, app, root, _ = work
    before = analyse(c, app, root)['view']['size']
    os.link(root / '视频/答辩.mp4', root / '硬链接.mp4')
    try:
        import _winapi
        _winapi.CreateJunction(str(root / '视频'), str(root / '联接'))
    except (ImportError, OSError):
        os.symlink(root / '视频', root / '联接')
    state = analyse(c, app, root)
    assert state['links'] == 1 and state['files'] == 6
    assert abs(state['view']['size'] - before) < 4096


def test_largest_files_filters_and_reveal(work):
    c, app, root, selected = work
    old = time.time() - 800 * 86400
    os.utime(root / '视频/旧/旧录像.MKV', (old, old))
    job = analyse(c, app, root)['id']
    get = lambda **k: c.get('/api/storage/files', params={'job': job, **k}).json()
    assert [f['name'] for f in get()['files']] == ['答辩.mp4', '旧录像.MKV', '安装.exe', '论文.docx', '无扩展名']
    assert [f['name'] for f in get(kind='video', days=365)['files']] == ['旧录像.MKV']
    folder = next(i for i in c.get('/api/storage').json()['view']['items'] if i['name'] == '文档')
    rows = get(node=folder['node'])
    assert rows['total'] == 2 and [f['state'] for f in rows['files']] == ['ready', 'ready']
    assert get(offset=1, limit=1)['files'][0]['name'] == '旧录像.MKV'
    assert c.get('/api/storage/files', params={'job': job, 'kind': 'x'}).status_code == 400
    assert c.get('/api/storage/files', params={'job': 'old'}).status_code == 400
    for item in (folder['id'], rows['files'][0]['id']):
        assert c.post('/api/storage/reveal', json={'job': job, 'id': item}).status_code == 200
    assert selected == [root / '文档', root / '文档/论文.docx']
    for bad in ('f999', 'd-1', 'x1', 'f', 'f²'):
        assert c.post('/api/storage/reveal', json={'job': job, 'id': bad}).status_code == 400


def test_move_restore_and_purge_without_a_second_copy(work):
    c, app, root, _ = work
    job = analyse(c, app, root)['id']
    files = c.get('/api/storage/files', params={'job': job}).json()['files']
    video, exe = files[0], files[2]
    content = Path(video['path']).read_bytes()
    assert c.post('/api/storage/move', json={'job': job, 'ids': [video['id']]}).status_code == 400
    state = moved(c, job, [video['id'], exe['id']])
    assert state['done'] == 2 and all(r['ok'] for r in state['results']), state
    assert state['bytes'] == state['total'] == 1_100_000
    assert not Path(video['path']).exists() and (root / BIN_DIR).is_dir()
    rows = {q['original']: q for q in c.get('/api/bin').json()}
    assert len(rows) == 2 and all(q['single'] for q in rows.values())
    assert [f['state'] for f in c.get('/api/storage/files', params={'job': job}).json()['files']][:3] == ['gone', 'ready', 'gone']
    # Clearing the history keeps both files recoverable.
    assert c.post('/api/history/clear', json={'confirm': '清空全部记录'}).status_code == 200
    assert c.get('/api/storage').json()['status'] == 'idle'
    q = rows[video['path']]
    assert c.post(f"/api/bin/{q['id']}/restore", json={'path': q['path']}).json()['path'] == video['path']
    assert Path(video['path']).read_bytes() == content
    q = rows[exe['path']]
    assert c.post(f"/api/bin/{q['id']}/purge", json={'path': q['path']}).status_code == 400
    assert c.post(f"/api/bin/{q['id']}/purge", json={'path': q['path'], 'confirm': '彻底删除'}).status_code == 200
    assert not Path(q['path']).exists() and not c.get('/api/bin').json()
    engine = app.state.engine
    assert not engine.rows('SELECT * FROM bin_files') and not engine.rows('SELECT * FROM bin_tasks')


def test_changed_linked_and_protected_files_stay(work, monkeypatch):
    c, app, root, _ = work
    os.link(root / '文档/论文.docx', root / '论文副本.docx')
    job = analyse(c, app, root)['id']
    files = {f['name']: f for f in c.get('/api/storage/files', params={'job': job}).json()['files']}
    assert files['论文.docx']['state'] == 'system'
    (root / '安装.exe').write_bytes(b'new')
    state = moved(c, job, [files['安装.exe']['id'], files['论文.docx']['id'], files['答辩.mp4']['id']])
    assert [r['ok'] for r in state['results']] == [False, False, True]
    assert (root / '安装.exe').read_bytes() == b'new' and (root / '文档/论文.docx').is_file()
    monkeypatch.setattr(app.state.storage, 'protected', (root / '视频',))
    r = c.post('/api/storage/move', json={'job': job, 'ids': [files['旧录像.MKV']['id']], 'confirm': '移到回收站'})
    assert r.status_code == 400 and '系统' in r.json()['detail']
    assert Path(files['旧录像.MKV']['path']).is_file() and not app.state.engine.work_lock.locked()


def test_interrupted_move_is_settled_at_the_next_start(work, monkeypatch):
    from app import engine as module
    c, app, root, _ = work
    engine, path = app.state.engine, root / '视频/答辩.mp4'

    def crash(handle, source, target):
        rename(handle, source, target)
        raise KeyboardInterrupt
    rename = module.rename_handle
    monkeypatch.setattr(module, 'rename_handle', crash)
    with pytest.raises(KeyboardInterrupt):
        engine.isolate_file('batch', str(path), path.stat().st_mtime_ns // 100 * 100, [str(root)])
    assert not path.exists() and not engine.quarantine()
    monkeypatch.undo()
    fresh = module.Engine(engine.data_dir)
    q, = fresh.quarantine()
    assert q['single'] and q['original'] == str(path)
    fresh.restore_or_purge(q['id'], 'restore')
    assert path.is_file()


def test_whole_device_uses_drive_capacity(work, monkeypatch):
    c, app, root, _ = work
    disks = [dict(path=str(root / n) , letter=n, label=n, fs='NTFS', removable=n == '空', total=10_000_000, free=6_000_000, used=4_000_000)
             for n in ('视频', '文档', '空')]
    monkeypatch.setattr(storage, 'drives', lambda: disks)
    assert len(c.get('/api/storage/drives').json()) == 3
    c.post('/api/storage/start', json={'all': True})
    app.state.storage.job.thread.join(timeout=10)
    state = c.get('/api/storage').json()
    assert state['all'] and len(state['roots']) == 2
    assert state['view']['volume'] == dict(total=20_000_000, free=12_000_000, used=8_000_000)
    assert c.post('/api/storage/start', json={'all': True, 'roots': [str(root)]}).status_code == 400
    assert c.post('/api/storage/start', json={}).status_code == 400


def test_stop_and_unreadable_folder(work, monkeypatch):
    c, app, root, _ = work
    real = storage.read_folder

    def slow(path, buffer):
        if path.endswith('文档'):
            raise PermissionError
        time.sleep(.2)
        return real(path, buffer)
    monkeypatch.setattr(storage, 'read_folder', slow)
    state = analyse(c, app, root)
    assert state['denied'] == 1
    assert next(i for i in state['view']['items'] if i['name'] == '文档')['denied']
    job = c.post('/api/storage/start', json={'roots': [str(root)]}).json()['id']
    assert c.post('/api/storage/start', json={'roots': [str(root)]}).status_code == 400
    assert c.post(f'/api/storage/{job}/cancel', json={}).json()['ok']
    app.state.storage.job.thread.join(timeout=10)
    assert c.get('/api/storage').json()['status'] == 'cancelled'
