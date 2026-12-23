"""Prepare reproducible public-image splits for the offline pair classifier.

Place the two archives below in one working directory, then run
python tools/prepare_pairs.py <directory>. Training is never run by the app.
"""
import concurrent.futures as cf
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image, ImageOps, ImageEnhance

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ai_vision import describe, ready
from app.ai_matcher import crop_hash, unpack

SOURCES = {
    'flowers.tgz': ('https://storage.googleapis.com/download.tensorflow.org/example_images/flower_photos.tgz',
                    '4c54ace7911aaffe13a365c34f650e71dd5bf1be0a58b464e5a7183e3e595d9c'),
    'natural.tgz': ('https://s3.amazonaws.com/fast-ai-imageclas/imagenette2-160.tgz',
                    '64d0c4859f35a461889e0147755a999a48b49bf38a7e0f9bd27003f10db02fe5'),
}
EDITS = ['original', 'crop', 'mirror', 'jpg', 'tone', 'rotate90', 'grayscale']
SPLIT = (('train', 90), ('validation', 15), ('test', 20), ('confirmation', 18))


def sources(directory):
    # Keep the smallest fixed-seed hashes per class. Never extract archive paths.
    pool = {}
    for name, (_, sha) in SOURCES.items():
        archive = directory / name
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != sha:
                raise ValueError('Invalid public archive hash: ' + name)
        with tarfile.open(archive, mode='r|gz') as tf:
            for member in tf:
                if (not member.isfile() or member.size > 5000000 or '/val/' in member.name
                        or '/._' in member.name or not member.name.lower().endswith(('.jpg', '.jpeg'))):
                    continue
                key = hashlib.sha256(('fp-28/' + member.name).encode()).hexdigest()
                album = pool.setdefault(member.name.rsplit('/', 2)[-2], {})
                if len(album) >= 160 and key > max(album):
                    continue
                album[key] = (member.name, tf.extractfile(member).read())
                if len(album) > 160:
                    del album[max(album)]
    assert len(pool) == 15
    seen, phashes = set(), set()
    out = {s: [] for s, _ in SPLIT}
    for label, group in sorted(pool.items()):
        source = iter(sorted(group.items()))
        for split, count in SPLIT[:-1]:
            for _ in range(count):
                while True:
                    key, (name, raw) = next(source)
                    sha = hashlib.sha256(raw).hexdigest()
                    with Image.open(io.BytesIO(raw)) as im:
                        ph = int(str(imagehash.phash(ImageOps.exif_transpose(im))), 16)
                    if sha not in seen and all((ph ^ h).bit_count() > 5 for h in phashes):
                        break
                seen.add(sha)
                phashes.add(ph)
                out[split].append((key, name, sha, raw))
        group['_next'] = list(source)
    # Keep the previously frozen splits unchanged. Reserve additional unseen
    # sources for a single final confirmation after development.
    for _, group in sorted(pool.items()):
        for key, (name, raw) in group['_next']:
            sha = hashlib.sha256(raw).hexdigest()
            with Image.open(io.BytesIO(raw)) as im:
                ph = int(str(imagehash.phash(ImageOps.exif_transpose(im))), 16)
            if sha not in seen and all((ph ^ h).bit_count() > 5 for h in phashes):
                seen.add(sha)
                phashes.add(ph)
                out['confirmation'].append((key, name, sha, raw))
                if len(out['confirmation']) % SPLIT[-1][1]==0:
                    break
    assert len(out['confirmation']) == len(pool)*SPLIT[-1][1]
    return out


def edits(im, rng):
    yield im
    w, h = im.size
    size = rng.uniform(.70, .90)
    left, top = rng.uniform(.2, .8, 2) * (1 - size)
    yield im.crop((round(w*left), round(h*top), round(w*(left+size)), round(h*(top+size))))
    yield ImageOps.mirror(im)
    buf = io.BytesIO()
    smaller = im.resize((w//2, h//2), Image.Resampling.LANCZOS)
    smaller.save(buf, 'JPEG', quality=int(rng.integers(45, 80)))
    yield Image.open(buf).convert('RGB')
    alpha = rng.uniform(.70, 1.30, 3).astype(np.float32)
    yield Image.fromarray(np.clip(np.asarray(im) * alpha, 0, 255).astype('uint8'))
    yield im.transpose(Image.Transpose.ROTATE_90)
    yield ImageOps.grayscale(im).convert('RGB')


def features(row, crop_only=False):
    key, _, _, raw = row
    rng = np.random.default_rng(int(key[:16], 16))
    with Image.open(io.BytesIO(raw)) as img:
        im = ImageOps.exif_transpose(img).convert('RGB')
    vectors, hashes, crops = [], [], []
    for edit in edits(im, rng):
        if not crop_only:
            hashes.append(int(str(imagehash.phash(edit)), 16))
        edit.thumbnail((768, 768), Image.Resampling.LANCZOS)
        crops.append(crop_hash(edit))
        if not crop_only:
            vectors.append(describe(edit))
    return np.array(vectors), np.array(hashes, np.uint64), unpack(crops)


def main(directory):
    ready()
    crop_only = '--refresh-crops' in sys.argv
    splits = sources(directory)
    manifest = {s: [[name, sha] for _, name, sha, _ in rows] for s, rows in splits.items()}
    if crop_only:
        assert json.loads((directory/'manifest.json').read_text()) == manifest
    (directory/'manifest.json').write_text(json.dumps(manifest, indent=1), encoding='utf8')
    for split, rows in splits.items():
        print('Extracting', split, len(rows), 'sources', flush=True)
        data = []
        with cf.ThreadPoolExecutor(2) as pool:
            for index, record in enumerate(pool.map(lambda r: features(r, crop_only), rows), 1):
                data.append(record)
                if index % 100 == 0:
                    print(split, index, flush=True)
        vectors, hashes, crops = map(np.array, zip(*data))
        if crop_only:
            with np.load(directory/(split+'.npz'), allow_pickle=False) as previous:
                vectors, hashes = previous['vectors'], previous['hashes']
        np.savez(directory/(split+'.npz'), vectors=vectors, hashes=hashes, crops=crops)
        print(split, vectors.shape, flush=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
