"""Checks for the actual trained matcher shipped to the Windows client."""
from pathlib import Path
import sys
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import ai_matcher as net, ai_rank as rank


def test_trained_pair_scoring_and_legacy_lesson_compatibility():
    rng = np.random.default_rng(61)
    train = rng.exponential(size=(6, 1280)).astype('f')
    v = np.repeat(train / np.linalg.norm(train, axis=1)[:,None], 2, axis=0)
    h = np.repeat(rng.bit_generator.random_raw(6), 2)
    middle = [f'{q:016x}{q:016x}' for q in h]
    pairs, cap = rank.candidates(v, h, crops=middle)
    assert not cap and len(pairs) >= 6
    for i,j,f in pairs:
        m = rank.pair_features(v[j],v[i],h[j],h[i],crops=[middle[j],middle[i]])
        assert f == pytest.approx(m,abs=1e-5)
        assert rank.Learner.base(f)==round(100*f[-1],2)
        assert rank.Learner([(f[:-1], 'different')]).score(f) < rank.Learner.base(f)
        assert rank.Learner([(f, 'similar')]).score(f[:-1]) >= rank.Learner.base(f[:-1])
    small, cap = rank.candidates(v,h,crops=middle,limit=3)
    assert cap and len(small)==3
    assert [x[-1][-1] for x in small]==pytest.approx([x[-1][-1] for x in pairs[:3]])


def test_multiscale_crop_and_symmetric_inputs():
    from PIL import Image
    rng = np.random.default_rng(11)
    packed = net.crop_hash(Image.fromarray(rng.integers(0, 255, (201,303,3), dtype='u1')))
    assert len(packed)==32
    h = np.array([int(packed[16:],16), 0x951a32abcb16a8f3], dtype=np.uint64)
    crops = net.unpack(['0'*32,packed])
    model = net.load()
    v=np.eye(2, 1280, dtype=np.float32)
    a=net.attributes(v,h,model['center'],crops)
    values=net.inputs(a,np.array([0,1]),np.array([1,0]),np.zeros(2),model['center'])
    assert values[0,-1]==1 and np.allclose(values[0],values[1])


def test_corrupt_or_missing_head_fails_closed(tmp_path, monkeypatch):
    model=tmp_path/'pair-v1.npz'
    monkeypatch.setattr(net,'MODEL_FILE',model)
    net.load.cache_clear()
    for case in ('missing','invalid'):
        if case=='invalid':
            model.write_bytes(b'broken')
        with pytest.raises(RuntimeError,match='无法加载本机 AI 模型'):
            net.load()
