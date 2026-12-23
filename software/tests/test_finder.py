"""Quick-find tests run only on newly generated data, even in all-drive mode."""
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import finder
from app.server import create_app


@pytest.fixture
def fixture(monkeypatch):
    # The default Windows temp directory is in AppData, intentionally protected.
    base = ROOT / '.qa'
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix='finder-') as directory:
        root = Path(directory)
        (root / '用户文件').mkdir()
        fake_drives = [root]
        selected = []
        monkeypatch.setattr(finder, 'fixed_drives', lambda: fake_drives)
        monkeypatch.setattr(finder, '_select_in_explorer', selected.append)
        app = create_app(root / 'db', root / 'web', 'local-test')
        with TestClient(app) as c:
            assert c.get('/api/finder').status_code == 401
            c.post('/api/bootstrap', json={'token': 'local-test'})
            assert c.post('/api/finder/start', json={'all': True}).status_code == 403
            c.headers.update({'X-Session': 'local-test'})
            yield c, app.state.finder, root / '用户文件', selected
        assert app.state.finder.search()['status'] == 'idle'


def run(c, mgr, roots=None):
    req = {'roots': list(map(str, roots))} if roots else {'all': True}
    start = c.post('/api/finder/start', json=req)
    assert start.status_code == 200, start.text
    mgr.job.thread.join(timeout=5)
    result = c.get('/api/finder').json()
    assert result['id'] == start.json()['id']
    assert result['status'] == 'complete', result
    assert not result['current']
    return result


def test_display_persistence_legacy_settings_and_demo_removed(fixture):
    c, mgr, root, _ = fixture
    assert c.post('/api/demo', json={}).status_code == 404
    assert not (root.parent / 'FileFingerprintSamples').exists()
    with c.app.state.engine.connection() as db:
        db.execute('INSERT OR REPLACE INTO preferences VALUES (?,?)',
                   ('display', '{"scale":112,"motion":false}'))
    settings = c.get('/api/session').json()['display']
    assert settings == dict(scale=112, motion=False, mode='auto', theme='ocean', sound=True,fireworks=True)
    for theme in ('ocean', 'jade', 'rose', 'amber', 'slate', 'aurora', 'lagoon', 'sunset'):
        settings.update(theme=theme, sound=False,fireworks=False)
        assert c.post('/api/display', json=settings).json() == settings
    for mode in ('light', 'dark'):
        settings.update(mode=mode)
        assert c.post('/api/display', json=settings).json() == settings
    assert c.post('/api/display', json={'theme': 'unsupported'}).status_code == 422
    assert c.post('/api/display', json={'mode': 'unsupported'}).status_code == 422
    app = create_app(root.parent / 'db', root.parent / 'web', 'local-test')
    with TestClient(app) as second:
        second.post('/api/bootstrap', json={'token': 'local-test'})
        assert second.get('/api/session').json()['display'] == settings


def test_explicit_scope_and_exclusions(fixture):
    c, mgr, root, _ = fixture
    assert c.get('/api/finder').json()['status'] == 'idle'
    for bad in ({}, {'all': False}, {'roots': []}, {'all': True, 'roots': [str(root)]},
                {'roots': [str(root.parent / 'db')]}, {'roots': ['relative']}):
        assert c.post('/api/finder/start', json=bad).status_code == 400
    assert c.post('/api/finder/start', json={'all': 'true'}).status_code == 422
    assert c.get('/api/finder?limit=201').status_code == 422
    assert c.get('/api/finder?page=0').status_code == 422
    (root / 'hello').write_bytes(b'data')
    (root.parent / 'other.txt').touch()
    for name in ['AppData', 'Windows', 'System Volume Information', 'Program Files',
                 '.filefingerprint-bin', '.fingerprint-quarantine', '$RECYCLE.BIN']:
        directory = root / name
        directory.mkdir()
        (directory / 'skip').touch()
        assert c.post('/api/finder/start', json={'roots': [str(directory)]}).status_code == 400
    found = run(c, mgr)
    assert found['all'] and found['skipped'] == 8
    assert {f['name'] for f in found['files']} == {'hello', 'other.txt'}
    assert found['total'] == found['matched'] == 2
    assert c.get('/api/scans').json() == []
    assert c.get('/api/bin').json() == []
    assert c.get('/api/operations').json() == []


