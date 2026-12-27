"""Imaging ecosystems Star Party can ingest from, with UI labels and adapter hints.

SMB-pull devices reuse the existing read-only ASIAIR puller. Folder-watcher apps
reuse the local capture-folder watcher. Hints are share names, mDNS hostnames,
SSID prefixes, and default capture folders — never addresses or credentials.
"""

from __future__ import annotations

from copy import deepcopy

ADAPTER_SMB = "smb"
ADAPTER_FOLDER = "folder"

# Default ASIAIR share names stay the ones the existing puller already probes.
ASIAIR_SHARES = ["EMMC Images", "Udisk Images", "Images", "Samba"]
ASIAIR_LIGHT_ROOTS = ["Autorun/Light", "Plan/Light", "Plan"]
ASIAIR_MDNS = ["asiair.local", "asiair.lan"]


def _eco(
    *,
    id: str,
    label: str,
    short: str,
    vendor: str,
    adapter: str,
    adapters: list[str],
    connect_label: str,
    find_label: str,
    watch_label: str,
    setup_prompt: str,
    share_names: list[str] | None = None,
    light_roots: list[str] | None = None,
    mdns_names: list[str] | None = None,
    ssid_prefixes: list[str] | None = None,
    folder_hints: list[str] | None = None,
    models: list[str] | None = None,
    setup_steps: list[str] | None = None,
    rig_profiles: list[dict] | None = None,
    ingest_formats: list[str] | None = None,
) -> dict:
    formats = list(ingest_formats) if ingest_formats else (
        ["fits", "xisf"] if adapter == ADAPTER_FOLDER or ADAPTER_FOLDER in adapters else ["fits"]
    )
    return {
        "id": id,
        "label": label,
        "short": short,
        "vendor": vendor,
        "adapter": adapter,
        "adapters": adapters,
        "connect_label": connect_label,
        "find_label": find_label,
        "watch_label": watch_label,
        "setup_prompt": setup_prompt,
        "setup_steps": list(setup_steps or []),
        "share_names": list(share_names or []),
        "light_roots": list(light_roots or []),
        "mdns_names": list(mdns_names or []),
        "ssid_prefixes": list(ssid_prefixes or []),
        "folder_hints": list(folder_hints or []),
        "models": list(models or []),
        "rig_profiles": deepcopy(rig_profiles or []),
        "ingest_formats": formats,
    }


