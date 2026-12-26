import { Redirect, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { api } from "../src/api";
import { isDesktopHostShell } from "../src/hosting";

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
  return isDesktopHostShell() ? <DesktopFields /> : <Redirect href="/" />;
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
        if (active) setFailed(true);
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
