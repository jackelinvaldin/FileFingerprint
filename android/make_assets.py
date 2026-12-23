"""Exports the desktop models into the plain files the Android edition reads."""
import hashlib, struct, sys
from pathlib import Path
import numpy as np
here = Path(__file__).resolve().parent
soft = here.parent / 'software'
sys.path.insert(0, str(soft))
from app import ai_matcher, ai_rank
out = here / 'assets'
m = ai_matcher.load()
p = ai_rank._projection(1280)
raw = b''.join(m[k].astype('<f4').tobytes() for k in ('center', 'mu', 'scale', 'w', 'b', 'head', 'bias', 'cut'))
raw += np.packbits((p > 0).reshape(-1)).tobytes()
(out / 'pair-v1.bin').write_bytes(raw)
(out / 'mobilenetv2-gap.onnx').write_bytes((soft / 'models' / 'mobilenetv2-gap.onnx').read_bytes())

# y = a x transpose(b), as a one-node ONNX graph written by hand.
def vint(n):
    s = b''
    while n > 127: s += bytes([n & 127 | 128]); n >>= 7
    return s + bytes([n])
def field(i, v):
    if isinstance(v, int): return vint(i << 3) + vint(v)
    if isinstance(v, str): v = v.encode()
    return vint(i << 3 | 2) + vint(len(v)) + v
attr = field(1, 'transB') + field(3, 1) + field(20, 2)
node = field(1, 'a') + field(1, 'b') + field(2, 'y') + field(4, 'Gemm') + field(5, attr)
def value(name, *dims):
    shape = b''.join(field(1, field(2, d) if isinstance(d, str) else field(1, d)) for d in dims)
    return field(1, name) + field(2, field(1, field(1, 1) + field(2, shape)))
graph = field(1, node) + field(2, 'dot') + field(11, value('a', 'n', 1280)) + field(11, value('b', 'm', 1280)) + field(12, value('y', 'n', 'm'))
(out / 'dot.onnx').write_bytes(field(1, 7) + field(8, field(1, '') + field(2, 13)) + field(7, graph))
import onnxruntime as ort
s = ort.InferenceSession(str(out / 'dot.onnx'), providers=['CPUExecutionProvider'])
a, b = np.random.rand(3, 1280).astype('f'), np.random.rand(5, 1280).astype('f')
assert np.allclose(s.run(None, {'a': a, 'b': b})[0], a @ b.T, rtol=1e-5)
print(len(raw), [(f.name, f.stat().st_size) for f in out.iterdir()])
