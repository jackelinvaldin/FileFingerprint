"""Local, optional visual recommendations. These scores never identify exact copies.

API
---
* candidates(vectors, phashes, *, crops, cancel, progress, limit, min_cosine)
  takes a row of float32 activations per representative (a read-only memmap
  works) and its 64-bit pHash as hex or int. Returns ([(i, j, feature)], capped).
  Independent scans include each accessible picture. A legacy 2.7 reanalysis
  chooses a representative of each byte-verified duplicate group.
  progress(done_pairs, total_pairs) is monotone. Cancellation raises InterruptedError.
* pair_features(v1, v2, ph1, ph2) produces the same JSON list for an individual
  pair. It is symmetric. [0] is cosine, [1] is 1 - Hamming distance / 64. The
  next 32 values sketch the pair's visual content. New comparisons append
  the trained head's output, preserving the representation of older lessons.
* Learner([(feature, 'similar' or 'different'), ...]) rebuilds local preferences
  from the current, non-revoked decisions. base(feature) and score(feature) are
  ranking points in [0, 100], not probabilities. Only score uses the decisions.
"""

from functools import lru_cache
from math import isfinite

DEFAULT_MIN_COSINE = 0.78
FEATURE_DIM = 34
_BLOCK = 768
_VISION_WEIGHT = 0.85


def _hash(value):
    number = int(value, 16) if isinstance(value, str) else int(value)
    if not 0 <= number < 1 << 64:
        raise ValueError('图片指纹超出 64 位范围')
    return number


@lru_cache(maxsize=2)
def _projection(width):
    # Fixed signed projection keeps a small, repeatable content descriptor.
    # Its seed is part of the persisted feature format.
    import numpy as np
    rng = np.random.Generator(np.random.PCG64(27901))
    return rng.choice(np.array([-1., 1.], dtype=np.float32), (width, FEATURE_DIM - 2))


def _normalize(rows):
    import numpy as np
    norms = np.sqrt(np.einsum('ij,ij->i', rows, rows))
    if not np.isfinite(norms).all() or (norms <= 1e-8).any():
        raise ValueError('无效的图片特征向量')
    return rows / norms[:, None]


def _describe(left, right, cos, ph):
    import numpy as np
    # Project only the retained candidates; do not persist either raw embedding.
    mean = _normalize(left) + _normalize(right)
    sketch = mean @ _projection(mean.shape[1])
    norms = np.sqrt(np.einsum('ij,ij->i', sketch, sketch))
    sketch /= np.maximum(norms, 1e-8)[:, None]
    return np.column_stack((np.clip(cos, -1, 1), ph, sketch)).tolist()


def pair_features(v1, v2, ph1, ph2, *, crops=None):
    import numpy as np
    rows = np.asarray([v1, v2], dtype=np.float32)
    if rows.ndim != 2:
        raise ValueError('图片特征维度不匹配')
    normalized = _normalize(rows)
    left, right = normalized
    h = [_hash(ph1), _hash(ph2)]
    ph = 1 - (h[0] ^ h[1]).bit_count() / 64
    cosine = np.array([left @ right])
    feature = _describe(rows[:1], rows[1:], cosine, [ph])[0]
    if rows.shape[1] == 1280:
        from . import ai_matcher as net
        model = net.load()
        middle = net.unpack(crops) if crops is not None else np.repeat(np.asarray(h, dtype=np.uint64)[:, None], 2, axis=1)
        attrs = net.attributes(normalized, h, model['center'], middle)
        x = net.inputs(attrs, [0], [1], cosine, model['center'])
        feature.append(float(net.quality(net.predict(model, x))[0]))
    return feature


def _quality(cosine, structure):
    return _VISION_WEIGHT * cosine + (1 - _VISION_WEIGHT) * structure


def _retain(scores, limit):
    """Indices of the best scores, keeping earlier results on a tie."""
    import numpy as np
    cut = np.partition(scores, -limit)[-limit]
    higher = np.flatnonzero(scores > cut)
    tied = np.flatnonzero(scores == cut)[:limit - len(higher)]
    return np.concatenate((higher, tied))


