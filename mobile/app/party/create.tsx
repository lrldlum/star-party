import { Link, useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { api } from "../../src/api";
import { browserFileForm } from "../../src/asiair/uploadQueue";
import { parseRaDec } from "../../src/coords";
import { HostReadinessPanel } from "../../src/HostReadinessPanel";
import { HOST_MODE_MOBILE_2P, HOST_MODE_PC, hostModeChoices, isDesktopHostShell, type HostMode } from "../../src/hosting";
import { classifyHostReadiness, loadHostReadiness, type HostHardwareReadiness, type HostReadiness } from "../../src/hostReadiness";
import { MobileHostGuide } from "../../src/MobileHostGuide";
import { TargetSearch } from "../../src/TargetSearch";
import { phone, phoneType } from "../../src/phoneTokens";
import { font } from "../../src/theme";
import { PrimaryButton } from "../../src/v5/ui";
import { cleanName, NAME_MAX } from "../../src/partyName";
import { createParty } from "../../src/parties";
import { fromLocalInput, scheduleError } from "../../src/partySchedule";
import { SessionScheduleFields } from "../../src/SessionScheduleFields";
import type { PartyVisibility, TargetCard, TargetPick } from "../../src/parties";
import { locationSectionState, observingLocationFromUser, radiusSliderState } from "../../src/createPartyLocation";
import { TargetCatalogPicker } from "../../src/TargetCatalogPicker";
import { applyCatalogSelection } from "../../src/targetSelection";
import type { ImagingTarget } from "../../src/imagingCatalog";
import { distanceBands, message, SaveObservingLocation, TargetIllustration, usePartyResource } from "../../src/starboardParties";
import { HostReadinessCallout } from "../../src/HostReadinessBanner";

const visibilityOptions = [
  { value: "public", title: "Public", detail: "Discoverable by any user" },
  { value: "unlisted", title: "Unlisted", detail: "Open by party number or invite" },
  { value: "invite", title: "Private", detail: "Open by party number or invite. Host approval required." },
] as const;

const steps = ["Party details", "Target", "Voting", "Equipment", "Review"];
const radiusChoices = [0, ...distanceBands];

type SavedRig = { id: number; name: string; is_default: boolean; computed: { label: string } };
const loadSetup = async () => {
  const [{ user }, { rigs }] = await Promise.all([api("/api/me"), api("/api/me/rigs")]);
  return { location: observingLocationFromUser(user), rigs: rigs as SavedRig[] };
};
const loadReadiness = async () => {
  const body = await api("/api/host/stacking");
  if (!body?.applicable) return null;
  return classifyHostReadiness(body) as HostReadiness;
};

function CreateParty() {
  const router = useRouter();
  const preset = useLocalSearchParams<{ name?: string; ra?: string; dec?: string }>();
  const heading = useRef<HTMLHeadingElement>(null);
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const setup = usePartyResource(loadSetup);
  const [radius, setRadius] = useState(0);
  const [rigId, setRigId] = useState("");
  const [hostMode, setHostMode] = useState<HostMode>(HOST_MODE_PC);
  const [visibility, setVisibility] = useState<PartyVisibility>("public");
  const [approval, setApproval] = useState(false);
  const [results, setResults] = useState<TargetCard[] | null>(null);
  const [picked, setPicked] = useState<TargetCard | null>(null);
  const [manual, setManual] = useState("");
  const [ra, setRa] = useState("");
  const [dec, setDec] = useState("");
  const [target, setTarget] = useState<TargetPick>({});
  const [voting, setVoting] = useState(false);
  const [searching, setSearching] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState<HostHardwareReadiness | null>(null);
  const [readyError, setReadyError] = useState("");
  useEffect(() => {
    let cancelled = false;
    loadHostReadiness()
      .then((body) => { if (!cancelled) setReady(body); })
      .catch((err) => { if (!cancelled) setReadyError(err instanceof Error ? err.message : "Could not check this computer."); });
    return () => { cancelled = true; };
  }, []);
  const [startLocal, setStartLocal] = useState("");
  const [endLocal, setEndLocal] = useState("");
  useEffect(() => {
    const presetRa = Number(preset.ra);
    const presetDec = Number(preset.dec);
    const presetName = typeof preset.name === "string" ? preset.name : "";
    if (!presetName || !Number.isFinite(presetRa) || !Number.isFinite(presetDec)) return;
    setPicked({ name: presetName, designation: presetName, aliases: [], common_name: null, ra: presetRa, dec: presetDec, type: null, size_arcmin: null, source: "catalog" });
  }, [preset.name, preset.ra, preset.dec]);
  const readiness = usePartyResource(loadReadiness);

  const locationUi = locationSectionState(setup);
  const slider = radiusSliderState({ visibility, setup, radiusIndex: radius, radiusChoices });
  const selectedRadius = slider.enabled ? slider.miles : 0;
  const rigName = setup.data?.rigs.find((rig) => String(rig.id) === rigId)?.name;
  const radiusLabel = slider.label;
  const selectedCatalogId = picked?.designation?.replace(/\s+/g, "") ?? null;

  function go(next: number) {
    setError("");
    setStep(next);
    requestAnimationFrame(() => heading.current?.focus());
  }

  async function useSolvedFile(file: File) {
    setSearching(true);
    setError("");
    setResults(null);
    try {
      const found = await api("/api/targets/from-header", { method: "POST", body: browserFileForm(file) });
      const card: TargetCard = found.catalog ?? {
        name: found.name, designation: null, aliases: [], common_name: null, ra: found.ra, dec: found.dec,
        type: null, size_arcmin: null, source: "coordinates",
      };
      setPicked(card);
      setManual(card.name);
      setRa(String(found.ra));
      setDec(String(found.dec));
      setResults([card]);
    } catch (err) {
      setError(message(err, "Could not read coordinates from that sub."));
    } finally {
      setSearching(false);
    }
  }

  function pickCatalogTarget(item: ImagingTarget) {
    const next = applyCatalogSelection(item);
    setPicked(next.picked);
    setManual(next.manual);
    setRa(next.ra);
    setDec(next.dec);
    setError("");
  }

  function useTarget() {
    if (picked) {
      setTarget({ name: picked.name, ra: picked.ra, dec: picked.dec });
    } else if (ra.trim() || dec.trim()) {
      const parsed = parseRaDec(ra, dec);
      if ("error" in parsed) { setError(parsed.error); return; }
      setTarget({ name: manual.trim() || undefined, ...parsed });
    } else {
      setTarget({ name: manual.trim() || undefined });
      if (!manual.trim()) setVoting(true);
    }
    go(2);
  }

  async function launch() {
    const when = scheduleError(startLocal, endLocal);
    if (when) { setError(when); return; }
    setBusy(true);
    setError("");
    try {
      const party = await createParty(target.name || target.ra !== undefined ? target : null, voting, cleanName(name), {
        visibility,
        join_approval: approval || visibility === "invite",
        discovery_radius_miles: selectedRadius || undefined,
        reference_rig_id: rigId ? Number(rigId) : undefined,
        max_rigs: ready?.max_party_size,
        host_mode: hostMode,
        session_starts_at: fromLocalInput(startLocal),
        session_ends_at: fromLocalInput(endLocal),
      });
      router.replace(party.status === "voting"
        ? { pathname: "/party/vote", params: { id: String(party.id) } }
        : { pathname: "/party/[id]", params: { id: String(party.id) } });
    } catch (err) {
      setError(message(err, "Could not create the party."));
    } finally {
      setBusy(false);
    }
  }

  return <main className="sb-page sb-party-page" data-testid="starboard-create">
    <header><h1>Create a Star Party</h1><p>Set up a collaborative imaging session.</p></header>
    <HostReadinessCallout readiness={readiness.data ?? null} />
    <ol className="sb-steps" aria-label="Setup progress">{steps.map((label, index) =>
      <li key={label} aria-current={step === index ? "step" : undefined}><span>{index + 1}</span>{label}</li>)}</ol>
    <div className="sb-create-grid">
      <section className="sb-party-panel">
        <h2>I want to be a host</h2>
        <HostReadinessPanel ready={ready} error={readyError} />
        <h2 ref={heading} tabIndex={-1}>{steps[step]}</h2>
        {step === 0 && <>
          <p>Define your party and who can join.</p>
          <fieldset data-testid="host-mode-selection"><legend>Hosting mode</legend>
            {hostModeChoices(true).map((choice) => <label className="sb-radio-card" key={choice.mode}>
              <input type="radio" name="host-mode" value={choice.mode} checked={hostMode === choice.mode} onChange={() => setHostMode(choice.mode)} />
              <span><strong>{choice.title}</strong><small>{choice.detail}</small></span>
            </label>)}
          </fieldset>
          <label>Party name<input maxLength={NAME_MAX} value={name} onChange={(event) => setName(event.target.value)} placeholder="Name your imaging session" /></label>
          <fieldset><legend>Visibility</legend>
            {visibilityOptions.map(({ value, title, detail }) => <label className="sb-radio-card" key={value}>
              <input type="radio" name="visibility" value={value} checked={visibility === value} onChange={() => setVisibility(value)} />
              <span><strong>{title}</strong><small>{detail}</small></span>
            </label>)}
          </fieldset>
          <label className="sb-check"><input type="checkbox" disabled={visibility === "invite"} checked={visibility === "invite" || approval} onChange={(event) => setApproval(event.target.checked)} /> Require host approval</label>
          <SessionScheduleFields web start={startLocal} end={endLocal} onStart={setStartLocal} onEnd={setEndLocal} />
        </>}
        {step === 1 && <>
          <p>Pick a target visually, search the target catalog, or type a custom name and coordinates.</p>
          <TargetCatalogPicker
            latitude={setup.data?.location?.latitude}
            longitude={setup.data?.location?.longitude}
            locationReady={!!setup.data?.location}
            selectedId={selectedCatalogId}
            onPick={pickCatalogTarget}
            onLocationSaved={setup.refresh}
          />
          {searching && <p role="status">Reading the plate-solved sub…</p>}
          {results && results.length > 0 && <fieldset><legend>Target from plate-solved sub</legend>
            {results.map((item) => <label className="sb-radio-card sb-catalog-result" key={`${item.designation ?? item.name}-${item.ra}`}>
              <input type="radio" name="target" checked={picked === item} onChange={() => setPicked(item)} />
              <TargetIllustration name={item.designation || item.name} />
              <span><strong>{item.name}</strong><small>{[item.type, item.constellation, `RA ${item.ra.toFixed(2)}°`, `Dec ${item.dec.toFixed(2)}°`].filter(Boolean).join(" · ")}</small></span>
            </label>)}
          </fieldset>}
          <label>Plate-solved sub<input type="file" accept=".fits,.fit,.fts,.xisf,.tif,.tiff,application/octet-stream" data-testid="target-from-sub"
            onChange={(event) => { const file = event.target.files?.[0]; if (file) void useSolvedFile(file); }} /></label>
          <p>If the catalog does not have it, type a name plus RA and Dec. A plate-solved sub fills those from its header. No preview photo means the catalog has no illustration for that object.</p>
          <label>Catalog name or custom target name<input value={manual} maxLength={120} onChange={(event) => { setPicked(null); setManual(event.target.value); }} /></label>
          <div className="sb-coordinate-row">
            <label>Right ascension<input value={ra} onChange={(event) => { setPicked(null); setRa(event.target.value); }} placeholder="83.82 or 05h35m17s" /></label>
            <label>Declination<input value={dec} onChange={(event) => { setPicked(null); setDec(event.target.value); }} placeholder="−5.39" /></label>
          </div>
          {picked && <p role="status" data-testid="selected-target">Selected {picked.name} · RA {picked.ra.toFixed(2)}° · Dec {picked.dec.toFixed(2)}°</p>}
          <p>Leave the target blank to start with an open ballot.</p>
        </>}
        {step === 2 && <>
          <p>Start imaging the selected target or let participants vote.</p>
          <label className="sb-check"><input type="checkbox" checked={voting} disabled={!target.name && target.ra === undefined} onChange={(event) => setVoting(event.target.checked)} /> Open voting before imaging</label>
        </>}
        {step === 3 && <>
          <p>Choose a saved rig to set the reference field of view for equipment matching.</p>
          {setup.error ? <><p role="alert">{setup.error}</p><button className="sb-button" onClick={setup.refresh}>Retry loading rigs</button></> :
            !setup.data ? <p role="status">Loading imaging rigs…</p> : <>
              <label htmlFor="sb-reference-rig">Reference imaging rig</label>
              <select id="sb-reference-rig" value={rigId} onChange={(event) => setRigId(event.target.value)}>
                <option value="">Use my active rig when available</option>
                {setup.data.rigs.map((rig) => <option key={rig.id} value={rig.id}>{rig.name}{rig.is_default ? " (active)" : ""} · {rig.computed.label}</option>)}
              </select>
              {!setup.data.rigs.length && <p>No saved rigs. You can continue and add one from My Equipment.</p>}
              <Link className="sb-button" href="/profile">Manage saved rigs</Link>
            </>}
        </>}
        {step === 4 && <dl className="sb-summary">
          <dt>Hosting mode</dt><dd>{hostModeChoices(true).find((choice) => choice.mode === hostMode)?.title}</dd>
          <dt>Party name</dt><dd>{cleanName(name) || "Generated by Star Party"}</dd>
          <dt>Visibility</dt><dd>{visibilityOptions.find((item) => item.value === visibility)?.title}</dd>
          <dt>Join approval</dt><dd>{approval || visibility === "invite" ? "Required" : "Open joining"}</dd>
          <dt>Club night</dt><dd>{startLocal ? `${startLocal.replace("T", " ")}${endLocal ? ` – ${endLocal.replace("T", " ")}` : ""}` : "Starts immediately"}</dd>
          <dt>Target</dt><dd>{target.name || (target.ra !== undefined ? `RA ${target.ra}° · Dec ${target.dec}°` : "To be decided")}</dd>
          <dt>Wrong-target check</dt><dd>Lights must be centered within about half the reference rig’s field of view, plus a small margin. A frame of a different object is rejected and not stacked. A mosaic panel is flagged. A light with no coordinates is stacked and marked with a warning.</dd>
          <dt>Voting</dt><dd>{voting ? "Open a ballot" : "Start imaging"}</dd>
          <dt>Discovery radius</dt><dd>{visibility === "public" ? radiusLabel : "Invite access"}</dd>
          <dt>Observing location</dt><dd>{locationUi.kind === "saved" ? locationUi.detail : locationUi.kind === "missing" ? "Not saved" : locationUi.detail}</dd>
          <dt>Reference rig</dt><dd>{rigName || "Active rig when available"}</dd>
          <dt>Host tier</dt><dd>{ready ? `${ready.tier_label} · up to ${ready.max_party_size} imaging members` : "Checking hardware…"}</dd>
        </dl>}
        {error && <p role="alert">{error}</p>}
      </section>
      <aside className="sb-party-aside">
        <section className="sb-party-panel">
          <h2>Geographic radius</h2>
          <p>Set the maximum distance for public discovery. Invite access follows party visibility.</p>
          <div className={slider.enabled ? "sb-radius-block" : "sb-radius-block is-disabled"}>
            <label className="sb-radius-label" htmlFor="sb-radius">Discovery radius <output htmlFor="sb-radius">{radiusLabel}</output></label>
            <input id="sb-radius" type="range" min={0} max={radiusChoices.length - 1} step={1}
              value={slider.value} disabled={!slider.enabled} aria-valuetext={radiusLabel}
              aria-disabled={!slider.enabled} aria-describedby={slider.disabledReason ? "sb-radius-reason" : undefined}
              onInput={(event) => setRadius(Number(event.currentTarget.value))}
              onChange={(event) => setRadius(Number(event.currentTarget.value))} />
            <div className="sb-radius-ticks" aria-hidden="true">{radiusChoices.map((miles) => <span key={miles}>{miles ? miles + " mi" : "Any"}</span>)}</div>
          </div>
          {slider.disabledReason && <p id="sb-radius-reason" className="sb-radius-reason" role="status">{slider.disabledReason}</p>}
          <div className="sb-observing-location" data-testid="create-observing-location">
            <h3>{locationUi.heading}</h3>
            {locationUi.kind === "error" ? <>
              <p role="alert">{locationUi.detail}</p>
              <button className="sb-button" type="button" onClick={setup.refresh}>Retry</button>
            </> : locationUi.kind === "loading" ? <p role="status">{locationUi.detail}</p> : locationUi.kind === "saved" ? <>
              <p>{locationUi.detail}</p>
              <SaveObservingLocation key={`${setup.data?.location?.latitude},${setup.data?.location?.longitude}`}
                onSaved={setup.refresh} initialLatitude={setup.data?.location?.latitude}
                initialLongitude={setup.data?.location?.longitude} summary={locationUi.changeLabel} submitLabel="Update location" />
            </> : <>
              <p>{locationUi.detail}</p>
              <SaveObservingLocation onSaved={setup.refresh} startOpen />
            </>}
          </div>
        </section>
        <section className="sb-party-panel">
          <h2>Setup summary</h2>
          <dl className="sb-summary">
            <dt>Participants</dt><dd>{visibilityOptions.find((item) => item.value === visibility)?.title}</dd>
            <dt>Target</dt><dd>{target.name || picked?.name || (target.ra !== undefined ? "Manual coordinates" : "To be selected")}</dd>
            <dt>Equipment</dt><dd>{rigName || "Active rig when available"}</dd>
            <dt>Observing location</dt><dd>{locationUi.kind === "saved" ? locationUi.detail : locationUi.kind === "missing" ? "Not saved" : locationUi.detail}</dd>
            <dt>Max party size</dt><dd>{ready ? `${ready.max_party_size} · ${ready.tier_label}` : "Checking hardware…"}</dd>
          </dl>
        </section>
      </aside>
    </div>
    <footer className="sb-party-actions">
      {step === 0 ? <Link className="sb-button" href="/party">Cancel</Link> : <button className="sb-button" disabled={busy} onClick={() => go(step - 1)}>Back</button>}
      <button className="sb-button sb-primary" disabled={busy} onClick={() => {
        if (step === 1) useTarget();
        else if (step === 4) void launch();
        else go(step + 1);
      }}>{step === 4 ? (busy ? "Creating…" : "Create Party") : `Next: ${step === 0 ? "Select Target" : steps[step + 1]} →`}</button>
    </footer>
  </main>;
}

function PhoneCreateParty() {
  const router = useRouter();
  const [mode, setMode] = useState<HostMode>(HOST_MODE_MOBILE_2P);
  const [name, setName] = useState("");
  const [picked, setPicked] = useState<{ t: TargetPick; label: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choices = hostModeChoices(false);

  async function launch(voting = false) {
    setBusy(true);
    setError("");
    try {
      const party = await createParty(voting ? null : picked?.t ?? null, voting, cleanName(name) || undefined, { host_mode: mode });
      router.replace(party.status === "voting"
        ? { pathname: "/party/vote", params: { id: String(party.id) } }
        : { pathname: "/party/[id]", params: { id: String(party.id) } });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the party.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScrollView style={{ flex: 1, backgroundColor: phone.canvas }} contentContainerStyle={{ padding: 16, gap: 12 }} testID="phone-create-party">
      <Text style={{ color: phone.ink, fontFamily: font.b, ...phoneType.heading }}>Create a Star Party</Text>
      <Text style={{ color: phone.body, ...phoneType.body, fontFamily: font.r }}>Choose how this session is hosted.</Text>
      <View testID="host-mode-selection" style={{ gap: 8 }}>
        {choices.map((choice) => (
          <Pressable
            key={choice.mode}
            testID={`host-mode-${choice.mode}`}
            onPress={() => setMode(choice.mode)}
            style={{
              padding: 14, borderRadius: 14, borderWidth: 1,
              borderColor: mode === choice.mode ? phone.teal : phone.line,
              backgroundColor: phone.surface, gap: 4,
            }}
          >
            <Text style={{ color: phone.ink, fontFamily: font.sb, fontSize: 16 }}>{mode === choice.mode ? "● " : "○ "}{choice.title}</Text>
            <Text style={{ color: phone.body, fontFamily: font.r, fontSize: 14 }}>{choice.detail}</Text>
          </Pressable>
        ))}
      </View>
      {mode === HOST_MODE_MOBILE_2P ? <MobileHostGuide compact={false} /> : null}
      {mode === HOST_MODE_PC ? (
        <Text testID="pc-host-required" style={{ color: phone.body, fontFamily: font.r }}>
          Start a PC / GPU party on the computer running Star Party.
        </Text>
      ) : (
        <>
          {picked ? (
            <View style={{ gap: 8 }}>
              <Text style={{ color: phone.ink, fontFamily: font.sb }}>{picked.label}</Text>
              <Pressable onPress={() => setPicked(null)}><Text style={{ color: phone.teal, fontFamily: font.sb }}>Change target</Text></Pressable>
              <TextInput
                value={name}
                onChangeText={setName}
                maxLength={NAME_MAX}
                placeholder="Party name (optional)"
                placeholderTextColor={phone.muted}
                testID="party-name-input"
                style={{ minHeight: 48, borderRadius: 12, borderWidth: 1, borderColor: phone.line, paddingHorizontal: 12, color: phone.ink }}
              />
              <PrimaryButton title={busy ? "Starting…" : "Start 2-person party"} onPress={() => launch(false)} busy={busy} testID="create-submit" />
            </View>
          ) : (
            <TargetSearch busy={busy} cta="Use this target" onPick={(t, label) => setPicked({ t, label })} />
          )}
          <Pressable onPress={() => launch(true)} disabled={busy} testID="create-vote" style={{ alignItems: "center", paddingVertical: 10 }}>
            <Text style={{ color: phone.teal, fontFamily: font.sb }}>Let us vote on a target instead</Text>
          </Pressable>
        </>
      )}
      {error ? <Text accessibilityRole="alert" style={{ color: "#FF8A7A" }}>{error}</Text> : null}
    </ScrollView>
  );
}

export default function CreatePartyScreen() {
  if (isDesktopHostShell()) return <CreateParty />;
  return <PhoneCreateParty />;
}