def test_filters_nonduplicates_pages_and_reveal(fixture):
    c, mgr, root, selected = fixture
    docs = root / '文档和图片'
    docs.mkdir()
    (docs / 'Quarterly Report.txt').write_bytes(b'abc')
    (docs / '照片.bmp').write_bytes(b'def')
    (docs / 'notes').touch()
    (root / 'quarterly.txt').touch()
    for n in range(117):
        (root / f'文件 {n}.CSV').write_bytes(b'x' * n)
    first = run(c, mgr, [docs, root, docs])
    assert first['roots'] == [str(root)] and not first['all']
    assert first['total'] == 121 and len(first['files']) == 50
    assert len({f['id'] for f in first['files']}) == 50
    def query(**params):
        return c.get('/api/finder', params=params).json()
    page1 = query(q='文件 ', extensions=' .csv', page=1, limit=100)
    page2 = query(q='文件 ', extensions=' .csv', page=2, limit=100)
    assert page1['matched'] == page2['matched'] == 117
    assert len({r['path'] for r in page1['files'] + page2['files']}) == 117
    assert query(q='QUARTERLY')['matched'] == 2
    assert query(q='文档和图片', extensions='txt，.BMP')['matched'] == 2
    file, = query(q='文档和图片/Q', extensions='TXT')['files']
    assert file['name'] == 'Quarterly Report.txt' and file['size'] == 3
    assert int(file['mtime']) == Path(file['path']).stat().st_mtime_ns
    uri = f"/api/finder/files/{file['id']}/reveal"
    assert c.post(uri, json={}).json()['ok']
    assert selected == [docs / file['name']]
    assert c.post('/api/finder/files/invalid/reveal', json={'path': str(root)}).status_code == 400
    (docs / file['name']).write_bytes(b'updated')
    assert c.post(uri, json={}).status_code == 400
    run(c, mgr, [root])
    assert c.post(uri, json={}).status_code == 400
    assert len(selected) == 1
    assert c.post('/api/finder/clear', json={}).json()['ok']
    assert query()['total'] == 0


def test_finder_preview_invalidated_on_history_clear(fixture):
    c, mgr, root, _ = fixture
    path = root / '照片.jpg'
    Image.new('RGB', (360, 160), 'blue').save(path)
    contents = path.read_bytes()
    row, = run(c, mgr, [root])['files']
    uri = f"/api/finder/files/{row['id']}/image"
    assert c.get(uri).headers['content-type'] == 'image/jpeg'
    assert c.get(uri + '?size=large').headers['X-Image-Width'] == '360'
    assert c.get(uri + '?size=original').status_code == 400
    assert c.post('/api/history/clear', json={}).status_code == 400
    assert c.get(uri).status_code == 200
    assert c.post('/api/history/clear', json={'confirm': '清空全部记录'}).status_code == 200
    assert c.get(uri).status_code == 409
    assert path.read_bytes() == contents
    assert not c.get('/api/finder').json()['files']


def test_live_updates_concurrent_scan_and_cancel(fixture, monkeypatch):
    c, mgr, root, _ = fixture
    child = root / '子目录'
    child.mkdir()
    (root / 'one.txt').write_bytes(b'x')
    (child / 'two.txt').write_bytes(b'y')
    waiting = threading.Event()
    release = threading.Event()
    original = finder.safe_path
    def wait_for_next(path, **kw):
        if path == child:
            waiting.set()
            release.wait(timeout=5)
        return original(path, **kw)
    monkeypatch.setattr(finder, 'safe_path', wait_for_next)
    for cancel in (True, False):
        release.clear()
        waiting.clear()
        job = mgr.start([str(root)])
        try:
            assert waiting.wait(timeout=3)
            view = c.get('/api/finder?q=.txt').json()
            assert view['status'] == 'running' and view['matched'] == 1
            assert view['current'] in {str(root), str(child)}
            assert c.post('/api/finder/start', json={'all': True}).status_code == 400
            assert c.app.state.engine.start_scan(dict(roots=[str(root)]), False)
            assert not c.post('/api/finder/wrong/cancel', json={}).json()['ok']
            if cancel:
                assert c.post(f'/api/finder/{job.id}/cancel', json={}).json()['ok']
        finally:
            release.set()
        job.thread.join(timeout=3)
        final = c.get('/api/finder?q=.txt').json()
        assert final['status'] == ('cancelled' if cancel else 'complete')
        assert final['matched'] == (1 if cancel else 2)
        assert final['matched'] == final['total']
