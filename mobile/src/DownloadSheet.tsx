// Download sheet: pick a format, then save/share the master, or Send to ASIAIR (FITS onto the member's own
// ASIAIR, StarParty/<party>/<target>/). "Download all" gets every available master as one zip, or sends every
// FITS master to the ASIAIR.
import { useState } from "react";
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { Modal, Pressable, Text, View } from "react-native";
import { asiair, useAsiair } from "./asiair/rn/controller";
import { type AsiairStorage, STORAGE_LABEL } from "./asiair/sendToAsiair";
import {
  asiairFilterName, DOWNLOAD_FORMATS, type DownloadFormat, type DownloadItem, downloadAllName, downloadAllUrl, downloadFileName, downloadUrl, rawLine, type RawSummary, zipContents,
} from "./downloads";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export type SheetTarget = { item: string; label: string } | { all: true };

type Props = {
  target: SheetTarget | null;
  onClose: () => void;
  server: string;
  partyId: string;
  partyName: string;
  targetName: string;
  headers: Record<string, string>;
  items: DownloadItem[];
  /** Raw light retention for this stack (plan step 12): shown on Download all. */
  raw?: RawSummary | null;
};

export function DownloadSheet({ target, onClose, server, partyId, partyName, targetName, headers, items, raw }: Props) {
  const [format, setFormat] = useState<DownloadFormat>("fits");
  const [storage, setStorage] = useState<AsiairStorage>("emmc");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const a = useAsiair();
  if (!target) return null;
  const all = "all" in target;
  const ready = items.filter((i) => i.available);
  const title = all ? "Download all masters" : `Download ${target.label}`;

  async function fetchTo(url: string, name: string) {
    const dest = new File(Paths.cache, name);
    if (dest.exists) dest.delete();
    return File.downloadFileAsync(url, dest, { headers });
  }

  async function download(share: boolean) {
    setBusy(share ? "share" : "save");
    setNote("");
    try {
      const fmt = DOWNLOAD_FORMATS.find((f) => f.key === format)!;
      const file = all
        ? await fetchTo(downloadAllUrl(server, partyId, format), downloadAllName(targetName, format))
        : await fetchTo(downloadUrl(server, partyId, (target as { item: string }).item, format), downloadFileName(targetName, (target as { item: string }).item, format));
      if (await Sharing.isAvailableAsync()) {
        await Sharing.shareAsync(file.uri, { mimeType: all ? "application/zip" : fmt.mime, dialogTitle: share ? "Share master" : "Save master", UTI: "public.data" });
      }
      setNote(`Saved ${file.name}`);
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Download failed.");
    } finally {
      setBusy(null);
    }
  }

  async function send() {
    setBusy("asiair");
    setNote("");
    try {
      const ids = all ? ready.map((i) => i.id) : [(target as { item: string }).item];
      const payload = [];
      for (const id of ids) {
        const f = await fetchTo(downloadUrl(server, partyId, id, "fits"), downloadFileName(targetName, id, "fits"));
        payload.push({ party: partyName, target: targetName, filter: asiairFilterName(id), date: new Date(), data: await f.bytes() });
      }
      const sent = await asiair.sendMasters(payload, storage);
      if (sent.length) setNote(`Sent ${sent.length} file${sent.length > 1 ? "s" : ""} to ${sent[0].share}/${sent[0].folder}`);
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Couldn't send to the ASIAIR.");
    } finally {
      setBusy(null);
    }
  }

  const p = a.send.progress;
  const pct = p && p.total ? Math.round((100 * p.written) / p.total) : 0;
  return (
    <Modal transparent animationType="slide" visible onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <Pressable style={s.scrim} onPress={onClose} accessibilityLabel="Close" />
      <View style={s.sheet} accessibilityViewIsModal>
        <View style={s.grab} />
        <Text style={s.title}>{title}</Text>
        <Text style={s.muted}>{all ? `${zipContents(items).text} · one zip; saved products included` : `${targetName} · ${partyName}`}</Text>
        {all && rawLine(raw) ? (
          <Text testID="raw-line" style={[s.rawLine, rawLine(raw)!.tone === "warn" && s.rawWarn]}>{rawLine(raw)!.text}</Text>
        ) : null}
        <Text style={s.label}>Format</Text>
        {DOWNLOAD_FORMATS.map((f) => (
          <Pressable key={f.key} style={[s.opt, format === f.key && s.optOn]} onPress={() => setFormat(f.key)}
            accessibilityRole="radio" accessibilityState={{ checked: format === f.key }}>
            <View style={[s.radio, format === f.key && s.radioOn]} />
            <View style={{ flex: 1 }}>
              <Text style={s.optText}>{f.label}{f.key === "fits" ? " · default" : ""}</Text>
              <Text style={s.optDetail}>{f.detail}</Text>
            </View>
          </Pressable>
        ))}
        <View style={s.actions}>
          <Pressable style={[s.primary, !!busy && s.dim]} disabled={!!busy} onPress={() => download(false)} accessibilityRole="button">
            <Text style={s.primaryText}>{busy === "save" ? "Downloading…" : all ? "Download all (zip)" : "Download"}</Text>
          </Pressable>
          <Pressable style={[s.ghost, !!busy && s.dim]} disabled={!!busy} onPress={() => download(true)} accessibilityRole="button">
            <Text style={s.ghostText}>Share</Text>
          </Pressable>
        </View>
        <View style={s.divider} />
        <Text style={s.label}>Send to my ASIAIR</Text>
        <Text style={s.optDetail}>FITS into StarParty/{partyName}/{targetName}/ · never overwrites (adds _2, _3…) · phone must be on your ASIAIR's Wi-Fi</Text>
        <View style={s.seg}>
          {(["emmc", "usb"] as const).map((k) => (
            <Pressable key={k} style={[s.segBtn, storage === k && s.segOn]} onPress={() => setStorage(k)} accessibilityRole="radio" accessibilityState={{ checked: storage === k }}>
              <Text style={[s.segText, storage === k && s.segTextOn]}>{k === "emmc" ? "Internal (eMMC)" : "USB / SD"}</Text>
            </Pressable>
          ))}
        </View>
        <Pressable style={[s.ghostWide, (!!busy || a.phase !== "connected") && s.dim]} disabled={!!busy || a.phase !== "connected"} onPress={send} accessibilityRole="button">
          <Text style={s.ghostText}>{busy === "asiair" ? `Sending… ${pct}%` : a.phase === "connected" ? `Send ${all ? "all FITS" : "FITS"} to ASIAIR · ${STORAGE_LABEL[storage]}` : "Connect your ASIAIR to send"}</Text>
        </Pressable>
        {a.send.active && p ? <View style={s.track}><View style={[s.fill, { width: `${pct}%` }]} /></View> : null}
        {a.send.error ? <Text style={s.err}>{a.send.error}</Text> : null}
        {note ? <Text style={s.ok}>{note}</Text> : null}
      </View>
    </Modal>
  );
}

