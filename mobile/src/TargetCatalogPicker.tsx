import { useEffect, useMemo, useState } from "react";
import {
  CATALOG_CREDIT,
  CATALOG_FILTERS,
  PHOTO_FALLBACK,
  catalogPhotoUrl,
  searchImagingCatalog,
  type CatalogFilter,
  type ImagingTarget,
} from "./imagingCatalog";
import { tonightBest } from "./tonightTargets";

function CatalogPhoto({ target }: { target: ImagingTarget }) {
  const [src, setSrc] = useState(catalogPhotoUrl(target));
  return <img
    className="sb-catalog-photo"
    src={src}
    alt={`${target.designation} ${target.commonName}`}
    loading="lazy"
    onError={() => { if (src !== PHOTO_FALLBACK) setSrc(PHOTO_FALLBACK); }}
  />;
}

export function TargetCatalogPicker({
  latitude,
  longitude,
  locationReady,
  selectedId,
  onPick,
  onLocationSaved,
}: {
  latitude?: number | null;
  longitude?: number | null;
  locationReady: boolean;
  selectedId?: string | null;
  onPick(target: ImagingTarget): void;
  /** Kept for callers; the location form lives once, in the Create page aside. */
  onLocationSaved?(): void;
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<CatalogFilter>(locationReady ? "tonight" : "all");
  useEffect(() => {
    if (locationReady) setFilter((current) => current === "all" ? "tonight" : current);
  }, [locationReady]);
  const tonight = useMemo(
    () => tonightBest({ latitude, longitude, when: new Date(), limit: 18 }),
    [latitude, longitude],
  );
  const tonightIds = useMemo(() => new Set(tonight.targets.map((row) => row.id)), [tonight]);
  const rows = useMemo(() => {
    const searched = searchImagingCatalog(query, filter === "tonight" ? "all" : filter);
    if (filter !== "tonight") return searched;
    if (!tonight.ok) return [];
    return tonight.targets.filter((row) => searched.some((item) => item.id === row.id));
  }, [query, filter, tonight]);

  return <div className="sb-target-picker" data-testid="target-catalog-picker">
    <div className="sb-catalog-toolbar">
      <label className="sb-catalog-search">Search the target catalog
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Orion, M42, NGC 7000, Andromeda"
          data-testid="catalog-search"
        />
      </label>
      <div className="sb-filter-chips" role="tablist" aria-label="Catalog filters">
        {CATALOG_FILTERS.map((chip) => (
          <button
            key={chip.id}
            type="button"
            role="tab"
            aria-selected={filter === chip.id}
            className="sb-chip"
            onClick={() => setFilter(chip.id)}
          >{chip.label}</button>
        ))}
      </div>
    </div>
    {filter === "tonight" && !tonight.ok && <div className="sb-location-prompt" data-testid="tonight-location-prompt">
      <p>Save an observing location to rank tonight's best targets from your latitude and longitude.</p>
      <p className="sb-meta">Use the observing location form in the panel on the right.</p>
    </div>}
    {filter === "tonight" && tonight.ok && <p className="sb-meta" data-testid="tonight-best-status">
      Top {tonight.targets.length} imaging targets for tonight from your saved observing location.
    </p>}
    {filter !== "tonight" && !locationReady && <p className="sb-meta">
      Save an observing location to rank Tonight's Best. You can still browse the catalog.
    </p>}
    {filter === "tonight" && !tonight.ok ? null : rows.length === 0 ? <p role="status">{query.trim() ? "No catalog targets matched that search." : "No catalog targets in this view."}</p> :
      <div className="sb-target-grid" data-testid="catalog-grid">
        {rows.map((target) => {
          const selected = selectedId === target.id;
          const tonightRow = tonight.ok ? tonight.targets.find((row) => row.id === target.id) : undefined;
          return <button
            key={target.id}
            type="button"
            className={`sb-target-card${selected ? " is-selected" : ""}`}
            aria-pressed={selected}
            data-testid={`catalog-card-${target.id}`}
            onClick={() => onPick(target)}
          >
            <CatalogPhoto target={target} />
            <span className="sb-target-card-body">
              <strong>{target.designation}</strong>
              <span>{target.commonName}</span>
              <small>{target.type} · mag {target.mag} · {target.sizeArcmin}′</small>
              <small>{target.hint}</small>
              {tonightIds.has(target.id) && tonightRow && <small className="sb-good">
                {tonightRow.maxAltitude.toFixed(0)}° max · {tonightRow.hoursAbove30} h above 30°
              </small>}
            </span>
          </button>;
        })}
      </div>}
    <p className="sb-meta">{CATALOG_CREDIT}</p>
  </div>;
}
