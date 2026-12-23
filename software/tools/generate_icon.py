"""Draw the app icon with the same arches as frontend/src/lib/arches.js.

Every ICO frame is rendered on its own: small frames get fewer, thicker lines so
the mark stays legible at 16px. Needs only Pillow, no network, and the output is
deterministic. Run it again after changing SEED, the colors or the formula.
"""
from io import BytesIO
from pathlib import Path
import struct

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / 'frontend/public/brand.png'
ICON = ROOT / 'packaging/app.ico'
SIZES = (16, 20, 24, 28, 32, 36, 40, 48, 56, 60, 64, 72, 80, 96, 128, 256)
SEED = '文件指纹'
WATER = ((0, 128, 214), (0, 58, 112))
FOAM = (240, 249, 255)
WORD = 0xffffffff


def generator(text):
    h = 1779033703 ^ len(text)
    for ch in text:
        h = (h ^ ord(ch)) * 3432918353 & WORD
        h = (h << 13 | h >> 19) & WORD
    def step():
        nonlocal h
        h = h + 0x6D2B79F5 & WORD
        t = (h ^ h >> 15) * (1 | h) & WORD
        t = (t + ((t ^ t >> 7) * (61 | t) & WORD) & WORD) ^ t
        return (t ^ t >> 14) / 4294967296
    return step


def arches(text):
    """Arcs (radius) and upright strokes (x, from, to) on a 48 unit grid."""
    draw, top = generator(text), 24.5
    step = lambda a, b, n: a + (b - a) * int(draw() * n) / (n - 1)
    arcs, legs = [], []
    def leg(x, start, end):
        if draw() < .42 and end > 36:
            cut = step(top + 3, end - 9, 4)
            legs.extend([(x, start, cut), (x, cut + 6.6, end)])
        else:
            legs.append((x, start, end))
    for r in (19, 11.4):
        arcs.append(r)
        leg(24 - r, top, step(29, 45, 6))
        leg(24 + r, top, step(29, 45, 6))
    start = step(21, 26, 3)
    leg(24, start, step(31, 45, 6))
    return arcs, legs


def draw(size):
    # Supersample, then reduce, so every frame gets clean edges.
    n = size * max(4, 1024 // size)
    water = Image.new('RGBA', (1, n))
    for y in range(n):
        t = y / (n - 1)
        water.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(*WATER)) + (255,))
    image = Image.new('RGBA', (n, n))
    shape = Image.new('L', (n, n))
    ImageDraw.Draw(shape).rounded_rectangle((0, 0, n - 1, n - 1), n * .23, fill=255)
    image.paste(water.resize((n, n)), (0, 0), shape)
    pen = ImageDraw.Draw(image)
    if size < 28:      # two plain arches
        arcs, legs, width, scale = [16.5, 5.5], [(7.5, 24.5, 42), (40.5, 24.5, 36), (18.5, 24.5, 34), (29.5, 24.5, 42)], 6.2, .8
    else:
        arcs, legs = arches(SEED)
        width, scale = (5, .78) if size < 56 else (4.4, .74)
    unit = n * scale / 48
    at = lambda x, y: (n / 2 + (x - 24) * unit, n / 2 + (y - 25) * unit)
    half = width * unit / 2
    for r in arcs:
        x, y = at(24, 24.5)
        out = r * unit + half
        pen.arc((x - out, y - out, x + out, y + out), 180, 360, fill=FOAM, width=round(half * 2))
    for x, a, b in legs:
        (cx, top), (_, end) = at(x, a), at(x, b)
        pen.rounded_rectangle((cx - half, top - half, cx + half, end + half), half, fill=FOAM)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def frame(image, size):
    if size >= 64:
        data = BytesIO()
        image.save(data, 'PNG', optimize=True)
        return data.getvalue()
    # Native Win32 DIB with bottom-up pixels and DWORD-aligned AND mask.
    # Small icons are also read by the .NET WinForms title bar.
    header = struct.pack('<IiiHHIIiiII', 40, size, size * 2, 1, 32, 0,
                         size * size * 4, 0, 0, 0, 0)
    pixels = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    stride = ((size + 31) // 32) * 4
    mask = bytearray(stride * size)
    for y in range(size):
        for x in range(size):
            if not pixels.getpixel((x, y))[3]:
                mask[y * stride + x // 8] |= 0x80 >> (x % 8)
    return header + pixels.tobytes('raw', 'BGRA') + mask


def build_icon():
    frames = {n: draw(n) for n in SIZES}
    directory = bytearray(struct.pack('<HHH', 0, 1, len(frames)))
    payload = bytearray()
    for n, image in frames.items():
        data = frame(image, n)
        offset = 6 + 16 * len(frames) + len(payload)
        directory.extend(struct.pack('<BBBBHHII', n % 256, n % 256, 0, 0, 1, 32,
                                     len(data), offset))
        payload.extend(data)
    result = directory + payload
    with Image.open(BytesIO(result)) as ico:
        for n, image in frames.items():
            if ico.ico.getimage((n, n)).tobytes() != image.tobytes():
                raise ValueError(f'Unexpected ICO frame at {n}px')
    frames[256].save(BRAND, optimize=True)
    ICON.write_bytes(result)


if __name__ == '__main__':
    build_icon()
