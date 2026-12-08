"""The desktop window is the v5 app with a left sidebar, in full color.

Night red is the Profile switch, not the default. The phone column is not the
desktop frame. These failed while the desktop style centered a 390px phone page.
"""

from __future__ import annotations

from app.webapp import index_html

LABELS = (
    "Tonight", "Sky", "Bortle", "Vote", "Live", "Telescopes / Array",
    "Calibration", "Masters", "Chat", "Profile",
)
GONE = ("Quality", "Archive", "Gallery", "Soon")


def test_desktop_sidebar_renders_and_full_color_is_the_default():
    desk = index_html(desktop=True)
    assert 'data-testid="desktop-sidebar"' in desk
    assert 'data-color-default="full"' in desk
    assert 'content="desktop"' in desk
    assert "max-width:390px" not in desk
    for label in LABELS:
        assert label in desk
    assert 'class="night"' not in desk
    start = desk.find('id="starparty-desktop-night"')
    assert start > 0
    script = desk[start:desk.find("</script>", start)]
    assert "getHours" not in script
    assert 'localStorage.getItem(KEY)==="1"' in script
    plain = index_html(desktop=False)
    assert 'data-testid="desktop-sidebar"' not in plain
    assert 'data-color-default="full"' not in plain


def test_no_soon_items_and_no_static_mockup_links():
    desk = index_html(desktop=True)
    for word in GONE:
        assert word not in desk.split('id="starparty-sidebar"', 1)[1].split("</nav>", 1)[0]
    assert "/static/host/sky.html" not in desk and "#soon" not in desk
