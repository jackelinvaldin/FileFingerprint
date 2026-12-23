"""Train and evaluate the local Siamese comparison head with deterministic splits.

python tools/train_matcher.py <prepared-directory> [--evaluate]
Use --evaluate only after freezing pair-v1.npz. All input archives and manifests
are created by prepare_pairs.py. No training or data acquisition runs on startup.
"""
import hashlib
import json
import os
from pathlib import Path
import sys

os.environ['OPENBLAS_NUM_THREADS'] = '1'
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import ai_matcher as net
from prepare_pairs import EDITS, SPLIT

SEED = 280131
K = len(EDITS)


def read(folder, split):
    with np.load(folder/(split+'.npz'), allow_pickle=False) as f:
        crops = f["crops"].reshape(-1, 2)
        x, h = f['vectors'].reshape(-1, 1280), f['hashes'].ravel()
    return x / np.linalg.norm(x, axis=1)[:, None], h, crops


def build(v, h, crops, center, rng=None):
    """All same-source pairs. Mine different-source nearest neighbours in train.
    Validation and test consider all pairs, without training-time subsampling.
    """
    a = net.attributes(v, h, center, crops)
    n = len(v)
    rows, cols, features = [], [], []
    for start in range(0, n, 128):
        end = min(start+128, n)
        cosine = np.clip(v[start:end] @ v.T, -1, 1)
        i = np.arange(start, end)[:, None]
        j = np.arange(n)[None, :]
        same = (i//K == j//K)
        if rng is not None:
            # Directed mining followed by unordered-pair deduplication.
            near = np.argpartition(np.where(same, -2, cosine), -10, axis=1)[:, -10:]
            rand = rng.integers(0, n, (len(i), 4))
            mask = same.copy()
            mask[i-start, near] = True
            mask[i-start, rand] = True
            # Include hard negatives under DCT symmetries as well.
            for p in (a[4], a[5]):
                dist = net._distance(a[4][i] ^ p[j])
                match = np.argpartition(np.where(same, 65, dist), 2, axis=1)[:, :2]
                mask[i-start, match] = True
            mask &= i != j
        else:
            mask = (i < j) & (same | (cosine >= net.PREFILTER-1.e-6))
        r, c = np.nonzero(mask)
        sim = cosine[r, c]
        r += start
        rows.append(np.minimum(r, c))
        cols.append(np.maximum(r, c))
        features.append(net.inputs(a, r, c, sim, center))
    i, j, x = np.concatenate(rows), np.concatenate(cols), np.vstack(features)
    keep = np.unique(i*n+j, return_index=True)[1]
    return x[keep], i[keep], j[keep]


def fit(x, y, center, rng):
    """Two fully connected layers trained from random initialization with Adam."""
    mu, scale = x.mean(0, dtype='d').astype('f'), x.std(0, dtype='d').astype('f')
    z = np.clip((x-mu)/scale, -6, 6)
    w = rng.normal(0, .25, (net.INPUTS, net.WIDTH)).astype('f')
    b = np.zeros(net.WIDTH, 'f')
    head = rng.normal(0, .2, net.WIDTH).astype('f')
    bias = np.zeros(1, 'f')
    params = [w, b, head, bias]
    m, v = [[np.zeros_like(q) for q in params] for _ in range(2)]
    step = 0
    for epoch in range(48):
        order = rng.permutation(len(y))
        for start in range(0, len(y), 768):
            k = order[start:start+768]
            hidden = np.tanh(z[k] @ w + b)
            logits = hidden @ head + bias
            d = (1/(1+np.exp(-logits))-y[k])/len(k)
            dh = d[:, None] * head * (1-hidden**2)
            grad = [z[k].T @ dh + 2.e-5*w, dh.sum(0), hidden.T @ d + 2.e-5*head, d.sum()]
            step += 1
            lr = (.006 if epoch < 28 else .002) * np.sqrt(1-.999**step)/(1-.9**step)
            for param, g, u, t in zip(params, grad, m, v):
                u *= .9
                u += .1*g
                t *= .999
                t += .001*g*g
                param -= lr*u/(np.sqrt(t)+1.e-8)
        if epoch in (0, 9, 24, 47):
            logit = np.tanh(z @ w + b) @ head + bias
            loss = np.logaddexp(0, logit*(1-2*y)).mean()
            print('epoch', epoch+1, 'cross entropy', float(loss), flush=True)
    return dict(center=center, mu=mu, scale=scale, w=w, b=b, head=head, bias=bias)


def counts(mask, i, j, n):
    same = i//K == j//K
    originals = (i%K == 0) & same
    npos = n*K*(K-1)//2
    nneg = n*(n-1)*K*K//2
    tp, fp = int(np.count_nonzero(same & mask)), int(np.count_nonzero(~same & mask))
    return dict(original_edits=int(np.count_nonzero(originals & mask)), original_total=n*(K-1),
                edits={e: int(np.count_nonzero(originals & mask & (j%K == k))) for k, e in enumerate(EDITS) if k},
                true_positive=tp, positives=npos, false_positive=fp, negatives=nneg,
                recall=tp/npos, precision=tp/max(1, tp+fp))


def test(folder, split, model):
    vectors, hashes, crops = read(folder, split)
    x, i, j = build(vectors, hashes, crops, model['center'])
    n = len(vectors)//K
    valid = x[:, 0] >= net.PREFILTER-1.e-6
    scores = net.predict(model, x)
    if split == 'validation':
        # Optimize F0.5 on validation to emphasize precision when recommending.
        same = (i//K == j//K)
        order = np.argsort(-scores[valid])
        tp = np.cumsum(same[valid][order])
        fp = np.arange(1, len(tp)+1)-tp
        f = 1.25*tp/(tp+fp+.25*np.count_nonzero(same))
        values = scores[valid][order]
        cut = values[np.argmax(np.where(values != np.r_[values[1:], -np.inf], f, 0))]
        model['cut'] = np.array([cut], 'f')
    return dict(originals=n, cut=float(model['cut'][0]),
                previous=counts(x[:, 0] >= .78-1.e-6, i, j, n),
                trained=counts(valid & (scores >= model['cut'][0]), i, j, n))


def main(folder, evaluate):
    out = folder/'pair-v1.npz'
    manifest = json.loads((folder/'manifest.json').read_text())
    all_keys = set()
    for split, count in SPLIT:
        keys = {sha for _, sha in manifest[split]}
        assert len(keys)==count*15 and not (keys & all_keys)
        all_keys |= keys
    if evaluate:
        with np.load(out, allow_pickle=False) as params:
            results = {key:test(folder, key, dict(params)) for key in ('test', 'confirmation')}
        dest = 'held-out.json'
    else:
        rng = np.random.default_rng(SEED)
        vectors, hashes, crops = read(folder, 'train')
        center = vectors[::K].mean(0)
        x, r, c = build(vectors, hashes, crops, center, rng)
        y = (r//K == c//K).astype('f')
        results = dict(seed=SEED, epochs=48, originals=len(vectors)//K, pairs=len(y),
                       positive=int(y.sum()), negative=int(len(y)-y.sum()))
        print(results, flush=True)
        params = fit(x, y, center, rng)
        results['validation'] = test(folder, 'validation', params)
        np.savez(out, **params)
        dest = 'training.json'
    results['sha256'] = hashlib.sha256(out.read_bytes()).hexdigest()
    print(results, flush=True)
    (folder/dest).write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main(Path(sys.argv[1]), '--evaluate' in sys.argv)
