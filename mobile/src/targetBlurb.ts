/** Friendly catalog blurbs for spectators. Lookup is offline from the bundled extract. */

import catalog from "./spectatorCatalog.json";

export const LIVE_STACK_EXPLAINER = "The image gets clearer as more frames arrive.";

export const CUSTOM_TARGET_BLURB =
  "This is a custom sky target the party chose. Watch the live picture as more frames come in.";

type CatalogObject = {
  id: string;
  aliases: string[];
  name: string | null;
  type: string | null;
  constellation: string | null;
  distance_ly: number | null;
};

const OBJECTS = (catalog as { objects: CatalogObject[] }).objects;

const CONSTELLATIONS: Record<string, string> = {
  And: "Andromeda", Ant: "Antlia", Aps: "Apus", Aql: "Aquila", Aqr: "Aquarius", Ara: "Ara",
  Ari: "Aries", Aur: "Auriga", Boo: "Boötes", CMa: "Canis Major", CMi: "Canis Minor",
  CVn: "Canes Venatici", Cae: "Caelum", Cam: "Camelopardalis", Cap: "Capricornus",
  Car: "Carina", Cas: "Cassiopeia", Cen: "Centaurus", Cep: "Cepheus", Cet: "Cetus",
  Cha: "Chamaeleon", Cir: "Circinus", Cnc: "Cancer", Col: "Columba", Com: "Coma Berenices",
  CrA: "Corona Australis", CrB: "Corona Borealis", Crt: "Crater", Cru: "Crux", Crv: "Corvus",
  Cyg: "Cygnus", Del: "Delphinus", Dor: "Dorado", Dra: "Draco", Equ: "Equuleus", Eri: "Eridanus",
  For: "Fornax", Gem: "Gemini", Gru: "Grus", Her: "Hercules", Hor: "Horologium", Hya: "Hydra",
  Hyi: "Hydrus", Ind: "Indus", LMi: "Leo Minor", Lac: "Lacerta", Leo: "Leo", Lep: "Lepus",
  Lib: "Libra", Lup: "Lupus", Lyn: "Lynx", Lyr: "Lyra", Men: "Mensa", Mic: "Microscopium",
  Mon: "Monoceros", Mus: "Musca", Nor: "Norma", Oct: "Octans", Oph: "Ophiuchus", Ori: "Orion",
  Pav: "Pavo", Peg: "Pegasus", Per: "Perseus", Phe: "Phoenix", Pic: "Pictor", PsA: "Piscis Austrinus",
  Psc: "Pisces", Pup: "Puppis", Pyx: "Pyxis", Ret: "Reticulum", Scl: "Sculptor", Sco: "Scorpius",
  Sct: "Scutum", Ser: "Serpens", Sex: "Sextans", Sge: "Sagitta", Sgr: "Sagittarius", Tau: "Taurus",
  Tel: "Telescopium", TrA: "Triangulum Australe", Tri: "Triangulum", Tuc: "Tucana", UMa: "Ursa Major",
  UMi: "Ursa Minor", Vel: "Vela", Vir: "Virgo", Vol: "Volans", Vul: "Vulpecula",
};

const TYPE_PHRASE: Record<string, string> = {
  galaxy: "a galaxy",
  "galaxy pair": "a pair of galaxies",
  "galaxy trio": "a small group of galaxies",
  "galaxy group": "a group of galaxies",
  "galaxy cluster": "a cluster of galaxies",
  "open cluster": "a group of young stars",
  "globular cluster": "a ball of ancient stars",
  cluster: "a star cluster",
  "cluster with nebulosity": "a star-forming cloud",
  "emission nebula": "a glowing cloud of gas",
  "reflection nebula": "a dust cloud lit by nearby stars",
  "planetary nebula": "a shell of gas from a dying star",
  "dark nebula": "a dark dust cloud",
  nebula: "a cloud of gas and dust",
  "supernova remnant": "the leftover cloud from an exploded star",
  "molecular cloud": "a cold cloud where new stars form",
  association: "a loose group of young stars",
  asterism: "a familiar pattern of stars",
  star: "a star",
  "double star": "a pair of stars",
};

