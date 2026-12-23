"""Cut the display face from Noto Sans SC (SIL OFL 1.1, ships with Windows 11).

Only the weight and the characters used by fixed interface copy are kept, so the
headlines look the same on every computer. File names never use this face.
Needs fontTools: python tools/build_font.py [path to NotoSansSC-VF.ttf]
"""
from pathlib import Path
import re
import sys

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(sys.argv[1] if len(sys.argv) > 1 else r'C:\Windows\Fonts\NotoSansSC-VF.ttf')
OUT = ROOT / 'frontend/src/style/display.woff'

text = ''.join(p.read_text(encoding='utf-8') for p in (ROOT / 'frontend/src').rglob('*') if p.suffix in {'.vue', '.js'})
chars = {c for c in text if re.match(r'[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]', c)} | {chr(n) for n in range(32, 127)}
font = TTFont(SOURCE)
options = subset.Options()
options.layout_features = ['kern', 'palt', 'locl', 'ccmp']
options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
options.hinting = False
cut = subset.Subsetter(options)
cut.populate(text=''.join(chars))
cut.subset(font)
font = instancer.instantiateVariableFont(font, {'wght': 900})
for record in font['name'].names:
    if record.nameID in (1, 4, 6):
        record.string = 'FPDisplay-Black' if record.nameID == 6 else 'FP Display'
font.flavor = 'woff'
font.save(OUT)
print(len(chars), 'characters', OUT.stat().st_size, 'bytes')
for n in font['name'].names:
    if n.nameID in (0, 13, 14) and n.platformID == 3:
        print(n.nameID, ascii(str(n))[:200])