def candidates(vectors, phashes, *, crops=None, cancel=None, progress=None,
               limit=2000, min_cosine=None):
    """Search all tiles. An explicit cosine cutoff selects the legacy baseline."""
    import numpy as np

    def check():
        if cancel is not None and cancel():
            raise InterruptedError('已取消 AI 识别')

    check()
    if ((min_cosine is not None and not 0 <= min_cosine <= 1)
            or not isinstance(limit, int) or limit <= 0):
        raise ValueError('请检查视觉相似度和候选数量')
    n = len(vectors)
    if n != len(phashes):
        raise ValueError('图片与指纹数量不符')
    total = n * (n - 1) // 2
    if progress:
        progress(0, total)
    if not total:
        return [], False
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2:
        raise ValueError('请提供二维图片特征矩阵')
    trained = min_cosine is None and matrix.shape[1] == 1280
    if trained:
        from . import ai_matcher as net
        model = net.load()
        min_cosine = net.PREFILTER
    elif min_cosine is None:
        min_cosine = DEFAULT_MIN_COSINE
    hashes = np.fromiter(map(_hash, phashes), dtype=np.uint64, count=n)
    norms = np.empty(n, np.float32)
    for i in range(0, n, _BLOCK):
        check()
        rows = matrix[i:i + _BLOCK]
        norms[i:i + len(rows)] = np.sqrt(np.einsum('ij,ij->i', rows, rows))
    if not np.isfinite(norms).all() or (norms <= 1e-8).any():
        raise ValueError('无效的图片特征向量')

    if trained:
        if crops is not None and len(crops) != n:
            raise ValueError('图片与局部指纹数量不符')
        middle = np.column_stack([hashes,hashes]) if crops is None else net.unpack(crops)
        chunks = []
        for i in range(0, n, _BLOCK):
            check()
            end = i + _BLOCK
            rows = matrix[i:end] / norms[i:end, None]
            chunks.append(net.attributes(rows, hashes[i:end], model['center'], middle[i:end]))
        attrs = tuple(np.concatenate(column) for column in zip(*chunks))
        del chunks
    # Store only row numbers and the two ranking signals. No N-by-N index,
    # database queries or Python loops per image pair.
    best = None
    truncated = False
    done = 0
    for i in range(0, n, _BLOCK):
        left = matrix[i:i + _BLOCK]
        for j in range(i, n, _BLOCK):
            check()
            right = matrix[j:j + _BLOCK]
            cosine = left @ right.T
            cosine /= norms[i:i + len(left), None]
            cosine /= norms[None, j:j + len(right)]
            # Roundoff for two identical float32 unit vectors can put them
            # a few ULPs below 1. Never drop those at the strictest setting.
            mask = cosine >= min_cosine - 1e-6
            if i == j:
                mask = np.triu(mask, 1)
                done += len(left) * (len(left) - 1) // 2
            else:
                done += cosine.size
            rr, cc = np.nonzero(mask)
            for offset in range(0, len(rr), 32768):
                check()
                kr = rr[offset:offset+32768]
                kc = cc[offset:offset+32768]
                semantic = cosine[kr, kc].clip(0, 1)
                r, c = kr+i, kc+j
                if trained:
                    x = net.inputs(attrs, r, c, semantic, model['center'])
                    logits = net.predict(model, x)
                    take = logits >= model['cut'][0]
                    if not take.any():
                        continue
                    r, c, semantic = r[take], c[take], semantic[take]
                    structure = x[take, 2]
                    quality = net.quality(logits[take])
                else:
                    structure = 1 - np.bitwise_count(hashes[r] ^ hashes[c]).astype(np.float32) / 64
                    quality = _quality(semantic, structure)
                batch = (r, c, semantic, structure, quality)
                if best is not None:
                    batch = tuple(np.concatenate((x, y)) for x, y in zip(best, batch))
                if len(batch[0]) > limit:
                    truncated = True
                    keep = _retain(batch[-1], limit)
                    batch = tuple(values[keep] for values in batch)
                best = batch
            if progress:
                progress(done, total)
    check()
    if best is None:
        return [], False
    r, c, semantic, structure, quality = best
    order = np.lexsort((c, r, -quality))
    result = []
    for i in range(0, len(order), 256):
        check()
        k = order[i:i + 256]
        features = _describe(matrix[r[k]], matrix[c[k]], semantic[k], structure[k])
        if trained:
            for feature, value in zip(features, quality[k]):
                feature.append(float(value))
        result.extend(zip(r[k].tolist(), c[k].tolist(), features))
    check()
    return result, truncated


def _basis(feature):
    """Nonnegative, unit-length kernel map for a pair.

    Overlapping Gaussian bins represent visual and pHash similarity. The signed
    sketch is split into positive/negative channels to increase the influence
    of examples with related visual content. A small shared channel allows
    transfer to other subjects with similar types of edits.
    """
    import numpy as np
    f = np.asarray(feature, dtype=float)
    if (f.shape not in ((FEATURE_DIM,), (FEATURE_DIM+1,)) or not np.isfinite(f).all()
            or np.max(np.abs(f)) > 1.00001 or f[1] < 0):
        raise ValueError('学习样本的图片特征无效')
    f = f[:FEATURE_DIM]
    visual = np.exp(-.5 * ((f[0] - np.arange(4, 11) / 10) / .08) ** 2)
    structure = np.exp(-.5 * ((f[1] - np.arange(9) / 8) / .105) ** 2)
    signed = np.concatenate((f[2:], -f[2:]))
    content = np.maximum(0, signed) ** 2
    content /= max(np.linalg.norm(content), 1e-8)
    context = np.append(content, .35)
    x = np.einsum('i,j,k->ijk', visual, structure, context).ravel()
    return x / np.linalg.norm(x)


class Learner:
    """Online regularized kernel regression of the user's signed decisions.

    The two sufficient statistics are the sums of positive and negative feature
    maps. Their dot products with a new feature map equal the respective sums of
    kernel similarities to all training examples. Two neutral pseudo-examples
    shrink the estimate for sparse feedback. Memory and scoring costs are fixed.
    """
    def __init__(self, samples=()):
        self._weights = None
        for feature, decision in samples:
            self.add(feature, decision)

    def add(self, feature, decision):
        import numpy as np
        if decision not in ('similar', 'different'):
            raise ValueError('请选择相似或不同')
        x = _basis(feature)
        if self._weights is None:
            self._weights = np.zeros((2, len(x)), dtype=float)
        self._weights[int(decision == 'different')] += x

    @staticmethod
    def base(feature):
        value = float(feature[-1] if len(feature) == FEATURE_DIM + 1
                      else _quality(feature[0], feature[1]))
        if not isfinite(value):
            raise ValueError('图片相似度无效')
        return round(min(100., max(0., 100 * value)), 2)

    def score(self, feature):
        base = self.base(feature)
        if self._weights is None:
            return base
        positive, negative = self._weights @ _basis(feature)
        delta = 15 * (positive - negative) / (2 + positive + negative)
        # Avoid collapsing all the strongest positive results into a 100 tie.
        room = 100 - base if delta > 0 else base
        return round(float(base + delta * room / (15 + room)), 2)
