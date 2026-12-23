"""Bounded, read-only previews for scans, quick find, and the app's private bin."""
import io
import os
import threading
from pathlib import Path

from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageOps

from .filesystem import check_signature, digest, locked_file


_FORMATS = ('JPEG', 'PNG', 'WEBP', 'GIF', 'BMP', 'TIFF')
_SUFFIXES = {'.jpeg', '.jpg', '.png', '.webp', '.gif', '.bmp', '.tif', '.tiff'}
_LONG_EDGE = {'thumb': 144, 'gallery': 480, 'compare': 1152, 'large': 3072}
_MAX_BYTES = 64 * 1024 * 1024
_MAX_PIXELS = 36_000_000
# Limit simultaneous source decodes even when a whole gallery comes into view.
_DECODERS = threading.BoundedSemaphore(2)


def _error(status, detail):
    return JSONResponse({'detail': detail}, status_code=status)


def _render(stream, edge):
    # Limit decoders to raster formats, render only the first frame and never
    # return original bytes, embedded scripts, EXIF or location information.
    with Image.open(stream, formats=_FORMATS) as source:
        width, height = source.size
        if width * height > _MAX_PIXELS or max(width, height) > 65_535:
            return _error(413, '图片尺寸过大，无法预览。')
        if source.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
        source.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        ImageOps.exif_transpose(source, in_place=True)
        transparent = source.has_transparency_data
        with source.convert('RGBA' if transparent else 'RGB') as pixels:
            pixels.info.clear()
            buf = io.BytesIO()
            if transparent:
                pixels.save(buf, format='PNG', compress_level=3)
                mime = 'image/png'
            else:
                pixels.save(buf, format='JPEG', quality=92, subsampling=0)
                mime = 'image/jpeg'
        return Response(buf.getvalue(), media_type=mime, headers={
            'Cache-Control': 'no-store',
            'X-Image-Width': str(width), 'X-Image-Height': str(height),
        })


def _preview(path, row, size, *, in_bin=False):
    # The private storage name may be opaque. Only the original name selects
    # eligible formats, while Pillow verifies the actual bytes independently.
    if Path(row['path']).suffix.lower() not in _SUFFIXES:
        return _error(415, '此文件类型不支持图片预览。')
    if row['size'] > _MAX_BYTES:
        return _error(413, '图片超过 64 MB，无法预览。')
    with locked_file(path) as stream:
        check_signature(os.fstat(stream.fileno()), row)
        if in_bin or (size == 'large' and row['sha']):
            if digest(stream) != row['sha']:
                return _error(409, '图片内容已变化，已停止预览。')
            stream.seek(0)
        try:
            result = _render(stream, _LONG_EDGE[size])
        except (Image.DecompressionBombError, MemoryError, OverflowError):
            return _error(413, '图片尺寸过大，无法预览。')
        except Exception:
            # Different image plug-ins can raise different decode errors.
            return _error(415, '无法读取图片。文件可能损坏或格式不受支持。')
        check_signature(os.fstat(stream.fileno()), row)
        return result


def image_response(engine, fid: str, size: str = 'compare'):
    if size not in _LONG_EDGE:
        return _error(400, '不支持该预览尺寸。')
    with _DECODERS:
        # pHash is optional. Only the scanner's opaque ID can select a source.
        rows = engine.rows("""
            SELECT f.* FROM files f
            JOIN tasks t ON f.task=t.id
            LEFT JOIN quarantine q ON f.id=q.id
            WHERE f.id=? AND t.status='complete'
              AND (q.state IS NULL OR (q.state='restored' AND
                   (q.restored_path IS NULL OR q.restored_path=f.path)))
              AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.file_id=f.id
                  AND (o.state IN ('prepared','review') OR (o.kind='recycle' AND o.state='complete')))
            """, (fid,))
        if not rows:
            return _error(404, '图片已移走或扫描记录已失效，请重新扫描。')
        row = rows[0]
        task = engine.task(row['task'])
        if not task:
            return _error(404, '扫描记录已失效，请重新扫描。')
        try:
            return _preview(engine.validate_file(row, task), row, size)
        except (OSError, ValueError):
            return _error(409, '文件已变更、被占用或无法访问，请重新扫描。')


def finder_image_response(finder, fid: str, size: str = 'thumb'):
    if size not in _LONG_EDGE:
        return _error(400, '不支持该预览尺寸。')
    with _DECODERS:
        try:
            row = finder.find_file(fid)
            return _preview(row['path'], row, size)
        except (OSError, ValueError):
            return _error(409, '文件已变更或查找结果已失效，请重新查找。')


def bin_image_response(engine, qid: str, size: str = 'compare'):
    if size not in _LONG_EDGE:
        return _error(400, '不支持该预览尺寸。')
    with _DECODERS:
        rows = engine.rows("""
            SELECT q.* FROM quarantine q WHERE q.id=? AND q.state='isolated'
              AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.file_id=q.id
                  AND (o.state IN ('prepared','review') OR (o.kind='recycle' AND o.state='complete')))
            """, (qid,))
        if not rows:
            return _error(404, '回收站中的图片已不可用，请刷新。')
        try:
            path, row = engine.bin_source(rows[0])
            return _preview(path, row, size, in_bin=True)
        except (OSError, ValueError):
            return _error(409, '回收站中的文件已变更、被占用或无法访问。')
