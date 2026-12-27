// Imaging ecosystems: labels, adapter kind, and ingest hints. The server registry is the source of
// truth (GET /api/ecosystems); this copy lets the UI label buttons before that request returns.

export type AdapterKind = "smb" | "folder";

export type Ecosystem = {
  id: string;
  label: string;
  short: string;
  vendor: string;
  adapter: AdapterKind;
  adapters: AdapterKind[];
  connect_label: string;
  find_label: string;
  watch_label: string;
  setup_prompt: string;
  share_names: string[];
  light_roots: string[];
  mdns_names: string[];
  ssid_prefixes: string[];
  folder_hints: string[];
  models: string[];
  ingest_formats: string[];
  setup_steps?: string[];
  rig_profiles?: Array<{
    id: string;
    model: string;
    name: string;
    camera: { model: string; color: "osc" | "mono"; pixel_um: number; width_px: number; height_px: number };
    telescope: { model: string; aperture_mm: number; focal_mm: number };
    mount: { model: string };
    reducer: { model: string; factor: number };
    binning: number;
  }>;
};

export const ECOSYSTEMS: Ecosystem[] = [
  { id: "asiair", label: "ZWO ASIAIR", short: "ASIAIR", vendor: "ZWO", adapter: "smb", adapters: ["smb"],
    connect_label: "Connect ASIAIR", find_label: "Find ASIAIR", watch_label: "Watch ASIAIR",
    setup_prompt: "Star Party reads lights from the ASIAIR SMB share. It never writes to the device.",
    share_names: ["EMMC Images", "Udisk Images", "Images", "Samba"], light_roots: ["Autorun/Light", "Plan/Light", "Plan"],
    mdns_names: ["asiair.local", "asiair.lan"], ssid_prefixes: ["ASIAIR_", "ASIAIR-"], folder_hints: [],
    models: ["ASIAIR Plus", "ASIAIR Pro", "ASIAIR Mini"], ingest_formats: ["fits"] },
  { id: "seestar", label: "ZWO Seestar", short: "Seestar", vendor: "ZWO", adapter: "smb", adapters: ["smb", "folder"],
    connect_label: "Connect Seestar", find_label: "Find Seestar", watch_label: "Watch Seestar Folder",
    setup_prompt: "Star Party reads individual Light_*.fit subs from a Seestar S50 or S30. Turn on Save Each Frame, skip the device Stacked_*.fit files, and never write to the telescope.",
    setup_steps: [
      "In the Seestar app, open Advanced settings and turn on Save Each Frame before you start imaging. Subs cannot be recovered later if this was off.",
      "Station mode: join the Seestar to the same Wi-Fi as the host, then Connect Seestar. Star Party reads the EMMC Images share and the MyWorks folder.",
      "USB / station storage: plug the Seestar into the host with USB-C. It appears as a Seestar drive. Copy MyWorks, or watch that folder.",
      "Folder watch: point Star Party at a copied MyWorks folder. Individual lights live in <target>_sub as Light_*.fit. Stacked_*.fit files are the on-device stack and are skipped.",
      "Star Party only reads. It never writes, renames, or deletes files on the Seestar.",
    ],
    share_names: ["EMMC Images", "Images", "Seestar", "MyWorks"], light_roots: ["MyWorks", ""],
    mdns_names: ["seestar.local", "s50.local", "s30.local"], ssid_prefixes: ["S50_", "S30_", "Seestar_", "S50-", "S30-"],
    folder_hints: ["MyWorks", "Seestar/MyWorks"], models: ["Seestar S50", "Seestar S30"], ingest_formats: ["fits"],
    rig_profiles: [
      { id: "s50", model: "Seestar S50", name: "Seestar S50",
        camera: { model: "Seestar S50", color: "osc", pixel_um: 2.9, width_px: 1920, height_px: 1080 },
        telescope: { model: "Seestar S50", aperture_mm: 50, focal_mm: 250 },
        mount: { model: "Seestar alt-azimuth" }, reducer: { model: "None", factor: 1 }, binning: 1 },
      { id: "s30", model: "Seestar S30", name: "Seestar S30",
        camera: { model: "Seestar S30", color: "osc", pixel_um: 2.9, width_px: 1920, height_px: 1080 },
        telescope: { model: "Seestar S30", aperture_mm: 30, focal_mm: 150 },
        mount: { model: "Seestar alt-azimuth" }, reducer: { model: "None", factor: 1 }, binning: 1 },
    ] },
  { id: "stellavita", label: "ToupTek StellaVita", short: "StellaVita", vendor: "ToupTek", adapter: "smb", adapters: ["smb"],
    connect_label: "Connect StellaVita", find_label: "Find StellaVita", watch_label: "Watch StellaVita",
    setup_prompt: "Star Party reads lights from the StellaVita SMB share. It never writes to the device.",
    share_names: ["Images", "StellaVita", "EMMC Images", "Samba"], light_roots: ["Light", "Autorun/Light", "Plan/Light", ""],
    mdns_names: ["stellavita.local", "touptek.local"], ssid_prefixes: ["StellaVita_", "STELLA_", "SVITA_"],
    folder_hints: [], models: ["StellaVita"], ingest_formats: ["fits"] },
  { id: "stellarmate", label: "StellarMate OS", short: "StellarMate", vendor: "StellarMate", adapter: "smb", adapters: ["smb", "folder"],
    connect_label: "Connect StellarMate", find_label: "Find StellarMate", watch_label: "Watch StellarMate Folder",
    setup_prompt: "Star Party reads lights from the StellarMate SMB share or a local capture folder.",
    share_names: ["Pictures", "StellarMate", "stellarmate", "Images"], light_roots: ["Pictures", "Light", "lights", ""],
    mdns_names: ["stellarmate.local", "stellarmate.lan"], ssid_prefixes: ["StellarMate", "stellarmate"],
    folder_hints: ["Pictures", "Pictures/Capture"], models: ["StellarMate OS", "StellarMate X"], ingest_formats: ["fits", "xisf"] },
  { id: "nina", label: "N.I.N.A.", short: "N.I.N.A.", vendor: "N.I.N.A.", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Watch N.I.N.A. Folder", find_label: "Watch N.I.N.A. Folder", watch_label: "Watch N.I.N.A. Folder",
    setup_prompt: "Point Star Party at the N.I.N.A. capture folder. FITS and XISF lights are read as they are saved.",
    share_names: ["NINA", "Captures", "Images"], light_roots: ["LIGHT", "Light", "lights", ""],
    mdns_names: [], ssid_prefixes: [], folder_hints: ["Documents/N.I.N.A", "Documents/NINA"],
    models: ["N.I.N.A."], ingest_formats: ["fits", "xisf"] },
  { id: "apt", label: "APT (Astro Photography Tool)", short: "APT", vendor: "APT", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Watch APT Folder", find_label: "Watch APT Folder", watch_label: "Watch APT Folder",
    setup_prompt: "Point Star Party at the APT capture folder. FITS lights are read as they are saved.",
    share_names: ["APT", "Captures", "Images"], light_roots: ["CameraCCD_1", "Light", ""],
    mdns_names: [], ssid_prefixes: [], folder_hints: ["Documents/APT", "APT_Images"],
    models: ["APT"], ingest_formats: ["fits", "xisf"] },
  { id: "eagle", label: "PrimaLuceLab EAGLE / PLAY", short: "EAGLE", vendor: "PrimaLuceLab", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Connect EAGLE", find_label: "Find EAGLE", watch_label: "Watch EAGLE Folder",
    setup_prompt: "Watch the PLAY capture folder on the EAGLE, or open its SMB share. Star Party only reads.",
    share_names: ["Captures", "PLAY", "Images", "EAGLE"], light_roots: ["LIGHT", "Light", ""],
    mdns_names: ["eagle.local", "eagle-manager.local"], ssid_prefixes: [], folder_hints: ["Documents/PLAY", "Captures"],
    models: ["EAGLE", "EAGLE4", "PLAY"], ingest_formats: ["fits", "xisf"] },
  { id: "kstars", label: "KStars / Ekos", short: "Ekos", vendor: "KStars", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Watch Ekos Folder", find_label: "Watch Ekos Folder", watch_label: "Watch Ekos Folder",
    setup_prompt: "Point Star Party at the Ekos capture folder. FITS lights are read as they are saved.",
    share_names: ["Pictures", "kstars", "Images"], light_roots: ["Light", "lights", ""],
    mdns_names: ["stellarmate.local"], ssid_prefixes: [], folder_hints: ["Pictures", "Pictures/kstars"],
    models: ["KStars", "Ekos"], ingest_formats: ["fits", "xisf"] },
  { id: "indigo", label: "INDIGO", short: "INDIGO", vendor: "INDIGO", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Watch INDIGO Folder", find_label: "Watch INDIGO Folder", watch_label: "Watch INDIGO Folder",
    setup_prompt: "Point Star Party at the INDIGO capture folder. FITS lights are read as they are saved.",
    share_names: ["INDIGO", "Pictures", "Images"], light_roots: ["Light", ""],
    mdns_names: [], ssid_prefixes: [], folder_hints: ["Pictures/INDIGO", "Pictures"],
    models: ["INDIGO", "INDIGO A1"], ingest_formats: ["fits", "xisf"] },
  { id: "sharpcap", label: "SharpCap", short: "SharpCap", vendor: "SharpCap", adapter: "folder", adapters: ["folder", "smb"],
    connect_label: "Watch SharpCap Folder", find_label: "Watch SharpCap Folder", watch_label: "Watch SharpCap Folder",
    setup_prompt: "Point Star Party at the SharpCap capture folder. FITS lights are read as they are saved.",
    share_names: ["SharpCap", "Captures", "Images"], light_roots: ["captures", "Light", ""],
    mdns_names: [], ssid_prefixes: [], folder_hints: ["Documents/SharpCap Captures", "SharpCap Captures"],
    models: ["SharpCap"], ingest_formats: ["fits", "xisf"] },
];

