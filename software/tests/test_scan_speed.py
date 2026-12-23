"""Regression checks for the accelerated scanner using only pytest's scratch directory."""
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from itertools import combinations
import os
from pathlib import Path
import subprocess
import sys
from random import Random
from threading import Event
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app.engine as engine
from app.filesystem import CHUNK, digest, equal
from app.scan_io import scan_file


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / '样本'
    root.mkdir()
    return engine.Engine(tmp_path / '数据库'), root


def finished(e, tid):
    assert e.work_lock.acquire(timeout=15), 'background scan did not exit'
    e.work_lock.release()
    assert tid not in e.jobs and tid not in e.started
    result = e.task(tid)
    assert result['stats']['stage'] == result['status']
    return result


@pytest.mark.parametrize('same_digest', [False, True])
def test_parallel_groups_match_full_bytes(folder, monkeypatch, same_digest):
    e, root = folder
    expected = defaultdict(set)
    for i in range(128):
        n = (i % 40 if i < 120 else i) if not same_digest else (i % 6 if i < 127 else i)
        content = bytes([n]) * 13
        filename = f'样本{i:03}.bin'
        (root / filename).write_bytes(content)
        expected[content].add(filename)
    # A dummy fingerprint deliberately places unequal files in the same bucket.
    if same_digest:
        monkeypatch.setattr(engine, 'digest', lambda *args: 'test')
    tid = e.start_scan({'roots': [str(root)]}, False)
    groups = e.groups(tid)
    actual = {frozenset(f['name'] for f in g['files']) for g in groups}
    assert actual == {frozenset(names) for names in expected.values() if len(names) > 1}
    stats = finished(e, tid)['stats']
    assert stats['errors'] == 0
    assert stats['found'] == stats['hashed'] == stats['processed'] == 128
    assert stats['groups'] == len(actual)
    assert stats['removable'] == 13 * (128 - len(expected))


def test_chunk_boundaries_and_reused_buffers():
    data = b'x' * CHUNK + b'abc'
    assert digest(BytesIO(data)) == sha256(data).hexdigest()
    assert equal(BytesIO(data), BytesIO(data))
    assert not equal(BytesIO(data), BytesIO(data[:-1] + b'd'))
    assert not equal(BytesIO(data), BytesIO(data[:-1]))
    for tiny in (b'', b'1', b'hello'):
        assert equal(BytesIO(tiny), BytesIO(tiny))
        assert digest(BytesIO(tiny)) == sha256(tiny).hexdigest()


@pytest.mark.parametrize('stage,cancel', [('hash', True), ('verify', False),
                                          ('save', False), ('save', True)])
def test_clock_keeps_ticking_until_file_commit(folder, monkeypatch, stage, cancel):
    e, root = folder
    for i in range(112):
        (root / f'{i:03}').write_bytes(b'same')
    reached, release = Event(), Event()

    def gate():
        reached.set()
        assert release.wait(15), 'test did not release the scan'

    if stage == 'save':
        connection = e.connection

        @contextmanager
        def delay_file_commit():
            with connection() as c:
                yield c
                if c.in_transaction and any(p['stage'] == 'save' for p in e.progress.values()):
                    gate()

        monkeypatch.setattr(e, 'connection', delay_file_commit)
    elif stage == 'hash':
        def delay_hash(*args):
            gate()
            return digest(*args)
        monkeypatch.setattr(engine, 'digest', delay_hash)
    else:
        def delay_verify(*args):
            if next(iter(e.progress.values()))['processed'] >= 64 and not reached.is_set():
                gate()
            return equal(*args)
        monkeypatch.setattr(engine, 'equal', delay_verify)

    start = time.perf_counter()
    tid = e.start_scan({'roots': [str(root)]})
    try:
        assert reached.wait(15)
        first = e.task(tid)['stats']
        assert first['stage'] == stage
        if stage == 'verify':
            assert 64 <= first['processed'] < first['total'] == 112
        time.sleep(.08)
        later = e.tasks()[0]['stats']
        assert later['elapsed'] >= first['elapsed'] + .07
        if cancel:
            e.jobs[tid].set()
    finally:
        release.set()
    result = finished(e, tid)
    wall_time = time.perf_counter() - start
    elapsed = result['stats']['elapsed']
    assert later['elapsed'] <= elapsed <= wall_time + .002
    assert result['status'] == ('cancelled' if cancel else 'complete')
    assert len(e.groups(tid)) == (0 if cancel else 1)
    assert result['stats']['errors'] == 0
    assert engine.Engine(e.data_dir).task(tid)['stats']['elapsed'] == elapsed