const s = themedSheet(() => ({
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,.55)" },
  sheet: { backgroundColor: colors.glass2, borderTopLeftRadius: 22, borderTopRightRadius: 22, padding: 18, paddingBottom: 34, borderColor: colors.line, borderWidth: 1 },
  grab: { alignSelf: "center", width: 44, height: 5, borderRadius: 3, backgroundColor: colors.line, marginBottom: 10 },
  title: { color: colors.ink, fontSize: 20, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 4 },
  label: { color: colors.muted, fontFamily: font.b, marginTop: 14, marginBottom: 6 },
  rawLine: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 8 },
  rawWarn: { color: colors.amber },
  opt: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 56, paddingHorizontal: 12, borderRadius: 12, borderWidth: 1, borderColor: colors.line, marginBottom: 6 },
  optOn: { borderColor: colors.amber },
  radio: { width: 18, height: 18, borderRadius: 9, borderWidth: 2, borderColor: colors.muted },
  radioOn: { borderColor: colors.amber, backgroundColor: colors.amber },
  optText: { color: colors.ink, fontFamily: font.sb },
  optDetail: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 2 },
  actions: { flexDirection: "row", gap: 10, marginTop: 10 },
  primary: { flex: 1, minHeight: 52, borderRadius: 26, backgroundColor: colors.amber, alignItems: "center", justifyContent: "center" },
  primaryText: { color: colors.amberInk, fontFamily: font.b, fontSize: 16 },
  ghost: { minHeight: 52, borderRadius: 26, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center", paddingHorizontal: 18 },
  ghostWide: { minHeight: 52, borderRadius: 26, borderWidth: 1, borderColor: colors.teal, alignItems: "center", justifyContent: "center", paddingHorizontal: 12, marginTop: 8 },
  ghostText: { color: colors.teal, fontFamily: font.sb, fontSize: 15 },
  dim: { opacity: 0.5 },
  divider: { height: 1, backgroundColor: colors.line, marginTop: 16 },
  seg: { flexDirection: "row", backgroundColor: colors.field, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, padding: 4, marginTop: 8 , fontSize: 16},
  segBtn: { flex: 1, minHeight: 44, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.amber },
  segText: { color: colors.muted, fontFamily: font.sb },
  segTextOn: { fontFamily: font.r, color: colors.amberInk },
  track: { height: 6, borderRadius: 3, backgroundColor: colors.line, overflow: "hidden", marginTop: 8 },
  fill: { height: 6, backgroundColor: colors.teal },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 8 },
  ok: { fontFamily: font.r, color: colors.teal, marginTop: 8 },
}));
