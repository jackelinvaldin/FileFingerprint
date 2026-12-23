"""Offline, fixed MobileNetV2 feature extractor for optional image comparison.

Only the global-average-pooling output is retained. The image is provided by
the scan's existing guarded decoder. This module never reads a user's image
from disk, downloads weights, or trains on files in the background.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np
    from PIL.Image import Image

MODEL_NAME = 'MobileNetV2'
MODEL_ID = 'mobilenetv2-12-gap-rgb-v1'
DIM = 1280
_MODEL = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1])) / 'models' / 'mobilenetv2-gap.onnx'
_DIGEST = '35776eb2f1af25c09e346b0a2416a388a28c28384467d4faf581ed6806a2f211'
_lock = Lock()
_extractor = None


def _load():
    # Authenticate the exact bytes passed to the runtime. No external tensors,
    # model paths from scan data, provider downloads or remote inference.
    if _MODEL.stat().st_size != 8_840_249:
        raise ValueError('视觉模型大小异常')
    model = _MODEL.read_bytes()
    if hashlib.sha256(model).hexdigest() != _DIGEST:
        raise ValueError('视觉模型校验失败')

    # ORT's 1DS telemetry must be disabled before importing its native module.
    os.environ['ORT_DISABLE_TELEMETRY'] = '1'
    import onnxruntime as ort
    import numpy as np
    ort.disable_telemetry_events()
    opts = ort.SessionOptions()
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = min(2, os.cpu_count() or 1)
    opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
    opts.add_session_config_entry('session.inter_op.allow_spinning', '0')
    session = ort.InferenceSession(model, sess_options=opts, providers=['CPUExecutionProvider'])
    session.disable_fallback()
    if session.get_outputs()[0].shape[1:] != [DIM, 1, 1]:
        raise ValueError('视觉模型输出无效')
    # Precompute the ImageNet RGB normalization with pixels in [0, 255].
    mean = np.float32([0.485, 0.456, 0.406]) * 255
    scale = 1 / (np.float32([0.229, 0.224, 0.225]) * 255)
    return session, mean, scale


def ready() -> None:
    """Lazy once per process. Standard scans need neither ORT nor model I/O."""
    global _extractor
    if _extractor is not None:
        return
    with _lock:
        if _extractor is None:
            try:
                _extractor = _load()
            except Exception as exc:
                raise RuntimeError('无法加载本机 AI 模型，请重新安装文件指纹。原有图片比对仍可使用。') from exc


def describe(image: Image) -> np.ndarray:
    """Return a 1-D unit vector from an EXIF-oriented RGB image, without mutation."""
    ready()
    import numpy as np
    from PIL import Image as PILImage
    if image.mode != 'RGB':
        raise ValueError('视觉识别需要 RGB 图片')
    session, mean, scale = _extractor
    # Keep all edges, including annotations near the border. No center crop.
    with image.resize((224, 224), PILImage.Resampling.BILINEAR, reducing_gap=2.0) as scaled:
        pixels = np.asarray(scaled, dtype=np.float32)
    pixels -= mean
    pixels *= scale
    tensor = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])
    vector = session.run(['464'], {'input': tensor})[0].reshape(DIM)
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm <= 1e-8:
        raise ValueError('无法提取有效的视觉特征')
    return vector / norm

