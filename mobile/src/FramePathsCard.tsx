// Where each frame type lives on the ASIAIR: drive (onboard eMMC, USB drive, SD card) + folder, chosen separately for
// lights, darks, flats, and bias & dark flats. Same setting on the iPhone app, the web site and the Windows Host app
// (asiair/framePaths, /api/me/asiair-paths). Browsing needs a connected ASIAIR; without one the folder can be typed.
import { useEffect, useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { presentDrives } from "./asiair/sessionPick";
import { hostAsiairBrowse, hostAsiairStatus, isDesktopWindow, pickerDrive, type HostAsiair } from "./hostAsiair";
import { DEFAULT_FOLDERS, describeSlot, DRIVE_IDS, DRIVE_LABEL, driveOfShare, DriveId, FRAME_SLOTS, FrameSlot, SLOT_LABEL } from "./asiair/framePaths";
import type { FolderEntry } from "./asiair/listing";
import { colors, font } from "./theme";

export function FramePathsCard() {
  const s = useAsiair();
  const [open, setOpen] = useState<FrameSlot | null>(null);
  const [drive, setDrive] = useState<DriveId>("emmc");
  const [folder, setFolder] = useState("");
  const [dirs, setDirs] = useState<FolderEntry[] | null>(null);
  const [fits, setFits] = useState(0);
  const [err, setErr] = useState("");
  // The desktop window reads the ASIAIR through its own host. Elsewhere the phone connection is used.
  const desktop = isDesktopWindow();
  const [host, setHost] = useState<HostAsiair | null>(null);
  useEffect(() => {
    if (!desktop) return;
    let alive = true;
    const poll = () => hostAsiairStatus().then((h) => { if (alive) setHost(h); }).catch(() => { if (alive) setHost(null); });
    poll();
    const t = setInterval(poll, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [desktop]);
  const connected = desktop ? host?.state === "connected" : s.phase === "connected";

  useEffect(() => { if (!s.framePathsLoaded) void asiair.loadFramePaths(); }, []);
  useEffect(() => {
    if (!open || !connected) { setDirs(null); return; }
    let alive = true;
    (desktop ? hostAsiairBrowse(drive, folder) : asiair.browse(drive, folder))
      .then((r) => { if (alive) { setDirs(r.dirs); setFits(r.fits); setErr(""); } })
      .catch((e) => { if (alive) { setDirs([]); setFits(0); setErr((e as Error).message); } });
    return () => { alive = false; };
  }, [open, drive, folder, connected]);

  const drives: DriveId[] = connected && desktop
    ? ((host?.drives || []).map((d) => pickerDrive(d.id)).filter(Boolean) as DriveId[])
    : connected
    ? (presentDrives(s.shares).map((d) => driveOfShare(d.share)).filter(Boolean) as DriveId[])
    : DRIVE_IDS;

  function start(slot: FrameSlot) {
    const cur = s.framePaths[slot];
    setOpen(slot);
    setDrive(cur?.drive ?? driveOfShare(s.drive) ?? (drives[0] || "emmc"));
    setFolder(cur?.folder ?? DEFAULT_FOLDERS[slot][0]);
    setErr("");
  }
  async function use() {
    if (!open) return;
    try {
      await asiair.setFramePath(open, { drive, folder });
      setOpen(null);
    } catch (e) {
      setErr((e as Error).message);
    }
  }
  const up = () => setFolder(folder.split("/").slice(0, -1).join("/"));

  return (
    <View style={st.card} testID="frame-paths">
      <Text style={st.kicker}>WHERE YOUR FRAMES ARE</Text>
      <Text style={st.muted}>Pick the drive and folder for each frame type. Star Party reads only these; it never changes your ASIAIR.</Text>
      {FRAME_SLOTS.map((slot) => {
        const d = describeSlot(s.framePaths, slot, s.drive);
        const missing = s.missingPaths.includes(slot);
        return (
          <View key={slot} style={[st.row, open === slot && st.rowOn]} testID={`framepath-${slot}`}>
            <View style={{ flex: 1 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <Text style={st.slot}>{SLOT_LABEL[slot]}</Text>
                <Text style={[st.pill, d.isDefault ? st.pillDefault : st.pillChosen]}>{d.isDefault ? "Default" : "Chosen"}</Text>
              </View>
              <Text style={st.value} numberOfLines={2} testID={`framepath-value-${slot}`}>{d.drive} · {d.folder}</Text>
              {missing ? <Text style={st.warn}>That drive is not on the ASIAIR right now. Plug it in or pick another.</Text> : null}
            </View>
            <View style={{ alignItems: "flex-end", gap: 6 }}>
              <Pressable onPress={() => (open === slot ? setOpen(null) : start(slot))} testID={`framepath-change-${slot}`} accessibilityRole="button">
                <Text style={st.link}>{open === slot ? "Close" : "Change"}</Text>
              </Pressable>
              {!d.isDefault ? (
                <Pressable onPress={() => asiair.setFramePath(slot, null)} testID={`framepath-reset-${slot}`} accessibilityRole="button">
                  <Text style={st.linkMuted}>Use default</Text>
                </Pressable>
              ) : null}
            </View>
          </View>
        );
      })}
      {open ? (
        <View style={st.editor} testID="framepath-editor">
          <Text style={st.slot}>{SLOT_LABEL[open]}: drive</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 8 }}>
            {drives.map((id) => (
              <Pressable key={id} onPress={() => { setDrive(id); setFolder(""); }} style={[st.chip, drive === id && st.chipOn]} testID={`browse-drive-${id}`}
                accessibilityRole="radio" accessibilityState={{ checked: drive === id }}>
                <Text style={[st.chipText, drive === id && st.chipTextOn]}>{DRIVE_LABEL[id]}</Text>
              </Pressable>
            ))}
          </View>
          <Text style={[st.slot, { marginTop: 14 }]}>Folder</Text>
          {connected ? (
            <>
              <Text style={st.path} testID="browse-path">{DRIVE_LABEL[drive]} / {folder || "(drive root)"}</Text>
              {folder ? <Pressable onPress={up} style={st.dir} testID="browse-up"><Text style={st.dirText}>‹ Up one folder</Text></Pressable> : null}
              {(dirs ?? []).map((d) => (
                <Pressable key={d.path} onPress={() => setFolder(d.path)} style={st.dir} testID={`browse-dir-${d.name}`}>
                  <Text style={st.dirText}>{d.name}</Text><Text style={st.chev}>›</Text>
                </Pressable>
              ))}
              {dirs && !dirs.length ? <Text style={st.muted}>No folders inside.</Text> : null}
              <Text style={st.muted}>{fits} FITS file{fits === 1 ? "" : "s"} in this folder.</Text>
            </>
          ) : (
            <>
              <TextInput style={st.input} value={folder} onChangeText={setFolder} autoCapitalize="none" autoCorrect={false}
                placeholder={DEFAULT_FOLDERS[open][0]} placeholderTextColor={colors.ink3} testID="framepath-folder-input" />
              <Text style={st.muted}>Connect to your ASIAIR to browse its folders, or type the path (for example Autorun/Dark).</Text>
            </>
          )}
          {err ? <Text style={st.warn}>{err}</Text> : null}
          <Pressable onPress={use} style={st.primary} testID="browse-use" accessibilityRole="button">
            <Text style={st.primaryText}>Use {DRIVE_LABEL[drive]} / {folder || "(drive root)"}</Text>
          </Pressable>
        </View>
      ) : null}
      {s.framePathsDirty ? <Text style={st.muted} testID="framepath-unsynced">Saved on this phone. It syncs to your account when you are back online.</Text> : null}
    </View>
  );
}

const st = {
  card: { backgroundColor: colors.surf, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 14, marginTop: 10 },
  kicker: { color: colors.pri2, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15 },
  muted: { color: colors.ink2, fontFamily: font.r, fontSize: 13, marginTop: 6 },
  row: { flexDirection: "row" as const, gap: 10, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line, marginTop: 6 },
  rowOn: { backgroundColor: colors.surf2 },
  slot: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  value: { color: colors.ink2, fontFamily: font.r, fontSize: 13, marginTop: 3 },
  pill: { fontFamily: font.b, fontSize: 10.5, paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, overflow: "hidden" as const },
  pillDefault: { color: colors.ink2, backgroundColor: colors.surf3 },
  pillChosen: { color: colors.acc, backgroundColor: colors.accBg },
  link: { color: colors.pri2, fontFamily: font.sb, fontSize: 14 },
  linkMuted: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  warn: { color: colors.warn, fontFamily: font.r, fontSize: 13, marginTop: 4 },
  editor: { marginTop: 10, padding: 12, borderRadius: 14, backgroundColor: colors.bg2, borderWidth: 1, borderColor: colors.line },
  chip: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: 999, borderWidth: 1, borderColor: colors.line2 },
  chipOn: { backgroundColor: colors.navSel, borderColor: colors.pri },
  chipText: { color: colors.ink2, fontFamily: font.m, fontSize: 13 },
  chipTextOn: { color: colors.ink },
  path: { color: colors.ink, fontFamily: font.m, fontSize: 13, marginTop: 6 },
  dir: { flexDirection: "row" as const, justifyContent: "space-between" as const, paddingVertical: 10, paddingHorizontal: 10, marginTop: 6, borderRadius: 10, backgroundColor: colors.surf },
  dirText: { color: colors.ink, fontFamily: font.r, fontSize: 14 },
  chev: { color: colors.ink3, fontSize: 16 },
  input: { backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 10, padding: 10, marginTop: 6 },
  primary: { backgroundColor: colors.pri, borderRadius: 999, paddingVertical: 12, paddingHorizontal: 14, alignItems: "center" as const, marginTop: 12 },
  primaryText: { color: colors.priInk, fontFamily: font.b, fontSize: 14 },
};