ECOSYSTEMS: tuple[dict, ...] = (
    _eco(
        id="asiair",
        label="ZWO ASIAIR",
        short="ASIAIR",
        vendor="ZWO",
        adapter=ADAPTER_SMB,
        adapters=[ADAPTER_SMB],
        connect_label="Connect ASIAIR",
        find_label="Find ASIAIR",
        watch_label="Watch ASIAIR",
        setup_prompt="Star Party reads lights from the ASIAIR SMB share. It never writes to the device.",
        share_names=ASIAIR_SHARES,
        light_roots=ASIAIR_LIGHT_ROOTS,
        mdns_names=ASIAIR_MDNS,
        ssid_prefixes=["ASIAIR_", "ASIAIR-"],
        models=["ASIAIR Plus", "ASIAIR Pro", "ASIAIR Mini"],
    ),
    _eco(
        id="seestar",
        label="ZWO Seestar",
        short="Seestar",
        vendor="ZWO",
        adapter=ADAPTER_SMB,
        adapters=[ADAPTER_SMB, ADAPTER_FOLDER],
        connect_label="Connect Seestar",
        find_label="Find Seestar",
        watch_label="Watch Seestar Folder",
        setup_prompt=(
            "Star Party reads individual Light_*.fit subs from a Seestar S50 or S30. "
            "Turn on Save Each Frame, skip the device Stacked_*.fit files, and never write to the telescope."
        ),
        setup_steps=[
            "In the Seestar app, open Advanced settings and turn on Save Each Frame before you start imaging. Subs cannot be recovered later if this was off.",
            "Station mode: join the Seestar to the same Wi-Fi as the host, then Connect Seestar. Star Party reads the EMMC Images share and the MyWorks folder.",
            "USB / station storage: plug the Seestar into the host with USB-C. It appears as a Seestar drive. Copy MyWorks, or watch that folder.",
            "Folder watch: point Star Party at a copied MyWorks folder. Individual lights live in <target>_sub as Light_*.fit. Stacked_*.fit files are the on-device stack and are skipped.",
            "Star Party only reads. It never writes, renames, or deletes files on the Seestar.",
        ],
        share_names=["EMMC Images", "Images", "Seestar", "MyWorks"],
        light_roots=["MyWorks", ""],
        mdns_names=["seestar.local", "s50.local", "s30.local"],
        ssid_prefixes=["S50_", "S30_", "Seestar_", "S50-", "S30-"],
        folder_hints=["MyWorks", "Seestar/MyWorks"],
        models=["Seestar S50", "Seestar S30"],
        ingest_formats=["fits"],
        rig_profiles=[
            {
                "id": "s50",
                "model": "Seestar S50",
                "name": "Seestar S50",
                "camera": {"model": "Seestar S50", "color": "osc", "pixel_um": 2.9, "width_px": 1920, "height_px": 1080},
                "telescope": {"model": "Seestar S50", "aperture_mm": 50, "focal_mm": 250},
                "mount": {"model": "Seestar alt-azimuth"},
                "reducer": {"model": "None", "factor": 1.0},
                "binning": 1,
            },
            {
                "id": "s30",
                "model": "Seestar S30",
                "name": "Seestar S30",
                "camera": {"model": "Seestar S30", "color": "osc", "pixel_um": 2.9, "width_px": 1920, "height_px": 1080},
                "telescope": {"model": "Seestar S30", "aperture_mm": 30, "focal_mm": 150},
                "mount": {"model": "Seestar alt-azimuth"},
                "reducer": {"model": "None", "factor": 1.0},
                "binning": 1,
            },
        ],
    ),
    _eco(
        id="stellavita",
        label="ToupTek StellaVita",
        short="StellaVita",
        vendor="ToupTek",
        adapter=ADAPTER_SMB,
        adapters=[ADAPTER_SMB],
        connect_label="Connect StellaVita",
        find_label="Find StellaVita",
        watch_label="Watch StellaVita",
        setup_prompt="Star Party reads lights from the StellaVita SMB share. It never writes to the device.",
        share_names=["Images", "StellaVita", "EMMC Images", "Samba"],
        light_roots=["Light", "Autorun/Light", "Plan/Light", ""],
        mdns_names=["stellavita.local", "touptek.local"],
        ssid_prefixes=["StellaVita_", "STELLA_", "SVITA_"],
        models=["StellaVita"],
    ),
    _eco(
        id="stellarmate",
        label="StellarMate OS",
        short="StellarMate",
        vendor="StellarMate",
        adapter=ADAPTER_SMB,
        adapters=[ADAPTER_SMB, ADAPTER_FOLDER],
        connect_label="Connect StellarMate",
        find_label="Find StellarMate",
        watch_label="Watch StellarMate Folder",
        setup_prompt="Star Party reads lights from the StellarMate SMB share or a local capture folder.",
        share_names=["Pictures", "StellarMate", "stellarmate", "Images"],
        light_roots=["Pictures", "Light", "lights", ""],
        mdns_names=["stellarmate.local", "stellarmate.lan"],
        ssid_prefixes=["StellarMate", "stellarmate"],
        folder_hints=["Pictures", "Pictures/Capture"],
        models=["StellarMate OS", "StellarMate X"],
    ),
    _eco(
        id="nina",
        label="N.I.N.A.",
        short="N.I.N.A.",
        vendor="N.I.N.A.",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Watch N.I.N.A. Folder",
        find_label="Watch N.I.N.A. Folder",
        watch_label="Watch N.I.N.A. Folder",
        setup_prompt="Point Star Party at the N.I.N.A. capture folder. FITS and XISF lights are read as they are saved.",
        share_names=["NINA", "Captures", "Images"],
        light_roots=["LIGHT", "Light", "lights", ""],
        mdns_names=[],
        folder_hints=["Documents/N.I.N.A", "Documents/NINA"],
        models=["N.I.N.A."],
    ),
    _eco(
        id="apt",
        label="APT (Astro Photography Tool)",
        short="APT",
        vendor="APT",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Watch APT Folder",
        find_label="Watch APT Folder",
        watch_label="Watch APT Folder",
        setup_prompt="Point Star Party at the APT capture folder. FITS lights are read as they are saved.",
        share_names=["APT", "Captures", "Images"],
        light_roots=["CameraCCD_1", "Light", ""],
        folder_hints=["Documents/APT", "APT_Images"],
        models=["APT"],
    ),
    _eco(
        id="eagle",
        label="PrimaLuceLab EAGLE / PLAY",
        short="EAGLE",
        vendor="PrimaLuceLab",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Connect EAGLE",
        find_label="Find EAGLE",
        watch_label="Watch EAGLE Folder",
        setup_prompt="Watch the PLAY capture folder on the EAGLE, or open its SMB share. Star Party only reads.",
        share_names=["Captures", "PLAY", "Images", "EAGLE"],
        light_roots=["LIGHT", "Light", ""],
        mdns_names=["eagle.local", "eagle-manager.local"],
        folder_hints=["Documents/PLAY", "Captures"],
        models=["EAGLE", "EAGLE4", "PLAY"],
    ),
    _eco(
        id="kstars",
        label="KStars / Ekos",
        short="Ekos",
        vendor="KStars",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Watch Ekos Folder",
        find_label="Watch Ekos Folder",
        watch_label="Watch Ekos Folder",
        setup_prompt="Point Star Party at the Ekos capture folder. FITS lights are read as they are saved.",
        share_names=["Pictures", "kstars", "Images"],
        light_roots=["Light", "lights", ""],
        mdns_names=["stellarmate.local"],
        folder_hints=["Pictures", "Pictures/kstars"],
        models=["KStars", "Ekos"],
    ),
    _eco(
        id="indigo",
        label="INDIGO",
        short="INDIGO",
        vendor="INDIGO",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Watch INDIGO Folder",
        find_label="Watch INDIGO Folder",
        watch_label="Watch INDIGO Folder",
        setup_prompt="Point Star Party at the INDIGO capture folder. FITS lights are read as they are saved.",
        share_names=["INDIGO", "Pictures", "Images"],
        light_roots=["Light", ""],
        folder_hints=["Pictures/INDIGO", "Pictures"],
        models=["INDIGO", "INDIGO A1"],
    ),
    _eco(
        id="sharpcap",
        label="SharpCap",
        short="SharpCap",
        vendor="SharpCap",
        adapter=ADAPTER_FOLDER,
        adapters=[ADAPTER_FOLDER, ADAPTER_SMB],
        connect_label="Watch SharpCap Folder",
        find_label="Watch SharpCap Folder",
        watch_label="Watch SharpCap Folder",
        setup_prompt="Point Star Party at the SharpCap capture folder. FITS lights are read as they are saved.",
        share_names=["SharpCap", "Captures", "Images"],
        light_roots=["captures", "Light", ""],
        folder_hints=["Documents/SharpCap Captures", "SharpCap Captures"],
        models=["SharpCap"],
    ),
)

