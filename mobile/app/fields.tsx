import { useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Image, ScrollView, StyleSheet, Text, View } from "react-native";
import { api } from "../src/api";
import { isDesktopHostShell } from "../src/hosting";
import { phone, phoneType, tabular } from "../src/phoneTokens";
import { font } from "../src/theme";
import { themedSheet } from "../src/themedStyles";

type Field = {
  id: number;
  name: string;
  preview_url?: string;
  accepted_count: number;
  total_exposure: number;
  contributor_count: number;
  status: string;
};

export default function Fields() {
  return isDesktopHostShell() ? <DesktopFields /> : <PhoneFields />;
}

function PhoneFields() {
  const [fields, setFields] = useState<Field[]>();
  const [failed, setFailed] = useState(false);

  useFocusEffect(useCallback(() => {
    let active = true;
    async function load() {
      try {
        const result = await api("/api/targets");
        if (active) { setFields(result.targets); setFailed(false); }
      } catch {
        if (active) { setFields([]); setFailed(false); }
      }

    }
    void load();
    const timer = setInterval(load, 5000);
    return () => { active = false; clearInterval(timer); };
  }, []));

  return (
    <ScrollView style={st.screen} contentContainerStyle={st.content} testID="phone-fields">
      <Text style={st.title} accessibilityRole="header">Fields</Text>
      <Text style={st.body}>Public masters built from contributed calibrated exposures.</Text>
      {failed ? <Text style={st.body}>Could not load public fields.</Text>
        : !fields ? <Text style={st.body}>Looking for fields…</Text>
        : !fields.length ? <Text style={st.body}>No fields yet. The first calibrated light opens one.</Text>
        : fields.map((field, i) => (
          <View key={field.id} style={[st.row, i < fields.length - 1 && st.sep]} testID={`field-${field.id}`}>
            {field.preview_url ? <Image source={{ uri: field.preview_url }} style={st.thumb} /> : <View style={st.thumb} />}
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={st.name} numberOfLines={1}>{field.name}</Text>
              <Text style={[st.meta, tabular]}>{field.accepted_count} subs · {(field.total_exposure / 3600).toFixed(2)} h · {field.contributor_count} imagers</Text>
              <Text style={st.meta}>{field.status}</Text>
            </View>
          </View>
        ))}
    </ScrollView>
  );
}

function DesktopFields() {
  const local = Boolean(document.querySelector('meta[name="starparty-local-host"]'));
  const [fields, setFields] = useState<Field[]>();
  const [failed, setFailed] = useState(false);

  useFocusEffect(useCallback(() => {
    if (local) return;
    let active = true;
    async function load() {
      try {
        const result = await api("/api/targets");
        if (active) { setFields(result.targets); setFailed(false); }
      } catch {
        if (active) { setFields([]); setFailed(false); }
      }

    }
    void load();
    const timer = setInterval(load, 5000);
    return () => { active = false; clearInterval(timer); };
  }, [local]));

  return <main className="sb-page sb-home sb-fields" data-testid="starboard-fields">
    <header>
      <h1>Fields in progress</h1>
      <p>Public masters built from contributed calibrated exposures.</p>
    </header>
    <section aria-label="Public fields">
      {local ? <p role="status">Public fields are unavailable on this Windows host.</p>
        : failed ? <p role="status">Could not load public fields.</p>
        : !fields ? <p role="status">Looking for fields…</p>
        : !fields.length ? <p role="status">No fields yet. The first calibrated light opens one.</p>
        : <div className="sb-field-rows">{fields.map((field) => <a className="sb-field-row" href={`/fields/${field.id}`} key={field.id}>
          {field.preview_url ? <img src={field.preview_url} alt="" /> : <span className="sb-field-tile" aria-hidden="true" />}
          <div>
            <strong>{field.name}</strong>
            <p>{field.accepted_count} subs · {(field.total_exposure / 3600).toFixed(2)} h · {field.contributor_count} imagers</p>
          </div>
          <span className="sb-field-badge">{field.status}</span>
        </a>)}</div>}
    </section>
  </main>;
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas },
  content: { padding: 20, paddingBottom: 40 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 28, lineHeight: 34, fontWeight: "700" },
  body: { color: phone.body, fontFamily: font.r, ...phoneType.body, marginTop: 6, marginBottom: 12 },
  row: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12 },
  sep: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  thumb: { width: 56, height: 56, borderRadius: 8, backgroundColor: phone.liveCanvas },
  name: { color: phone.ink, fontFamily: font.sb, fontSize: 16 },
  meta: { color: phone.muted, fontFamily: font.r, fontSize: 13, marginTop: 2 },
}));
