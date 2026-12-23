"""Image preview uses only fresh, temporary scanner fixtures."""
import io
import json
import os
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import preview
from app.engine import Engine


@pytest.fixture
def sample(tmp_path):
    root = tmp_path / '图片样本'
    root.mkdir()
    with Image.new('RGBA', (640, 480), (50, 90, 120, 64)) as pic:
        pic.save(root / '透明图.png')
        with pic.convert('RGB') as rgb:
            exif = Image.Exif()
            exif[274] = 6  # Portrait orientation.
            exif[270] = 'private test note'
            rgb.save(root / '纵向.jpg', exif=exif)
            for fmt in ('GIF', 'BMP', 'TIFF', 'WEBP'):
                rgb.save(root / ('图.' + fmt.lower()), fmt)
    (root / '损坏.jpg').write_bytes(b'broken jpeg')
    (root / '文本.txt').write_bytes((root / '透明图.png').read_bytes())
    (root / '纵向副本.jpg').write_bytes((root / '纵向.jpg').read_bytes())
    e = Engine(tmp_path / 'db')
    tid = e.start_scan({'roots': [str(root)], 'images': False, 'strategy': 'full'}, False)
    files = {r['name']: r['id'] for r in e.rows('SELECT id,name FROM files')}
    assert not e.rows('SELECT id FROM files WHERE phash IS NOT NULL')
    return e, tid, root, files


def test_thumbnail_and_orientation_without_phash(sample):
    engine, _, _, files = sample
    for size, width in [('thumb', 144), ('gallery', 480), ('compare', 640), ('large', 640)]:
        r = preview.image_response(engine, files['透明图.png'], size)
        assert r.status_code == 200 and r.media_type == 'image/png'
        with Image.open(io.BytesIO(r.body)) as im:
            assert im.size == (width, width * 3 // 4)
            assert im.getpixel((0, 0))[-1] == 64
    r = preview.image_response(engine, files['纵向.jpg'])
    assert r.status_code == 200 and r.media_type == 'image/jpeg'
    with Image.open(io.BytesIO(r.body)) as im:
        assert im.size == (480, 640) and not im.getexif()
        assert r.headers['x-image-width'] == '480'
        assert r.headers['x-image-height'] == '640'
    for suffix in ('gif', 'bmp', 'tiff', 'webp'):
        r = preview.image_response(engine, files['图.' + suffix], 'large')
        assert r.status_code == 200, r.body[:120]


def test_preview_rejects_unavailable_and_unsafe(sample, monkeypatch):
    engine, tid, root, files = sample
    image = files['透明图.png']
    assert preview.image_response(engine, image, 'original').status_code == 400
    assert preview.image_response(engine, str(root / '透明图.png')).status_code == 404
    assert preview.image_response(engine, files['文本.txt']).status_code == 415
    bad = preview.image_response(engine, files['损坏.jpg'])
    assert bad.status_code == 415 and '损坏' in json.loads(bad.body)['detail']
    with monkeypatch.context() as mp:
        mp.setattr(preview, '_MAX_PIXELS', 200)
        assert preview.image_response(engine, image).status_code == 413
    engine.log_op('batch', tid, image, 'recycle', root / '透明图.png', '', '', 0, 'complete')
    assert preview.image_response(engine, image).status_code == 404
    with engine.connection() as db:
        db.execute("UPDATE tasks SET status='cancelled' WHERE id=?", (tid,))
    assert preview.image_response(engine, files['纵向.jpg']).status_code == 404


def test_preview_rejects_content_change_and_missing_file(sample):
    engine, _, root, files = sample
    path = root / '图.bmp'
    sig = path.stat()
    with path.open('r+b') as stream:
        stream.seek(-24, io.SEEK_END)
        stream.write(b'changed')
    os.utime(path, ns=(sig.st_atime_ns, sig.st_mtime_ns))
    assert preview.image_response(engine, files[path.name], 'large').status_code == 409
    path.rename(root / '已移动.bmp')
    assert preview.image_response(engine, files['图.bmp'], 'thumb').status_code == 409


@pytest.fixture
def private_bin(sample):
    engine, tid, root, files = sample
    # Only run on the version that supports the application's own bin.
    assert callable(getattr(engine, 'bin_source', None))
    qid = files['纵向副本.jpg']
    plan = engine.plan(tid, [
        {'keeper': files['纵向.jpg'], 'targets': [qid]},
        {'keeper': files['透明图.png'], 'targets': [files['文本.txt']]},
    ])
    engine.run_plan(plan['id'])
    entry = engine.one('SELECT * FROM quarantine WHERE id=?', (qid,))
    stored = Path(entry['path'])
    assert stored.parent == root / '.filefingerprint-bin' and stored.is_file()
    return engine, tid, root, files, qid, stored


def test_private_bin_previews_survive_clear_history(private_bin):
    engine, tid, root, files, qid, stored = private_bin
    assert preview.image_response(engine, qid).status_code == 404
    assert preview.bin_image_response(engine, str(stored)).status_code == 404
    assert preview.bin_image_response(engine, files['纵向.jpg']).status_code == 404
    assert preview.bin_image_response(engine, files['文本.txt']).status_code == 415
    assert preview.bin_image_response(engine, qid, 'raw').status_code == 400
    for size, dimensions in [('thumb', (108, 144)), ('large', (480, 640))]:
        if size == 'large':
            engine.clear_history()
            assert not engine.task(tid)
        result = preview.bin_image_response(engine, qid, size)
        assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
        assert b'private test note' not in result.body
        with Image.open(io.BytesIO(result.body)) as image:
            assert image.size == dimensions and not image.getexif()
        assert not (root / '纵向副本.jpg').exists()
    engine.restore_or_purge(qid, 'restore', expected_path=str(stored))
    assert preview.bin_image_response(engine, qid).status_code == 404
    assert (root / '纵向副本.jpg').read_bytes() == (root / '纵向.jpg').read_bytes()


def test_private_bin_rejects_changed_content_even_for_thumbnails(private_bin):
    engine, _, _, _, qid, stored = private_bin
    original = stored.stat()
    data = stored.read_bytes().replace(b'private test note', b'changed test note')
    stored.write_bytes(data)
    os.utime(stored, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert stored.stat().st_size == original.st_size
    assert preview.bin_image_response(engine, qid, 'thumb').status_code == 409


def test_private_bin_rejects_invalid_metadata_and_unresolved_actions(private_bin):
    engine, tid, root, _, qid, stored = private_bin
    oid = engine.log_op('batch', tid, qid, 'restore', stored, '', '', 0, 'review')
    assert preview.bin_image_response(engine, qid).status_code == 404
    engine.finish_op(oid, 'failed')
    # Even the original file with the right identity is invalid outside the bin.
    outside = root / '其他位置.jpg'
    stored.rename(outside)
    with engine.connection() as db:
        db.execute('UPDATE quarantine SET path=? WHERE id=?', (str(outside), qid))
    assert preview.bin_image_response(engine, qid).status_code == 409
