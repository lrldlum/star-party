"""Host mode tells every browser (not only the desktop shell) that signup is disabled."""

from app import webapp


def test_host_mode_meta_for_plain_browsers(monkeypatch):
    if not webapp.available():
        return
    webapp._cache.clear()
    monkeypatch.setenv("HOST_MODE", "1")
    plain = webapp.index_html(desktop=False)
    assert 'name="starparty-host-mode"' in plain
    assert 'name="starparty-local-host"' not in plain  # guests do not get "Continue on this computer"
    desktop = webapp.index_html(desktop=True)
    assert 'name="starparty-host-mode"' in desktop and 'name="starparty-local-host"' in desktop


def test_server_mode_has_no_host_mode_meta(monkeypatch):
    if not webapp.available():
        return
    webapp._cache.clear()
    monkeypatch.delenv("HOST_MODE", raising=False)
    assert 'name="starparty-host-mode"' not in webapp.index_html(desktop=False)
    assert 'name="starparty-host-mode"' not in webapp.index_html(desktop=True)
    webapp._cache.clear()
