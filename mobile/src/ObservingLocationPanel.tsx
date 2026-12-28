import { useState } from "react";
import { Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";
import {
  readGpsLocation,
  saveObservingLocation,
  searchPlaces,
  validCoord,
  type GeocodeHit,
  type ObservingLocation,
} from "./observingLocation";
import { clearForecastCache } from "./skyForecast";

export function ObservingLocationPanel({
  initial, onSaved,
}: {
  initial?: ObservingLocation | null;
  onSaved?: (location: ObservingLocation) => void;
}) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<GeocodeHit[]>([]);
  const [lat, setLat] = useState(initial ? String(initial.latitude) : "");
  const [lon, setLon] = useState(initial ? String(initial.longitude) : "");
  const [label, setLabel] = useState(initial?.label && initial.label !== "Saved site" ? initial.label : "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function persist(next: ObservingLocation) {
    setBusy(true);
    try {
      const saved = await saveObservingLocation(next);
      clearForecastCache();
      setLabel(saved.label);
      setLat(String(saved.latitude));
      setLon(String(saved.longitude));
      setNote("Saved");
      onSaved?.(saved);
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Could not save location.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScrollView style={styles.card} contentContainerStyle={styles.inner} testID="observing-location">
      <Text style={styles.title}>Observing Location</Text>
      <Text style={styles.muted} numberOfLines={1}>{label || initial?.label || "No observing site saved yet."}</Text>
      <TextInput
        value={label}
        onChangeText={setLabel}
        placeholder="Site label (city or dark-sky name)"
        placeholderTextColor={phone.muted}
        style={styles.input}
        testID="location-label"
      />
      <View style={styles.row}>
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="City or ZIP"
          placeholderTextColor={phone.muted}
          style={styles.input}
          testID="location-search"
        />
        <Pressable
          style={styles.btn}
          onPress={async () => {
            setBusy(true);
            try {
              setHits(await searchPlaces(query));
              setNote("");
            } catch {
              setNote("Search unavailable.");
            } finally {
              setBusy(false);
            }
          }}
          testID="location-search-go"
        >
          <Text style={styles.btnText}>Search</Text>
        </Pressable>
      </View>
      {hits.map((hit) => (
        <Pressable key={`${hit.label}-${hit.latitude}`} style={styles.hit} onPress={() => persist({ ...hit, source: "profile" })} testID="location-hit">
          <Text style={styles.hitText} numberOfLines={1}>{hit.label}</Text>
        </Pressable>
      ))}
      <View style={styles.row}>
        <TextInput value={lat} onChangeText={setLat} placeholder="Latitude" placeholderTextColor={phone.muted} style={styles.input} keyboardType="numbers-and-punctuation" testID="location-lat" />
        <TextInput value={lon} onChangeText={setLon} placeholder="Longitude" placeholderTextColor={phone.muted} style={styles.input} keyboardType="numbers-and-punctuation" testID="location-lon" />
      </View>
      <View style={styles.row}>
        <Pressable
          style={styles.btn}
          disabled={busy}
          onPress={() => {
            if (!validCoord(lat, lon)) { setNote("Enter a valid latitude and longitude."); return; }
            void persist({ label: label.trim() || "Custom site", latitude: Number(lat), longitude: Number(lon), source: "profile" });
          }}
          testID="location-save"
        >
          <Text style={styles.btnText}>Save coordinates</Text>
        </Pressable>
        <Pressable
          style={styles.ghost}
          disabled={busy}
          onPress={async () => {
            setBusy(true);
            const gps = await readGpsLocation({ prompt: true });
            setBusy(false);
            if (!gps) { setNote("Location permission was declined or GPS is unavailable."); return; }
            await persist({ ...gps, label: label.trim() || "Current location", source: "profile" });
          }}
          testID="location-gps"
        >
          <Text style={styles.ghostText}>Use Current Location</Text>
        </Pressable>
      </View>
      {note ? <Text style={styles.muted}>{note}</Text> : null}
    </ScrollView>
  );
}

const styles = themedSheet(() => ({
  card: { backgroundColor: phone.surface, borderRadius: 12, borderWidth: 1, borderColor: phone.line, maxHeight: 340 },
  inner: { padding: 12, gap: 8 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 15 },
  muted: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  row: { flexDirection: "row", gap: 8, alignItems: "center" },
  input: { flex: 1, minWidth: 0, height: 32, borderRadius: 8, paddingHorizontal: 8, backgroundColor: phone.selected, color: phone.ink, fontFamily: font.r, fontSize: 12 },
  btn: { height: 32, paddingHorizontal: 10, borderRadius: 16, backgroundColor: phone.amber, justifyContent: "center" },
  btnText: { color: phone.amberInk, fontFamily: font.b, fontSize: 12 },
  ghost: { height: 32, paddingHorizontal: 10, borderRadius: 16, borderWidth: 1, borderColor: phone.line, justifyContent: "center" },
  ghostText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  hit: { minHeight: 28, justifyContent: "center" },
  hitText: { color: phone.teal, fontFamily: font.sb, fontSize: 12 },
}));
