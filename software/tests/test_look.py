"""The first frame, the window and its title bar follow the saved theme."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.look import DEPTH, THEMES, deep, dress, saved_look
from app.server import create_app

ROOT = Path(__file__).resolve().parents[1]


def test_colors_equal_the_stylesheet():
    css = (ROOT / 'frontend/src/style/tokens.css').read_text(encoding='utf-8')
    found = {name: (float(h), float(c)) for name, h, c in
             re.findall(r'\[data-theme=(\w+)\],\[data-color=\w+\]\{--ah:([\d.]+);--c:([\d.]+)', css)}
    assert found == {k: (float(h), c) for k, (h, c) in THEMES.items()}
    assert [float(v) for v in re.findall(r'--ld:([\d.]+)', css)] == [DEPTH['light'], DEPTH['dark']]
    assert (deep('ocean', 'light'), deep('ocean', 'dark')) == ('#004e7b', '#002b56')


@pytest.mark.parametrize('theme', THEMES)
def test_page_starts_in_the_saved_look(tmp_path, theme):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text('<!doctype html>\n<html lang="zh-CN" data-theme="ocean">\n<body>页面</body></html>', encoding='utf-8')
    app = create_app(tmp_path / 'data', web, 'key')
    with TestClient(app) as c:
        c.post('/api/bootstrap', json={'token': 'key'})
        head = {'X-Session': 'key'}
        assert c.post('/api/display', headers=head, json={'theme': theme, 'mode': 'dark', 'scale': 112, 'motion': False}).status_code == 200
        page = c.get('/')
        root = re.search('<html[^>]*>', page.text)[0]
        assert page.headers['cache-control'] == 'no-store' and '页面' in page.text
        for part in (f'data-theme="{theme}"', 'data-mode="dark"', 'data-look="dark"', 'data-scale="112"', 'class="still"'):
            assert part in root


def test_damaged_settings_fall_back(tmp_path):
    app = create_app(tmp_path / 'data', tmp_path / 'web', 'key')
    engine = app.state.engine
    for value in ('broken', '[]', '{"theme":"\\"><script>","mode":7,"scale":"9"}'):
        with engine.connection() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES ('display',?)", (value,))
        look = saved_look(engine)
        assert (look['theme'], look['mode'], look['scale'], look['motion']) == ('ocean', 'auto', 100, True)
        assert look['shown'] in DEPTH and '<script>' not in dress('<html>', look)