export type TargetFacts = {
  id?: string | null;
  name?: string | null;
  common_name?: string | null;
  designation?: string | null;
  type?: string | null;
  constellation?: string | null;
  distance_ly?: number | null;
};

function compact(text: string): string {
  return (text || "").toLowerCase().replace(/[^a-z0-9]+/g, "");
}

function tokens(name: string): string[] {
  const raw = (name || "").trim();
  if (!raw) return [];
  const parts = raw.split(/[·|,/]/).map((part) => part.trim()).filter(Boolean);
  return [raw, ...parts];
}

export function lookupCatalogObject(name: string | null | undefined): CatalogObject | null {
  const keys = tokens(name || "").map(compact).filter(Boolean);
  if (!keys.length) return null;
  for (const object of OBJECTS) {
    const hay = [object.id, object.name || "", ...object.aliases].map(compact);
    if (keys.some((key) => hay.includes(key))) return object;
  }
  return null;
}

export function constellationName(code: string | null | undefined): string | null {
  if (!code) return null;
  return CONSTELLATIONS[code] || code;
}

export function friendlyType(type: string | null | undefined): string {
  if (!type) return "a deep-sky object";
  return TYPE_PHRASE[type] || `a ${type}`;
}

export function formatDistance(ly: number | null | undefined): string | null {
  if (ly == null || !Number.isFinite(ly) || ly <= 0) return null;
  if (ly >= 1_000_000) {
    const millions = ly / 1_000_000;
    const shown = millions >= 10 ? Math.round(millions).toString() : millions.toFixed(1).replace(/\.0$/, "");
    return `about ${shown} million light-years away`;
  }
  const rounded = ly >= 10000 ? Math.round(ly / 100) * 100 : ly >= 1000 ? Math.round(ly / 10) * 10 : Math.round(ly);
  return `about ${rounded.toLocaleString("en-US")} light-years away`;
}

function displayName(facts: TargetFacts, fallback: string): string {
  return (facts.common_name || facts.name || facts.designation || facts.id || fallback || "This target").replace(/\s+/g, " ").trim();
}

export function blurbFromFacts(facts: TargetFacts, fallbackName = ""): string {
  const title = displayName(facts, fallbackName);
  const kind = friendlyType(facts.type);
  const where = constellationName(facts.constellation);
  const distance = formatDistance(facts.distance_ly ?? null);
  const inSky = where ? ` in ${where}` : "";
  const far = distance ? `, ${distance}` : "";
  return `${title} is ${kind}${inSky}${far}.`;
}

export function targetBlurb(name: string | null | undefined, extra?: TargetFacts | null): {
  blurb: string;
  explainer: string;
  matched: boolean;
} {
  const label = (name || extra?.name || extra?.designation || "").trim();
  const hit = lookupCatalogObject(label) || (extra?.designation ? lookupCatalogObject(extra.designation) : null);
  if (hit) {
    return {
      blurb: blurbFromFacts({
        id: hit.id,
        name: hit.name,
        common_name: hit.name,
        designation: hit.id,
        type: extra?.type || hit.type,
        constellation: extra?.constellation || hit.constellation,
        distance_ly: extra?.distance_ly ?? hit.distance_ly,
      }, label),
      explainer: LIVE_STACK_EXPLAINER,
      matched: true,
    };
  }
  if (extra && (extra.type || extra.constellation || extra.common_name)) {
    return {
      blurb: blurbFromFacts(extra, label),
      explainer: LIVE_STACK_EXPLAINER,
      matched: true,
    };
  }
  return { blurb: CUSTOM_TARGET_BLURB, explainer: LIVE_STACK_EXPLAINER, matched: false };
}

export function spectatorGuide(name: string | null | undefined, extra?: TargetFacts | null): string {
  const guide = targetBlurb(name, extra);
  return `${guide.blurb} ${guide.explainer}`;
}