const BY_ID = new Map(ECOSYSTEMS.map((item) => [item.id, item]));

export function getEcosystem(id?: string | null): Ecosystem | null {
  if (!id) return null;
  return BY_ID.get(String(id).trim().toLowerCase()) ?? null;
}

export function adapterFor(id?: string | null, preferred?: string | null): AdapterKind {
  const eco = getEcosystem(id) ?? getEcosystem("asiair")!;
  const wanted = (preferred || "").trim().toLowerCase();
  if (wanted === "smb" || wanted === "folder") {
    if (eco.adapters.includes(wanted)) return wanted;
  }
  return eco.adapter;
}

export type EcosystemLabels = {
  ecosystem_id: string | null;
  label: string;
  short: string;
  connect: string;
  connect_short: string;
  find: string;
  watch: string;
  setup_prompt: string;
  adapter: AdapterKind;
  heading: string;
  connected: string;
  disconnected: string;
  searching: string;
};

/** Unset ecosystem keeps the historical ASIAIR wording so existing screens stay familiar. */
export function labelsFor(id?: string | null): EcosystemLabels {
  const eco = getEcosystem(id) ?? getEcosystem("asiair")!;
  return {
    ecosystem_id: id ? eco.id : null,
    label: eco.label,
    short: eco.short,
    connect: id ? eco.connect_label : "Connect to ASIAIR",
    connect_short: eco.connect_label,
    find: eco.find_label,
    watch: eco.watch_label,
    setup_prompt: eco.setup_prompt,
    adapter: eco.adapter,
    heading: eco.short,
    connected: `${eco.short} connected`,
    disconnected: `${eco.short} disconnected`,
    searching: `Searching for ${eco.short}…`,
  };
}

export function wizardConnectTitle(id?: string | null): string {
  return labelsFor(id).connect_short;
}
