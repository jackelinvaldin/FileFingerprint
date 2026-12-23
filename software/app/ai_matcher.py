"""Vectorized features and the offline, supervised image-pair classification head.

The shared encoder is frozen. The population centre, feature scaling, two dense
layers and decision threshold are estimated offline by tools/train_matcher.py.
"""
import hashlib
import io
from functools import lru_cache
from pathlib import Path
import sys

import numpy as np

MODEL_FILE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))/'models'/'pair-v1.npz'
MODEL_SHA = 'fa98a44fc687eb069139aebd76916a84bd8b0772fe737de871b2f722715107a9'
INPUTS = 10
WIDTH = 16
# Lower bound on neural similarity before computing the pair descriptors.
PREFILTER = .50


def crop_hash(image):
    """Packed 64-bit hashes at two scales for moderate and heavy cropping."""
    import imagehash
    w, h = image.size
    hashes=[]
    for percent in (10, 20):
        dx, dy = w*percent//100, h*percent//100
        with image.crop((dx,dy,max(dx+1,w*(100-percent)//100),max(dy+1,h*(100-percent)//100))) as middle:
            hashes.append(str(imagehash.phash(middle)))
    return ''.join(hashes)


def unpack(hashes):
    return np.array([(int(x[:16], 16), int(x[16:], 16)) for x in hashes], dtype=np.uint64)


def attributes(vectors, hashes, center, crops):
    """Precompute per-image values so no full embedding gather is needed per pair."""
    v = np.asarray(vectors, dtype=np.float32)
    h = np.asarray(hashes, dtype=np.uint64)
    dot = np.einsum('ij,j->i', v, center)
    den = np.sqrt(np.maximum(1 - 2 * dot + center @ center, 1e-8))
    mass = np.sum(v, axis=1) / np.sqrt(np.float32(v.shape[1]))
    peak = v.max(axis=1)
    # Transpose a block of 64 pHash bits (8 by 8 DCT coefficients).
    planes = np.unpackbits(h.astype('>u8').view('u1')).reshape(-1, 8, 8)
    ht = np.packbits(planes.transpose(0, 2, 1).copy()).view('>u8').astype('uint64')
    return dot, den, mass, peak, h, ht, np.asarray(crops, dtype=np.uint64)


def _distance(x):
    # Reflection negates odd DCT frequencies. Quantization around the pHash
    # median means this is only a similarity cue, never an exact equivalence.
    y = x ^ np.uint64(0x5555555555555555)
    flip = np.uint64(0x00ff00ff00ff00ff)
    return np.minimum(np.minimum(np.bitwise_count(x), np.bitwise_count(y)),
                      np.minimum(np.bitwise_count(x ^ flip), np.bitwise_count(y ^ flip)))


def inputs(a, i, j, cos, center):
    dot, den, mass, peak, h, ht, crops = a
    c = (cos - dot[i] - dot[j] + center @ center) / (den[i] * den[j])
    x = h[i] ^ h[j]
    ordinary = 1 - np.bitwise_count(x).astype('f') / 64
    aligned = 1 - np.minimum(_distance(x), _distance(h[i] ^ ht[j])).astype('f') / 64
    # The closer of the two possible directions: entire frame vs. middle
    # of the other frame. Reflection and 90-degree rotation are allowed.
    def distance(l, r):
        return np.minimum(_distance(crops[l] ^ h[r,None]), _distance(crops[l] ^ ht[r,None])).min(axis=1)
    cropped = 1 - np.minimum(distance(i, j), distance(j, i)).astype('f') / 64
    return np.column_stack((cos, np.clip(c, -1, 1), ordinary, aligned,
                            dot[i] + dot[j], mass[i] + mass[j], np.abs(mass[i] - mass[j]),
                            peak[i] + peak[j], np.abs(peak[i] - peak[j]), cropped)).astype('f')


def predict(model, x):
    # Keep small batches independent of the system's BLAS thread count.
    z = np.clip((x - model['mu']) / model['scale'], -6, 6)
    hidden = np.tanh(np.einsum('ij,jk->ik', z, model['w']) + model['b'])
    return np.einsum('ij,j->i', hidden, model['head']) + model['bias'][0]


def quality(logit):
    """Smoothed ranking points, not a probability or authorization to clean."""
    return 1 / (1 + np.exp(-np.clip(logit, -20, 20) / 3.5))


@lru_cache(1)
def load():
    shapes = {'center': (1280,), 'mu': (INPUTS,), 'scale': (INPUTS,), 'w': (INPUTS, WIDTH),
              'b': (WIDTH,), 'head': (WIDTH,), 'bias': (1,), 'cut': (1,)}
    try:
        raw = MODEL_FILE.read_bytes()
        if hashlib.sha256(raw).hexdigest() != MODEL_SHA:
            raise ValueError('模型校验失败')
        with np.load(io.BytesIO(raw), allow_pickle=False) as f:
            weights = {k: f[k] for k in shapes}
        for k, w in weights.items():
            if w.shape != shapes[k] or w.dtype != np.float32 or not np.isfinite(w).all():
                raise ValueError('模型参数损坏')
            w.flags.writeable = False
        if np.any(weights['scale'] <= 0):
            raise ValueError('无效标准差')
        return weights
    except Exception as exc:
        raise RuntimeError('无法加载本机 AI 模型，请重新安装文件指纹。常规扫描仍可使用。') from exc
