"""Exercise the desktop's paged views using only generated files and a fresh database."""
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.server import create_app


@pytest.fixture
def fixture():
    # Windows AppData is intentionally excluded from scanning.
    base = ROOT / '.qa'
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix='results-') as directory:
        root = Path(directory) / '资料'
        root.mkdir()
        api = create_app(root.parent / 'db', root.parent / 'web', 'local-test')
        with TestClient(api) as client:
            assert client.get('/api/scans/invalid/progress').status_code == 401
            client.post('/api/bootstrap', json={'token': 'local-test'})
            client.headers.update({'X-Session': 'local-test'})
            yield client, api.state.engine, root


def scan(engine, root):
    tid = engine.start_scan(dict(roots=[str(root)], images=False), False)
    assert engine.task(tid)['status'] == 'complete'
    return f'/api/scans/{tid}'


def test_progress_clock_runs_while_worker_is_blocked_and_stops_at_completion(fixture, monkeypatch):
    client, engine, root = fixture
    for name in ('a', 'b'):
        (root / name).write_bytes(b'duplicate')
    release = threading.Event()
    finished = threading.Event()
    original_scan = engine._scan

    def delayed_scan(*args):
        try:
            release.wait(timeout=10)
            original_scan(*args)
        finally:
            finished.set()

    def no_snapshot(*args):
        pytest.fail('Progress and paged requests must not load the full result snapshot')

    monkeypatch.setattr(engine, '_scan', delayed_scan)
    monkeypatch.setattr(engine, 'groups', no_snapshot)
    tid = engine.start_scan(dict(roots=[str(root)], images=False))
    base = f'/api/scans/{tid}'
    try:
        first = client.get(base + '/progress').json()
        assert first['id'] == tid and first['status'] == 'running'
        assert client.get(base + '/results').status_code == 400
        release.wait(timeout=.03)
        second = client.get(base + '/progress').json()
        assert second['stats']['elapsed'] > first['stats']['elapsed']
    finally:
        release.set()
        assert finished.wait(timeout=10)
    final = client.get(base + '/progress?wait=true').json()
    assert final['status'] == 'complete' and final['stats']['groups'] == 1
    assert not {'groups', 'errors'} & final.keys()
    assert final['stats']['elapsed'] >= second['stats']['elapsed']
    assert client.get(base + '/results').json()['total'] == 1
    assert client.get(base + '/progress').json() == final


def test_group_pages_sort_and_totals_match_all_duplicates(fixture):
    client, engine, root = fixture
    expected = []
    for i, prefix in enumerate('Z苹果B桃树X夏日问候A沙丘'):
        size, count = 17 - i, 2 + i % 4
        expected.append((prefix, size, count))
        for j in range(count):
            (root / f'{prefix}{j}.txt').write_bytes(bytes([i]) * size)
    (root / 'unique').write_bytes(b'singleton')
    base = scan(engine, root)
    orders = {
        'size': lambda g: (-(g[2] - 1) * g[1], -g[1]),
        'count': lambda g: (-g[2], -g[1]),
        'name': lambda g: g[0].casefold().encode('gb18030'),
    }
    for order, key in orders.items():
        pages = [client.get(base + '/results', params={'page': n, 'sort': order}).json()
                 for n in range(1, 4)]
        assert [len(p['groups']) for p in pages] == [12, len(expected) - 12, 0]
        for n, page in enumerate(pages, 1):
            assert page['page'] == n and page['limit'] == 12
            assert page['total'] == len(expected)
            assert page['redundant'] == sum(count - 1 for _, _, count in expected)
            assert page['removable'] == sum((count - 1) * size for _, size, count in expected)
        groups = [g for p in pages for g in p['groups']]
        assert len({g['id'] for g in groups}) == len(expected)
        assert [(g['files'][0]['name'][0], g['size'], g['count']) for g in groups] == sorted(expected, key=key)
        assert all(g['live'] == g['count'] == len(g['files']) for g in groups)
    empty = client.get(base + '/results?q=unique').json()
    assert empty['groups'] == [] and empty['total'] == empty['removable'] == empty['redundant'] == 0


