// Recap card shown after Close Party, and on demand for a closed party.
import { useEffect, useRef, useState } from "react";
import { Image, Platform, Pressable, Text, View } from "react-native";
import { fetchRecapObjectUrl, recapFileName, recapPngPath, saveOrShareRecap } from "./recapShare";
import { colors, font, isDesktopStarboard } from "./theme";
import { getServer, getToken } from "./api";
import { NightEmergenceExport } from "./NightEmergenceExport";
import { themedSheet } from "./themedStyles";

type Props = {
  partyId: number | string;
  closed: boolean;
  targetName?: string | null;
  night?: boolean;
};

function palette(night: boolean) {
  if (night) {
    return { ink: "#ff0000", muted: "#fa0000", panel: "#210000", line: "#780000", accent: "#ff0000", on: "#100000" };
  }
  if (isDesktopStarboard()) {
    return { ink: "#f2f6fc", muted: "#a8b7ca", panel: "#111d2b", line: "#304257", accent: "#21dce8", on: "#080f1c" };
  }
  return { ink: colors.ink, muted: colors.ink3, panel: colors.surf, line: colors.line, accent: colors.pri, on: colors.priInk };
}

export function PartyRecapCard({ partyId, closed, targetName, night = false }: Props) {
  const tone = palette(night);
  const [uri, setUri] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const box = useRef<View>(null);

  useEffect(() => {
    if (!closed) {
      setUri(null);
      return;
    }
    let stop = false;
    let objectUrl: string | null = null;
    (async () => {
      try {
        if (Platform.OS === "web") {
          objectUrl = await fetchRecapObjectUrl(partyId);
          if (!stop) setUri(objectUrl);
        } else {
          const server = await getServer();
          const token = await getToken();
          const headers: Record<string, string> = {};
          if (token) headers.Authorization = `Bearer ${token}`;
          const FileSystem = await import("expo-file-system");
          const dest = new FileSystem.File(FileSystem.Paths.cache, recapFileName(partyId, targetName));
          if (dest.exists) dest.delete();
          const saved = await FileSystem.File.downloadFileAsync(server + recapPngPath(partyId), dest, { headers });
          if (!stop) setUri(saved.uri);
        }
        if (!stop) setError("");
        if (!stop && Platform.OS === "web") {
          requestAnimationFrame(() => {
            const node = (box.current as unknown as { scrollIntoView?: (opts: object) => void } | null);
            node?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
          });
        }
      } catch (failure) {
        if (!stop) setError(failure instanceof Error ? failure.message : "Could not load the recap card.");
      }
    })();
    return () => {
      stop = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [closed, partyId]);

  async function saveShare() {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await saveOrShareRecap(partyId, targetName, true);
      setNote("Recap card ready to save or share.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save the recap card.");
    } finally {
      setBusy(false);
    }
  }

  if (!closed) return null;
  return (
    <View ref={box} style={[styles.box, { backgroundColor: tone.panel, borderColor: tone.line }]} testID="party-recap-card">
      <Text style={[styles.kicker, { color: tone.accent }]}>Party Recap Card</Text>
      <Text style={[styles.muted, { color: tone.muted }]}>The final stack, integration, and contributor credits.</Text>
      {uri ? <Image source={{ uri }} style={styles.image} resizeMode="contain" accessibilityLabel="Party recap card" testID="party-recap-image" /> : null}
      <Pressable style={[styles.btn, { backgroundColor: tone.accent, borderColor: tone.accent }]} onPress={() => void saveShare()} disabled={busy} testID="party-recap-share" accessibilityRole="button">
        <Text style={[styles.btnText, { color: tone.on }]}>{busy ? "Preparing…" : "Save / Share"}</Text>
      </Pressable>
      {note ? <Text style={[styles.muted, { color: tone.muted }]} testID="party-recap-note">{note}</Text> : null}
      {error ? <Text style={[styles.muted, { color: tone.accent }]} testID="party-recap-error">{error}</Text> : null}
      <NightEmergenceExport partyId={partyId} targetName={targetName} night={night} />
    </View>
  );
}

const styles = themedSheet(() => ({
  box: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 8, marginTop: 12 },
  kicker: { fontFamily: font.b, fontSize: 13, letterSpacing: 0.6 },
  muted: { fontFamily: font.r, fontSize: 13, lineHeight: 18 },
  image: { width: "100%", aspectRatio: 1080 / 1350, borderRadius: 8, backgroundColor: "#080f1c" },
  btn: { minHeight: 44, borderRadius: 8, borderWidth: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: 12 },
  btnText: { fontFamily: font.b, fontSize: 14 },
}));