def test_image_reuse_and_exact_group_exclusion(folder, monkeypatch):
    import imagehash
    from PIL import Image
    e, root = folder
    for i in range(72):
        Image.new('RGB', (48, 48), 'white').save(root / f'{i:03}.png')
    Image.new('RGB', (32, 32), 'white').save(root / 'other.png')
    phash = imagehash.phash
    calls = []

    def count(image):
        calls.append(image.size)
        return phash(image)

    monkeypatch.setattr(imagehash, 'phash', count)
    tid = e.start_scan({'roots': [str(root)], 'images': True}, False)
    assert len(calls) == 2
    result = e.similar(tid, 0)
    assert len(result['pairs']) == 72 and result['images'] == 73 and not result['truncated']
    assert all(p['b']['name'] == 'other.png' and p['distance'] == 0 for p in result['pairs'])
    with e.connection() as c:
        c.execute('UPDATE files SET grp=NULL')
    result = e.similar(tid, 0)
    assert len(result['pairs']) == 2000 and result['truncated']


@pytest.mark.parametrize('radius', [0, 1, 3, 6, 32])
def test_picture_index_matches_brute_force(radius):
    rows = [(value, {'id': i, 'grp': None if i % 4 == 0 else str(i % 3)})
            for i, value in enumerate([0, 1, 3, 2, 255, 2, 2, 3, 0, 255, 7, 9, 1, 1, 1, 33])]
    expected = {(a['id'], b['id'], (x ^ y).bit_count())
                for (x, a), (y, b) in combinations(rows, 2)
                if not (a['grp'] and a['grp'] == b['grp']) and (x ^ y).bit_count() <= radius}
    count, pairs, truncated = engine.picture_pairs(
        ((r['id'], r['grp'], f'{value:016x}') for value, r in rows), radius)
    got = [(min(a, b), max(a, b), d) for a, b, d in pairs]
    assert count == len(rows) and not truncated
    assert len(got) == len(expected)
    assert set(got) == expected


@pytest.mark.parametrize('radius', [0, 1, 6, 12, 32])
def test_large_picture_index_matches_brute_force(radius):
    rng = Random(2512)
    values = [rng.getrandbits(64) for _ in range(380)]
    values += [values[0], values[0], values[20] ^ 1, values[156] ^ 0x3f, values[80] ^ 0xfff]
    rows = [(i, 'copies' if i in (0, 380) else None, f'{value:016x}')
            for i, value in enumerate(values)]
    expected = [(i, j, (values[i] ^ values[j]).bit_count())
                for i, j in combinations(range(len(values)), 2)
                if (i, j) != (0, 380) and (values[i] ^ values[j]).bit_count() <= radius]
    count, pairs, truncated = engine.picture_pairs(rows, radius)
    result = {(min(a, b), max(a, b), d) for a, b, d in pairs}
    assert count == len(values)
    assert len(result) == len(pairs) == min(2000, len(expected))
    assert result <= set(expected)
    assert truncated == (len(expected) > 2000)


def test_picture_index_exactly_at_limit():
    rows = [(i, 'all', '0000000000000001') for i in range(2000)]
    rows.append((2000, None, '0000000000000002'))
    count, pairs, truncated = engine.picture_pairs(rows, 2)
    assert count == 2001 and not truncated and len(pairs) == 2000
    assert all(a == i and b == 2000 and d == 2 for i, (a, b, d) in enumerate(pairs))


def test_scan_handle_rejects_swapped_parent(tmp_path):
    outer = tmp_path / '外部'
    outer.mkdir()
    (outer / 'file').write_bytes(b'external')
    link = tmp_path / 'junction'
    if os.name == 'nt':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(outer)],
                       capture_output=True, check=True)
    else:
        link.symlink_to(outer, target_is_directory=True)
    try:
        with pytest.raises((ValueError, OSError)):
            with scan_file(str(link / 'file')):
                pytest.fail('read through a junction')
    finally:
        if os.name == 'nt':
            os.rmdir(link)
        else:
            link.unlink()


@pytest.mark.skipif(os.name != 'nt', reason='Windows sharing semantics')
def test_scan_handle_refuses_writers(tmp_path):
    path = tmp_path / 'file'
    path.write_bytes(b'original')
    with path.open('r+b'), pytest.raises(OSError):
        with scan_file(str(path)):
            pytest.fail('read a file opened by a writer')
    with scan_file(str(path)), pytest.raises(OSError):
        with path.open('r+b'):
            pytest.fail('writers must not change a file being checked')

