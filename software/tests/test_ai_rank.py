"""Deterministic retrieval and local feedback, without network or user data."""

from itertools import combinations
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import ai_rank as rank


def test_additional_visual_result_without_a_hash_match():
    # The first two are close in visual space, but 64 hash bits apart.
    # The first and third share the same hash but unrelated content.
    vectors = [[1., 0.], [.8, .6], [0., 1.]]
    hashes = ['0000000000000000', 'ffffffffffffffff', 0]
    rows, cap = rank.candidates(vectors, hashes)
    assert not cap and len(rows) == 1
    a, b, f = rows[0]
    assert (a, b) == (0, 1) and f[:2] == pytest.approx([.8, 0])
    assert f == pytest.approx(rank.pair_features(*vectors[:2], *hashes[:2]), abs=1e-6)
    assert f == pytest.approx(rank.pair_features(vectors[1], vectors[0], hashes[1], hashes[0]), abs=1e-6)
    assert len(f) == rank.FEATURE_DIM
    assert json.loads(json.dumps(rows, allow_nan=False))[0][2] == f
    assert rank.candidates(vectors, hashes, min_cosine=.85) == ([], False)


@pytest.mark.parametrize('limit', [1, 37, 64, 2000])
def test_full_tiled_search_matches_brute_force(tmp_path, monkeypatch, limit):
    monkeypatch.setattr(rank, '_BLOCK', 15)
    n = 70
    rng = np.random.default_rng(124)
    v = rng.uniform(size=(n, 16))
    # Put a near-perfect match in the last block, and another across tiles.
    v[-1] = 2 * v[-2]
    v[-3] = v[0]
    h = list(map(int, rng.bit_generator.random_raw(n)))
    h[-1] = h[-2]
    h[-3] = h[0] ^ 1
    expected = []
    for i, j in combinations(range(n), 2):
        c = v[i] @ v[j] / (np.linalg.norm(v[i]) * np.linalg.norm(v[j]))
        if c >= .8:
            s = 1 - (h[i] ^ h[j]).bit_count() / 64
            expected.append((.85 * c + .15 * s, i, j))
    expected.sort(key=lambda t: (-t[0], *t[1:]))
    mapped = np.memmap(tmp_path / 'vectors', 'float32', mode='w+', shape=v.shape)
    mapped[:] = v
    mapped.flags.writeable = False
    progress = []
    try:
        rows, cap = rank.candidates(mapped, h, min_cosine=.8, limit=limit,
                                    progress=lambda i, n: progress.append((i, n)))
    finally:
        mapped._mmap.close()
    total = n * (n - 1) // 2
    assert progress[0] == (0, total) and progress[-1] == (total, total)
    assert all(b > a for a, b in zip(progress, progress[1:]))
    assert cap == (len(expected) > limit)
    assert {(i, j) for i, j, _ in rows} == {(i, j) for _, i, j in expected[:limit]}
    # The float32 production matrix may order ties within one ULP differently
    # from the independently calculated float64 dot products.
    quality = [.85 * f[0] + .15 * f[1] for _, _, f in rows]
    assert quality == pytest.approx([s for s, _, _ in expected[:limit]], abs=1e-6)
    for i, j, f in rows:
        assert f == pytest.approx(rank.pair_features(v[i], v[j], h[i], h[j]), abs=1e-6)


def test_ties_and_exact_boundary():
    vectors = [[2., 2.]] * 30
    hashes = [0] * 30
    all_rows, cap = rank.candidates(vectors, hashes, limit=435, min_cosine=1)
    assert len(all_rows) == 435 and not cap
    first, cap = rank.candidates(vectors, hashes, limit=13)
    assert cap and first == all_rows[:13]
    assert rank.candidates([], []) == ([], False)
    assert rank.candidates(vectors[:1], hashes[:1]) == ([], False)


def test_cancel_between_tiles(monkeypatch):
    monkeypatch.setattr(rank, '_BLOCK', 4)
    progress = []
    with pytest.raises(InterruptedError):
        rank.candidates([[1., 0.]] * 50, [0] * 50,
                        progress=lambda done, _: progress.append(done),
                        cancel=lambda: bool(progress and progress[-1]))
    assert progress == [0, 6]


def test_online_feedback_generalizes_and_rebuilds():
    e = np.eye(4)
    # Same cosine and hash distances, entirely different subjects. The test
    # pairs include unseen variants of two independently labelled examples.
    def feature(i, cos):
        return rank.pair_features(e[i], cos * e[i] + (1 - cos ** 2) ** .5 * e[i + 1], 0, 0xffff)

    a, b = feature(0, .9), feature(2, .9)
    new_a, new_b = feature(0, .89), feature(2, .89)
    m = rank.Learner()
    start = m.base(new_a)
    assert start == m.score(new_a) == m.score(new_b)
    m.add(a, 'similar')
    assert m.score(new_a) > m.score(new_b) >= start
    assert rank.Learner([(b, 'different')]).score(new_b) < start
    m.add(b, 'different')
    assert m.score(new_a) > start > m.score(new_b)
    # User undo is represented by omitting a lesson, including the last one.
    trained = rank.Learner([(b, 'different'), (a, 'similar')])
    assert m.score(new_a) == trained.score(new_a)
    assert m.score(new_b) == trained.score(new_b)
    assert rank.Learner([]).score(new_b) == start
    assert rank.Learner([(a, 'similar'), (a, 'different')]).score(new_a) == start
    for _ in range(100):
        m.add(a, 'similar')
    assert 0 <= m.score(new_a) <= min(100, start + 15)


@pytest.mark.parametrize('bad', [np.inf, np.nan, 0])
def test_bad_vectors_are_not_training_inputs(bad):
    with pytest.raises(ValueError):
        rank.candidates([[0, bad], [1, 0]], [1, 2])
    with pytest.raises(ValueError):
        rank.Learner([([bad], 'similar')])
    with pytest.raises(ValueError):
        rank.Learner([([.5] * rank.FEATURE_DIM, 'skip')])
