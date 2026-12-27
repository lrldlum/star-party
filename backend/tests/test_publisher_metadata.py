"""Publisher, company, and copyright metadata name Polaroy Technologies LLC."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLISHER = "Polaroy Technologies LLC"
COPYRIGHT_SHORT = "© 2026 Polaroy Technologies LLC"
COPYRIGHT_FULL = "Copyright © 2026 Polaroy Technologies LLC. All rights reserved."
WEBSITE = "https://polaroytech.com"
SUPPORT = "info@polaroytech.com"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_windows_installers_publish_polaroy_technologies() -> None:
    for rel in (
        "packaging/windows/desktop/installer.nsi",
        "packaging/windows/desktop/installer-client.nsi",
    ):
        text = _read(rel)
        assert f'VIAddVersionKey "CompanyName" "{PUBLISHER}"' in text
        assert f'VIAddVersionKey "LegalCopyright" "{COPYRIGHT_FULL}"' in text
        assert f'"Publisher" "{PUBLISHER}"' in text
        assert f'"URLInfoAbout" "{WEBSITE}"' in text
        assert f'"HelpLink" "{WEBSITE}"' in text
        assert f'"URLUpdateInfo" "{WEBSITE}"' in text
        assert "com.polaroytech.starparty" in text
        assert 'VIAddVersionKey "CompanyName" "Star Party"' not in text
        assert '"Publisher" "Star Party"' not in text


def test_windows_and_mac_packagers_carry_copyright() -> None:
    for rel in (
        "packaging/windows/desktop/build_installer.sh",
        "packaging/windows/desktop/build_client.sh",
        "packaging/mac/desktop/build_app.sh",
    ):
        text = _read(rel)
        assert COPYRIGHT_FULL in text
        assert "--app-copyright=" in text
    windows_pkg = json.loads(_read("packaging/windows/desktop/package.json"))
    mac_pkg = json.loads(_read("packaging/mac/desktop/package.json"))
    assert windows_pkg["author"] == PUBLISHER
    assert windows_pkg["homepage"] == WEBSITE
    assert mac_pkg["author"] == PUBLISHER
    assert mac_pkg["homepage"] == WEBSITE
    assert windows_pkg["main"] == "client-main.js"


def test_macos_plists_keep_bundle_ids_and_name_the_publisher() -> None:
    desktop = _read("packaging/mac/desktop/info_plist.py")
    host = _read("packaging/mac/info_plist.py")
    extend = _read("packaging/mac/desktop/extend-info.plist")
    assert 'BUNDLE_ID = "com.polaroytech.starparty.desktop"' in desktop
    assert 'BUNDLE_ID = "com.polaroy.starparty.host"' in host
    assert COPYRIGHT_FULL in desktop
    assert COPYRIGHT_FULL in host
    assert COPYRIGHT_FULL in extend
    assert "NSHumanReadableCopyright" in desktop
    assert "NSHumanReadableCopyright" in host


def test_mobile_manifests_keep_ids_and_name_the_publisher() -> None:
    app = json.loads(_read("mobile/app.json"))
    expo = app["expo"]
    assert expo["ios"]["bundleIdentifier"] == "com.polaroytech.starparty"
    assert expo["android"]["package"] == "com.polaroytech.starparty"
    assert expo["ios"]["infoPlist"]["NSHumanReadableCopyright"] == COPYRIGHT_FULL
    assert expo["extra"]["publisher"] == PUBLISHER
    assert expo["extra"]["copyright"] == COPYRIGHT_SHORT
    assert expo["extra"]["website"] == WEBSITE
    assert expo["extra"]["supportEmail"] == SUPPORT
    package = json.loads(_read("mobile/package.json"))
    assert package["author"] == PUBLISHER
    assert package["homepage"] == WEBSITE
    branding = _read("mobile/src/branding.ts")
    assert PUBLISHER in branding
    assert COPYRIGHT_SHORT in branding
    assert WEBSITE in branding
    assert SUPPORT in branding
    starboard = _read("mobile/src/StarboardSettings.tsx")
    phone = _read("mobile/src/PhoneSettings.tsx")
    assert "About & Legal" in starboard
    assert "ABOUT & LEGAL" in phone
    assert "PUBLISHER" in starboard and "PUBLISHER" in phone
    assert "COPYRIGHT_SHORT" in starboard and "COPYRIGHT_SHORT" in phone
    bundle = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in (ROOT / "backend" / "app" / "static" / "webapp").rglob("*.js")
    )
    assert PUBLISHER in bundle
    assert "2026 Polaroy Technologies LLC" in bundle
    assert "polaroytech.com" in bundle
    assert SUPPORT in bundle


def test_web_footers_and_package_manifests_name_the_publisher() -> None:
    footer = _read("backend/app/templates/base.html")
    spectator = _read("backend/app/templates/spectator.html")
    host = _read("host/web/static/index.html")
    launcher = _read("mac-launcher/launcher.html")
    assert COPYRIGHT_SHORT in footer
    assert "polaroytech.com" in footer
    assert SUPPORT in footer
    assert COPYRIGHT_SHORT in spectator
    assert PUBLISHER in spectator
    assert COPYRIGHT_SHORT in host
    assert "polaroytech.com" in host
    assert SUPPORT in host
    assert "https://" not in host
    assert COPYRIGHT_SHORT in launcher
    assert WEBSITE in launcher
    license_text = _read("LICENSE")
    assert COPYRIGHT_FULL in license_text
    assert PUBLISHER in license_text
    readme = _read("README.md")
    assert PUBLISHER in readme
    assert "polaroytech.com" in readme
    bridge = _read("bridge/pyproject.toml")
    assert PUBLISHER in bridge
    assert WEBSITE in bridge
    host_pkg = json.loads(_read("host/web/package.json"))
    assert host_pkg["author"] == PUBLISHER
    assert host_pkg["homepage"] == WEBSITE
    ofl = _read("mobile/assets/fonts/OFL.txt")
    assert "The Inter Project Authors" in ofl
    assert PUBLISHER not in ofl
