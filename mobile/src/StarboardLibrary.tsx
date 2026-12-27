import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { getServer, getToken } from "./api";
import { MASTER_KIND_LABEL, sortMasters } from "./calibrationStatus";
import { duration } from "./libraryUtils";
import { getLibrary, type LibraryMaster, type LibraryStack, type TargetMasterRow } from "./parties";
import { NightEmergenceExport } from "./NightEmergenceExport";

type Lib = Awaited<ReturnType<typeof getLibrary>>;

export function StarboardLibrary() {
  const router = useRouter();
  const [tab, setTab] = useState<"stacks" | "masters">("stacks");
  const [lib, setLib] = useState<Lib | null>(null);
  const [server, setServer] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    (async () => {
      setServer(await getServer());
      setToken(await getToken());
      try { setLib(await getLibrary()); }
      catch (failure) {
        setError(failure instanceof Error ? failure.message : "Could not load the library.");
        setLib({ stacks: [], masters: [], target_masters: [] });
      }
    })();
  }, []);

  const thumb = (url?: string | null) => (url ? server + url : "");
  const empty = !!lib && (tab === "stacks" ? !lib.stacks.length : !lib.masters.length && !lib.target_masters.length);

  return (
    <main className="sb-page sb-party-page sb-wave2" data-testid="starboard-library">
      <header className="sb-wave2-head">
        <div>
          <h1>Library</h1>
          <p>Finished stacks and master frames from your sessions.</p>
        </div>
        <div className="sb-view-tabs" role="tablist">
          <button className="sb-button" role="tab" aria-selected={tab === "stacks"} aria-pressed={tab === "stacks"} onClick={() => setTab("stacks")}>Stacks</button>
          <button className="sb-button" role="tab" aria-selected={tab === "masters"} aria-pressed={tab === "masters"} onClick={() => setTab("masters")}>Masters</button>
        </div>
      </header>
      {error ? <p role="alert">{error}</p> : null}
      {!lib ? <p role="status">Loading library…</p> : null}
      {empty ? <section className="sb-empty-card" data-testid="library-empty">
        <h2>{tab === "stacks" ? "No finished stacks yet" : "No masters yet"}</h2>
        <p>{tab === "stacks" ? "When a session finishes, its stack preview, integration time, and contributing rigs appear here." : "Close a party, then use Build final masters to publish wide and detail masters here."}</p>
      </section> : null}
      {lib && tab === "stacks" ? <div className="sb-library-grid">{lib.stacks.map((row) => <StackCard key={row.stack_id} row={row} thumb={thumb(row.thumb_url)} onOpen={row.party_id ? () => router.push({ pathname: "/party/[id]", params: { id: String(row.party_id) } }) : undefined} />)}</div> : null}
      {lib && tab === "masters" ? (
        <div className="sb-library-grid">
          {sortMasters(lib.masters).map((row, index) => <MasterCard key={`${row.stack_id}-${row.kind}-${index}`} row={row} thumb={thumb(row.thumb_url)} />)}
          {lib.target_masters.map((row) => <TargetCard key={`${row.target_id}-${row.channel}`} row={row} thumb={thumb(row.thumb_url)} />)}
        </div>
      ) : null}
    </main>
  );
}

function StackCard({ row, thumb, onOpen }: { row: LibraryStack; thumb: string; onOpen?: () => void }) {
  return (
    <article className="sb-library-card" data-testid={`lib-stack-${row.stack_id}`}>
      <div className="sb-library-thumb">{thumb ? <img src={thumb} alt="" /> : <span>No preview yet</span>}</div>
      <h2>{row.target || row.party_name}</h2>
      <p>{row.date ? new Date(row.date).toLocaleString() : "Date unavailable"}</p>
      <p>{duration(row.integration_s)} · {row.subs} subs</p>
      <p>{row.rig_names?.length ? row.rig_names.join(" · ") : `${row.rigs} contributing ${row.rigs === 1 ? "rig" : "rigs"}`}</p>
      <div className="sb-party-card-actions">
        {onOpen ? <button className="sb-button sb-secondary" type="button" onClick={onOpen}>View</button> : null}
        {row.share_url ? <a className="sb-button sb-amber" href={row.share_url} download>Export</a> : null}
        <NightEmergenceExport stackId={row.stack_id} partyId={row.party_id} targetName={row.target || row.party_name} compact />
      </div>
    </article>
  );
}

function MasterCard({ row, thumb }: { row: LibraryMaster; thumb: string }) {
  const downloads = row.downloads || {};
  return (
    <article className="sb-library-card" data-testid={`lib-master-${row.kind}`}>
      <div className="sb-library-thumb">{thumb ? <img src={thumb} alt="" /> : <span>{MASTER_KIND_LABEL[row.kind]}</span>}</div>
      <h2>{MASTER_KIND_LABEL[row.kind]}</h2>
      <p>{row.date ? new Date(row.date).toLocaleString() : "Date unavailable"}</p>
      <p>{row.frames ? `${row.frames} frames` : "Master built"}{row.exptime_s ? ` · ${row.exptime_s}s` : ""}</p>
      <p>{row.rig} · {row.party_name}</p>
      {downloads.fits || downloads.tiff || downloads.png || downloads.jpeg ? (
        <div className="sb-party-card-actions" data-testid={`lib-master-${row.kind}-downloads`}>
          {downloads.fits ? <a className="sb-button sb-amber" href={downloads.fits} download>FITS</a> : null}
          {downloads.tiff ? <a className="sb-button" href={downloads.tiff} download>TIFF</a> : null}
          {downloads.png ? <a className="sb-button" href={downloads.png} download>PNG</a> : null}
          {downloads.jpeg ? <a className="sb-button" href={downloads.jpeg} download>JPEG</a> : null}
        </div>
      ) : null}
    </article>
  );
}

function TargetCard({ row, thumb }: { row: TargetMasterRow; thumb: string }) {
  return (
    <article className="sb-library-card" data-testid={`lib-target-${row.target_id}-${row.channel}`}>
      <div className="sb-library-thumb">{thumb ? <img src={thumb} alt="" /> : <span>{row.channel}</span>}</div>
      <h2>{row.target ?? "Target"} · {row.channel}</h2>
      <p>{row.date ? new Date(row.date).toLocaleString() : "Date unavailable"}</p>
      <p>{duration(row.integration_s)} · {row.subs} subs</p>
      {row.fits_url ? <a className="sb-button sb-amber" href={row.fits_url} download>Download</a> : null}
    </article>
  );
}