def test_unloaded_members_are_searchable_and_available(fixture):
    client, engine, root = fixture
    for i in range(53):
        (root / f'copy{i:02d}.txt').write_bytes(b'abc')
    (root / 'last%_Copy.txt').write_bytes(b'abc')
    for name in ('lastXYCopy.txt', 'other.txt'):
        (root / name).write_bytes(b'other')
    base = scan(engine, root)
    page = client.get(base + '/results', params={'q': '  LAST%_copy '}).json()
    assert page['total'] == 1 and page['redundant'] == 53 and page['removable'] == 159
    group, = page['groups']
    assert group['count'] == group['live'] == 54 and len(group['files']) == 50
    suffix = '/groups/' + group['id']
    assert group['files'][0]['name'] == 'last%_Copy.txt'
    tail = client.get(base + suffix + '/members',params={'offset':50,'q':'LAST%_copy'}).json()
    assert len(tail) == 4 and tail[-1]['name'] == 'copy52.txt'
    assert client.get(base + suffix + '/members?offset=54').json() == []
    ids = client.get(base + suffix + '/available').json()
    assert len(set(ids)) == 54
    assert set(ids) == {f['id'] for f in group['files'] + tail}
    assert ids[-1] == group['files'][0]['id']
    assert ids[:50] == [f['id'] for f in client.get(base + suffix + '/members').json()]
    other = scan(engine, root)
    assert client.get(other + suffix + '/members').json() == []
    assert client.get(other + suffix + '/available').json() == []


def test_cached_group_and_gallery_refresh_after_private_bin_restore(fixture):
    client, engine, root = fixture
    Image.new('RGB', (12, 8), 'blue').save(root / '00.PNG')
    payload = (root / '00.PNG').read_bytes()
    for n in range(1, 52):
        (root / f'{n:02d}.PNG').write_bytes(payload)
    Image.new('RGB', (16, 8), 'red').save(root / 'single.jpg')
    (root / 'ignored.txt').write_bytes(b'hello')
    base = scan(engine, root)
    photos = client.get(base + '/photos').json()
    assert len(photos) == 53
    assert client.get(base + '/gallery').json() == dict(total=53, files=photos[:48])
    assert client.get(base + '/gallery?offset=48&limit=3').json() == dict(total=53, files=photos[48:51])
    assert client.get(base + '/gallery?q=SINGLE').json() == dict(total=1, files=photos[-1:])
    group, = client.get(base + '/results').json()['groups']
    uri = base + '/groups/' + group['id']
    keeper, *_, target = client.get(uri + '/available').json()
    assert target == photos[51]['id']

    def check_state(state, usable):
        updated, = client.get(base + '/results').json()['groups']
        assert updated['count'] == 52 and updated['live'] == 51 + usable
        assert (target in client.get(uri + '/available').json()) == usable
        last, = client.get(uri + '/members?offset=51').json()
        assert last['id'] == target and last['availability'] == state
        gallery = client.get(base + '/gallery?limit=100').json()
        assert gallery['total'] == 52 + usable
        assert (target in {f['id'] for f in gallery['files']}) == usable

    # A case-only rename also changes the recorded path used for cleanup checks.
    for rename in (None, '51.png'):
        plan = engine.plan(base.split('/')[-1], [dict(keeper=keeper, targets=[target])])
        assert engine.run_plan(plan['id'])[0]['ok']
        check_state('isolated', False)
        item, = engine.quarantine()
        restored = client.post(f'/api/bin/{target}/restore', json={'path': item['path'], 'rename': rename})
        assert restored.json()['ok']
        check_state('renamed' if rename else 'restored', rename is None)


def test_errors_are_scoped_and_clearing_history_invalidates_views(fixture):
    client, engine, root = fixture
    for name in ('a', 'b'):
        (root / name).write_bytes(b'duplicate')
    base = scan(engine, root)
    other = scan(engine, root)
    with engine.connection() as db:
        db.executemany('INSERT INTO errors(task,path,message) VALUES(?,?,?)',
                       [(base.split('/')[-1], str(n), 'error') for n in range(505)])
    assert len(client.get(base + '/errors').json()) == 500
    assert client.get(other + '/errors').json() == []
    group, = client.get(base + '/results').json()['groups']
    assert client.post('/api/history/clear', json={'confirm': '清空全部记录'}).json()['ok']
    assert client.get(base + '/progress').status_code == 400
    assert client.get(base + '/results').status_code == 400
    assert client.get(base + '/errors').json() == []
    assert client.get(base + '/gallery').json() == dict(total=0, files=[])
    assert client.get(base + '/groups/' + group['id'] + '/members').json() == []


def test_paged_parameter_validation(fixture):
    client, _, _ = fixture
    for endpoint in ('results?page=0', 'results?sort=bad', 'results?q=' + 'a' * 2049,
                     'groups/g/members?offset=-1', 'gallery?offset=-1', 'gallery?limit=0',
                     f'groups/g/members?offset={2**64}', f'gallery?offset={2**64}',
                     'gallery?limit=101', 'gallery?q=' + 'a' * 2049):
        assert client.get('/api/scans/t/' + endpoint).status_code == 422
