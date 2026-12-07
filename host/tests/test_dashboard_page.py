"""The built Phase 1 dashboard matches the approved states.

Imaging, uploading, idle and offline rigs stay distinct. An empty party uses
dashes and the v5 empty line. The phone layout is the joiner view: a free-space
line, and no host byte counts.
"""

from __future__ import annotations

from pathlib import Path

from app.dashboard_page import asset_dir, empty_view, render_view, sample_view, view_from_payload


def test_dashboard_assets_come_from_the_packaged_host_folder():
    folder = asset_dir()
    assert folder == Path(__file__).resolve().parents[2] / "backend" / "app" / "static" / "host" / "assets"
    assert (folder / "bg_app_starfield@3x.jpg").is_file()


def test_windows_dashboard_shows_every_rig_state_and_host_storage():
    html = render_view(sample_view("host"), kind="windows", asset_prefix="assets")
    for status in ("imaging", "uploading", "idle", "offline"):
        assert f'data-status="{status}"' in html
    assert "Uploading 81%" in html
    assert "Queued · 9" in html
    assert "Last rejected" in html
    assert "Failed" in html
    assert "Synced" in html
    assert "Host storage" in html
    assert "148.2" in html
    assert "GB used" in html
    assert "20h 40m" in html
    assert "94.0" in html
    assert "392" in html and "25" in html
    assert 'id="pause-preview"' in html
    assert 'id="invite-btn"' in html
    assert 'data-testid="night-vision"' in html
    assert "Tonight" in html and "Telescopes / Array" in html and "SOON" in html.upper() or "Soon" in html
    assert 'data-layout="windows"' in html
    assert 'class=""' in html or "red" not in html.split("data-layout", 1)[0]


def test_red_offline_chip_stays_readable_and_the_legend_names_the_exposure_window():
    html = render_view(sample_view("host"), kind="windows", red=True, asset_prefix="assets")
    assert 'class="red"' in html
    assert 'class="ar is-off"' in html
    assert ".red .sch.off{color:#940000;border-color:#940000" in html
    assert "Imaging" in html and "frame within 2× exposure + 90 s" in html
    assert "&lt; 10 min" in html and "&lt; 30 min" in html
    phone = render_view(sample_view("joiner"), kind="phone", red=True, asset_prefix="assets")
    assert "is-off" in phone and "#940000" in phone


def test_paused_preview_chip_uses_the_last_good_clock():
    view = view_from_payload({
        "live": True,
        "party": {"name": "Orion", "target": "M42", "live": True, "status": "open"},
        "preview": {"paused": True, "updated_at": "2026-12-06T21:42:00+00:00", "age_s": 400, "version": 9},
        "array": [],
        "members": [],
        "totals": {"online": 0, "array_size": 0, "frames_received": 0, "frames_accepted": 0, "frames_rejected": 0},
        "storage": None,
    }, role="host")
    html = render_view(view, kind="windows")
    assert "Preview · paused · last good 21:42" in html


def test_dashboard_on_the_main_port_rejects_a_desktop_header_behind_a_proxy(tmp_path, monkeypatch):
    from host.tests.test_gui_flow import _client

    client = _client(tmp_path, monkeypatch)
    refused = client.get("/dashboard", headers={
        "X-StarParty-Desktop": "1",
        "Forwarded": "for=203.0.113.8;proto=https",
        "X-Real-IP": "203.0.113.8",
    })
    assert refused.status_code in {401, 403}, refused.status_code
    assert "Host storage" not in refused.text
    header_only = client.get("/dashboard", headers={"X-StarParty-Desktop": "1"})
    assert header_only.status_code == 401
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    signed = client.get("/dashboard")
    assert signed.status_code == 200, signed.text
    assert "Host storage" in signed.text


