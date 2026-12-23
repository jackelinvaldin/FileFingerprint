"""The saved look, known before the page runs.

The window, its title bar and the first painted frame all start in the theme of the
last session, so opening never flashes another color.
"""
import json
import math
import os

# Hue and chroma of --ah and --c per theme, equal to frontend/src/style/tokens.css.
THEMES = {
    'ocean': (238, .115), 'jade': (168, .095), 'amber': (66, .115), 'rose': (8, .165),
    'slate': (250, .022), 'aurora': (345, .17), 'lagoon': (172, .1), 'sunset': (28, .17),
}
# --ld in light and dark mode.
DEPTH = {'light': .40, 'dark': .275}


def system_mode():
    if os.name == 'nt':
        import winreg
        path = r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return 'light' if winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] else 'dark'
        except OSError:
            pass
    return 'light'


def saved_look(engine):
    """Theme, chosen mode, the mode it resolves to, font scale and motion."""
    look = dict(theme='ocean', mode='auto', scale=100, motion=True)
    try:
        rows = engine.rows("SELECT value FROM preferences WHERE key='display'")
        saved = json.loads(rows[0]['value']) if rows else {}
        if saved.get('theme') in THEMES:
            look['theme'] = saved['theme']
        if saved.get('mode') in ('auto', 'light', 'dark'):
            look['mode'] = saved['mode']
        if type(saved.get('scale')) is int and 100 <= saved['scale'] <= 130:
            look['scale'] = saved['scale']
        look['motion'] = saved.get('motion') is not False
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    look['shown'] = system_mode() if look['mode'] == 'auto' else look['mode']
    return look


def deep(theme, shown):
    """--deep of a theme as #rrggbb, clipped to sRGB the way the browser does it."""
    hue, chroma = THEMES[theme]
    light, chroma = DEPTH[shown], chroma * .95
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    l = (light + .3963377774 * a + .2158037573 * b) ** 3
    m = (light - .1055613458 * a - .0638541728 * b) ** 3
    s = (light - .0894841775 * a - 1.2914855480 * b) ** 3
    linear = (4.0767416621 * l - 3.3077115913 * m + .2309699292 * s,
              -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s,
              -.0041960863 * l - .7034186147 * m + 1.7076147010 * s)
    def channel(v):
        v = min(1., max(0., v))
        return round(255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055))
    return '#' + ''.join(f'{channel(v):02x}' for v in linear)


def dress(html, look):
    """Put the look on the root element of index.html."""
    root = (f'<html lang="zh-CN" data-theme="{look["theme"]}" data-mode="{look["shown"]}" '
            f'data-look="{look["mode"]}" data-scale="{look["scale"]}" data-full'
            + ('' if look['motion'] else ' class="still"') + '>')
    start = html.index('<html')
    return html[:start] + root + html[html.index('>', start) + 1:]
