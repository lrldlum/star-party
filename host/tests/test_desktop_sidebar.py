"""The desktop window is the v5 app with a left sidebar, in full color.

The desktop enables the Starboard frame and keeps full color until the user
turns on red mode.
"""

from __future__ import annotations

from app.webapp import index_html

def test_desktop_frame_and_full_color_default():
    desk = index_html(desktop=True)
    assert '<link id="starparty-desktop" rel="stylesheet" href="/static/starboard/starboard.css">' in desk
    assert 'content="desktop"' in desk
    assert 'class="night"' not in desk
    start = desk.find('id="starparty-desktop-night"')
    assert start > desk.find("getHours")
    script = desk[start:desk.find("</script>", start)]
    assert "getHours" not in script
    assert 'localStorage.getItem(KEY)==="1"' in script
    plain = index_html(desktop=False)
    assert "/static/starboard/starboard.css" not in plain
