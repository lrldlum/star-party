"""QA doc decisions stay written down."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "host-app"
STALE = ("APPLE_ID", "APPLE_APP_PASSWORD", "APPLE_CERT_P12_BASE64", "APPLE_CERT_PASSWORD")
CURRENT = (
    "MACOS_CERT_P12_BASE64",
    "MACOS_CERT_PASSWORD",
    "ASC_KEY_ID",
    "ASC_ISSUER_ID",
    "ASC_KEY_P8_BASE64",
    "APPLE_TEAM_ID",
)


def _text() -> str:
    parts = []
    for path in DOCS.rglob("*"):
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_only_the_current_mac_signing_secret_names():
    """The public tree must not name the old Apple ID secrets. The signing
    names live in the operator's environment, not in the published docs."""
    text = _text()
    for name in STALE:
        assert name not in text
    assert "APPLE_ID" not in text
    assert "APPLE_APP_PASSWORD" not in text


def test_network_brief_uses_a_fake_cloudflared():
    design = (DOCS / "DESIGN.md").read_text(encoding="utf-8")
    assert "cloudflared" in design
    assert "QA runs the real quick tunnel" not in design
    assert "only when the tunnel toggle is on" in design


def test_design_names_the_smb_sims_and_partial_frame_rule():
    design = (DOCS / "DESIGN.md").read_text(encoding="utf-8")
    assert "scripts/asiair_sim.py" in design
    assert "read only = yes" in design
    assert "scripts/smb_write_sim.py <port> <dir>" in design
    assert "SimpleSMBServer" in design
    assert "3 polls 2.0 s apart" in design
    assert "size % 2880 == 0" in design
    assert "STARPARTY_TEST_MODE=1" in design
    assert "STARPARTY_ASIAIR_SMB_PORT" in design
    assert "STARPARTY_UPLOADER_PORT" in design
    assert "tunnel.metrics_port" in design
    assert '"mac_signing": "notarized"' in design
    assert '"mac_signing": "signed"' in design
    assert '"mac_signing": "unsigned"' in design
    assert "/api/host/invites" not in design
