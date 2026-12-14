"""Render the main feature fragments into the shared HTML shell.

Only fixed feature paths are read. No request-controlled include paths.
"""
def render_index(shell, web_root):
    for name in ('home', 'chat', 'navigation', 'menu'):
        fragment = (web_root / 'features' / 'main' / (name + '.html')).read_text(encoding='utf-8')
        shell = shell.replace('<!-- aimeal:main-' + name + ' -->\n', fragment)
    return shell.encode('utf-8')
