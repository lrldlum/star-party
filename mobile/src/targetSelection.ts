import type { TargetCard, TargetPick } from "./parties";
import type { ImagingTarget } from "./imagingCatalog";

export type Step2FormState = {
  picked: TargetCard | null;
  manual: string;
  ra: string;
  dec: string;
};

export function imagingTargetToCard(target: ImagingTarget): TargetCard {
  return {
    name: target.name,
    designation: target.designation,
    aliases: target.aliases,
    common_name: target.commonName,
    ra: target.ra,
    dec: target.dec,
    type: target.type,
    size_arcmin: target.sizeArcmin,
    source: "catalog",
  };
}

/** Fill the existing Step 2 fields from a catalog card tap. */
export function applyCatalogSelection(target: ImagingTarget): Step2FormState {
  return {
    picked: imagingTargetToCard(target),
    manual: target.name,
    ra: String(target.ra),
    dec: String(target.dec),
  };
}

export function targetPickFromForm(state: Step2FormState): TargetPick {
  if (state.picked) return { name: state.picked.name, ra: state.picked.ra, dec: state.picked.dec };
  return { name: state.manual.trim() || undefined };
}
