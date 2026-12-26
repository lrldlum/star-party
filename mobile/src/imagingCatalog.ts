import catalog from "./imaging-catalog.json";

export type CatalogKind = "nebula" | "galaxy" | "cluster";
export type CatalogFilter = "all" | "tonight" | "nebula" | "galaxy" | "cluster";

export type ImagingTarget = {
  id: string;
  designation: string;
  name: string;
  commonName: string;
  aliases: string[];
  ra: number;
  dec: number;
  type: string;
  kind: CatalogKind;
  mag: number;
  sizeArcmin: number;
  hint: string;
};

export const CATALOG_CREDIT = catalog.credit;
export const PHOTO_ROOT = catalog.photoRoot;
export const PHOTO_FALLBACK = catalog.fallback;
export const IMAGING_CATALOG: ImagingTarget[] = catalog.targets as ImagingTarget[];

export const CATALOG_FILTERS: { id: CatalogFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "tonight", label: "Tonight's Best" },
  { id: "nebula", label: "Nebulae" },
  { id: "galaxy", label: "Galaxies" },
  { id: "cluster", label: "Clusters" },
];

const norm = (value: string) => value.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const compact = (value: string) => norm(value).replace(/\s+/g, "");

export function catalogPhotoUrl(target: Pick<ImagingTarget, "id">): string {
  return `${PHOTO_ROOT}${target.id}.jpg`;
}

export function searchImagingCatalog(query: string, filter: CatalogFilter = "all", catalogRows = IMAGING_CATALOG): ImagingTarget[] {
  const rows = filter === "all" || filter === "tonight" ? catalogRows : catalogRows.filter((row) => row.kind === filter);
  const q = query.trim();
  if (!q) return rows;
  const key = norm(q);
  const packed = compact(q);
  return rows.filter((row) => {
    const hay = [row.id, row.designation, row.name, row.commonName, row.type, ...row.aliases];
    return hay.some((item) => {
      const n = norm(item);
      return n.includes(key) || compact(item).includes(packed);
    });
  });
}

export function catalogTargetById(id: string, catalogRows = IMAGING_CATALOG): ImagingTarget | undefined {
  const packed = compact(id);
  return catalogRows.find((row) => compact(row.id) === packed || compact(row.designation) === packed);
}