_BY_ID = {item["id"]: item for item in ECOSYSTEMS}

DEFAULT_ECOSYSTEM_ID = "asiair"


class EcosystemError(ValueError):
    pass


def list_ecosystems() -> list[dict]:
    return [deepcopy(item) for item in ECOSYSTEMS]


def get_ecosystem(ecosystem_id: str | None) -> dict | None:
    if not ecosystem_id:
        return None
    item = _BY_ID.get(str(ecosystem_id).strip().lower())
    return deepcopy(item) if item else None


def require_ecosystem(ecosystem_id: str | None) -> dict:
    item = get_ecosystem(ecosystem_id)
    if item is None:
        known = ", ".join(item["id"] for item in ECOSYSTEMS)
        raise EcosystemError(f"Choose an imaging ecosystem: {known}.")
    return item


def adapter_for(ecosystem_id: str | None, preferred: str | None = None) -> str:
    """Pick smb or folder. Unset ecosystem keeps the existing ASIAIR SMB puller."""
    item = get_ecosystem(ecosystem_id) or get_ecosystem(DEFAULT_ECOSYSTEM_ID)
    assert item is not None
    wanted = (preferred or "").strip().lower()
    if wanted in item["adapters"]:
        return wanted
    return item["adapter"]


def labels_for(ecosystem_id: str | None) -> dict:
    """UI strings. Unset ecosystem keeps the historical ASIAIR wording."""
    item = get_ecosystem(ecosystem_id) or get_ecosystem(DEFAULT_ECOSYSTEM_ID)
    assert item is not None
    return {
        "ecosystem_id": item["id"] if ecosystem_id else None,
        "label": item["label"],
        "short": item["short"],
        "connect": item["connect_label"] if ecosystem_id else "Connect to ASIAIR",
        "connect_short": item["connect_label"],
        "find": item["find_label"],
        "watch": item["watch_label"],
        "setup_prompt": item["setup_prompt"],
        "adapter": item["adapter"],
        "heading": item["short"],
        "connected": f"{item['short']} connected",
        "disconnected": f"{item['short']} disconnected",
        "searching": f"Searching for {item['short']}…",
    }


