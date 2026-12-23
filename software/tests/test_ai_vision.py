"""Offline tests of the actual bundled model. No network or personal photos."""
import os
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import ai_vision as vision


def _scene():
    im = Image.new('RGB', (640, 420), '#dbeafe')
    pen = ImageDraw.Draw(im)
    for j in range(10):
        x = 25 + j * 61
        pen.rectangle((x, 80 + j * 37 % 180, x + 42, 350), fill='#1e4574')
    pen.ellipse((460, 25, 535, 100), fill='#f0ba43')
    pen.line((10, 365, 625, 365), fill='#273442', width=5)
    return im


def test_offline_model_cpu_unit_vector_and_parallel_repeatability():
    vision.ready()
    session = vision._extractor[0]
    assert session.get_providers() == ['CPUExecutionProvider']
    assert os.environ['ORT_DISABLE_TELEMETRY'] == '1'
    with _scene() as image:
        original = image.tobytes()
        expected = vision.describe(image)
        assert expected.shape == (vision.DIM,) == (1280,)
        assert expected.dtype == np.float32
        assert np.linalg.norm(expected) == pytest.approx(1, abs=1e-6)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for result in pool.map(vision.describe, [image.copy() for _ in range(4)]):
                np.testing.assert_allclose(result, expected, atol=1e-6)
        assert image.tobytes() == original
        assert session is vision._extractor[0]


def test_cropped_and_mirrored_scenes_are_closer_than_distinct_images():
    with _scene() as image:
        original = vision.describe(image)
        cropped = vision.describe(image.crop((64, 42, 576, 378)))
        mirrored = vision.describe(ImageOps.mirror(image))
        other = vision.describe(Image.new('RGB', image.size, 'white'))
        assert min(original @ cropped, original @ mirrored) > 0.9
        assert original @ other < 0.75


def test_model_rejects_wrong_input_mode():
    with pytest.raises(ValueError, match='RGB'):
        vision.describe(Image.new('L', (25, 21)))


@pytest.mark.parametrize('corruption', ['missing', 'truncated', 'modified'])
def test_no_download_or_fallback_for_untrusted_model(tmp_path, monkeypatch, corruption):
    model = tmp_path / 'mobilenetv2-gap.onnx'
    if corruption == 'truncated':
        model.write_bytes(b'incomplete')
    if corruption == 'modified':
        data = bytearray(vision._MODEL.read_bytes())
        data[300] ^= 1
        model.write_bytes(data)
    monkeypatch.setattr(vision, '_MODEL', model)
    monkeypatch.setattr(vision, '_extractor', None)
    with pytest.raises(RuntimeError, match='本机 AI 模型'):
        vision.ready()
    assert vision._extractor is None