def test_night_filter_covers_avatars_and_badges_on_every_desktop_page(tmp_path, monkeypatch):
    """Night mode tints photos, badges, and the preview on every desktop page."""
    from fastapi.testclient import TestClient

    from app.main import app as backend
    from app.webapp import SPA_ROUTES
    from host.tests.test_gui_flow import _client

    needles = (
        'id="redify"',
        "html.night img",
        'html.night [data-testid$="-photo"]',
        'html.night [data-testid$="-badge"]',
        'html.night [data-testid*="avatar"]',
        "filter:url(#redify)",
    )
    pages = [route.replace("{party_id}", "1").replace("{rest:path}", "subs") for route in SPA_ROUTES]
    assert "/dashboard" not in pages and len(pages) >= 12
    web = TestClient(backend)
    for path in pages:
        response = web.get(path, headers={"X-StarParty-Desktop": "1"})
        assert response.status_code == 200, path
        for needle in needles:
            assert needle in response.text, (path, needle)
        assert 'class="night"' not in response.text.split("<body", 1)[-1][:80]

    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    dash = client.get("/dashboard")
    assert dash.status_code == 200, dash.status_code
    for needle in (".red .av", ".red .img", ".red img", "filter:url(#redify)", 'id="redify"'):
        assert needle in dash.text, needle
    red = render_view(sample_view("host"), kind="windows", red=True)
    assert 'data-testid="rig-Leo"' in red and 'data-testid="rig-Rowan"' in red
    assert 'class="av"' in red
    assert ".red .av,.red .img,.red img,.red [role=\"img\"]{filter:url(#redify)}" in red


def test_red_night_is_a_body_class_and_full_color_is_the_default():
    day = render_view(sample_view(), kind="windows", red=False)
    night = render_view(sample_view(), kind="windows", red=True)
    assert 'class=""' in day
    assert 'class="red"' in night
    phone = render_view(sample_view("joiner"), kind="phone", red=True)
    assert 'class="red"' in phone
    assert 'data-layout="phone"' in phone


def test_phone_hides_host_storage_details():
    html = render_view(sample_view("joiner"), kind="phone", asset_prefix="assets")
    assert "Host PC" in html
    assert "148 GB free" in html
    assert "Host storage" not in html
    assert "used_bytes" not in html
    assert "GB used" not in html
    assert 'data-testid="live-tab-dashboard"' in html
    assert html.index("live-tab-dashboard") < html.index("live-tab-frames") < html.index("live-tab-timeline")
    assert "live-tab-histogram" not in html
    assert "Waiting for the first sub." not in html


def test_empty_party_uses_dashes_and_the_empty_line():
    html = render_view(empty_view(), kind="windows")
    assert 'data-testid="dashboard-empty"' in html
    assert "Waiting for the first sub." in html
    assert ">—</div>" in html or ">—<" in html or ">—" in html
    phone = render_view(empty_view(), kind="phone")
    assert "Waiting for the first sub." in phone
    assert "Host storage" not in phone
    assert "used_bytes" not in phone


def test_joiner_payload_does_not_render_byte_counts():
    payload = {
        "live": True,
        "party": {"name": "Orion", "target": "M42", "status": "open", "live": True},
        "preview": {"version": 2, "age_s": 10, "paused": False, "updated_at": "2026-12-06T20:00:00+00:00"},
        "array": [{
            "member_id": "1", "name": "Maya", "host": False, "status": "imaging",
            "filter": "OSC", "exposure_s": 120, "target": "M42", "last_frame_at": "2026-12-06T19:59:00+00:00",
            "upload_state": "accepted", "upload_progress": None, "queued_count": 0,
        }],
        "members": [{"member_id": "1", "frames_accepted": 2, "frames_rejected": 0, "accept_rate": 1, "hours_uploaded": 0.1, "hours_accepted": 0.1}],
        "totals": {"online": 1, "array_size": 1, "integration_hours": 0.1, "accept_rate": 1, "frames_accepted": 2, "frames_rejected": 0, "frames_received": 2, "by_filter": {}},
        "storage": {"free_pct": 29.0, "free_gb": 148.2, "total_gb": 512},
    }
    view = view_from_payload(payload, role="joiner")
    assert view["storage"]["role"] == "joiner"
    assert view["storage"]["used_gb"] is None
    html = render_view(view, kind="phone")
    assert "used_bytes" not in html
    assert "GB used" not in html
    assert "148 GB free" in html
    assert 'data-status="imaging"' in html