def smb_hints(ecosystem_id: str | None) -> dict:
    item = get_ecosystem(ecosystem_id) or get_ecosystem(DEFAULT_ECOSYSTEM_ID)
    assert item is not None
    shares = item["share_names"] or list(ASIAIR_SHARES)
    mdns = item["mdns_names"] or (list(ASIAIR_MDNS) if item["id"] == "asiair" else [])
    roots = item["light_roots"] or list(ASIAIR_LIGHT_ROOTS)
    return {
        "ecosystem_id": item["id"],
        "share_names": list(shares),
        "mdns_names": list(mdns),
        "light_roots": list(roots),
        "ssid_prefixes": list(item["ssid_prefixes"]),
        "device_name": item["short"],
    }


def folder_hints(ecosystem_id: str | None) -> dict:
    item = get_ecosystem(ecosystem_id) or get_ecosystem(DEFAULT_ECOSYSTEM_ID)
    assert item is not None
    return {
        "ecosystem_id": item["id"],
        "folder_hints": list(item["folder_hints"]),
        "light_roots": list(item["light_roots"]),
        "ingest_formats": list(item["ingest_formats"]),
        "device_name": item["short"],
    }


def apply_smb_config(config: dict | None, ecosystem_id: str | None) -> dict:
    """Copy ASIAIR puller config and overlay this ecosystem's share / discovery hints.

    An unset ecosystem, or asiair, leaves the existing defaults untouched so the
    current ASIAIR flow stays byte-for-byte the same.
    """
    out = dict(config or {})
    eco_id = (ecosystem_id or out.get("ecosystem") or "").strip().lower() or None
    if not eco_id or eco_id == DEFAULT_ECOSYSTEM_ID:
        if eco_id:
            out["ecosystem"] = DEFAULT_ECOSYSTEM_ID
        return out
    hints = smb_hints(eco_id)
    out["ecosystem"] = hints["ecosystem_id"]
    out.setdefault("share_names", hints["share_names"])
    out.setdefault("mdns_names", hints["mdns_names"])
    out.setdefault("light_roots", hints["light_roots"])
    out.setdefault("device_name", hints["device_name"])
    out.setdefault("ssid_prefixes", hints["ssid_prefixes"])
    return out
