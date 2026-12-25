// FITS primary-header reader for the first 2880-byte blocks of a sub.

export const FITS_BLOCK = 2880;

export type FitsHeader = { cards: Record<string, string | number | boolean>; complete: boolean; headerBytes: number };

function parseValue(raw: string): string | number | boolean {
  const v = raw.trim();
  if (v.startsWith("'")) {
    const end = v.indexOf("'", 1);
    // FITS escapes a quote by doubling it; good enough for ASIAIR strings.
    return (end > 0 ? v.slice(1, end) : v.slice(1)).replace(/''/g, "'").trimEnd();
  }
  const noComment = v.split("/")[0].trim();
  if (noComment === "T") return true;
  if (noComment === "F") return false;
  const n = Number(noComment);
  return noComment !== "" && Number.isFinite(n) ? n : noComment;
}

/** Parse 80-char cards until END. `complete` is false if END was not reached. */
export function parseFitsHeader(bytes: Uint8Array): FitsHeader {
  const cards: Record<string, string | number | boolean> = {};
  const n = Math.floor(bytes.length / 80);
  for (let i = 0; i < n; i++) {
    let card = "";
    for (let j = 0; j < 80; j++) card += String.fromCharCode(bytes[i * 80 + j]);
    const key = card.slice(0, 8).trim();
    if (i === 0 && key !== "SIMPLE") throw new Error("not a FITS file");
    if (key === "END") {
      const used = (i + 1) * 80;
      return { cards, complete: true, headerBytes: Math.ceil(used / FITS_BLOCK) * FITS_BLOCK };
    }
    if (card[8] === "=" && key) cards[key] = parseValue(card.slice(10));
  }
  return { cards, complete: false, headerBytes: n * 80 };
}

export type SubMeta = {
  exptime?: number;
  gain?: number;
  offset?: number;
  binning?: number;
  ybin?: number;
  width?: number;
  height?: number;
  filter?: string;
  ccdTemp?: number;
  dateObs?: string;
  object?: string;
  instrument?: string;
  bayer?: string;
};

export function subMeta(cards: Record<string, string | number | boolean>): SubMeta {
  const num = (k: string) => (typeof cards[k] === "number" ? (cards[k] as number) : undefined);
  const str = (k: string) => (typeof cards[k] === "string" && cards[k] !== "" ? (cards[k] as string) : undefined);
  return {
    exptime: num("EXPTIME") ?? num("EXPOSURE"),
    gain: num("GAIN"),
    offset: num("OFFSET"),
    binning: num("XBINNING"),
    ybin: num("YBINNING") ?? num("XBINNING"),
    width: num("NAXIS1"),
    height: num("NAXIS2"),
    filter: str("FILTER"),
    ccdTemp: num("CCD-TEMP") ?? num("SET-TEMP"),
    dateObs: str("DATE-OBS"),
    object: str("OBJECT"),
    instrument: str("INSTRUME"),
    bayer: str("BAYERPAT"),
  };
}

/** Expected total size from NAXIS/BITPIX, padded to a whole block. */
export function expectedFitsSize(h: FitsHeader): number | undefined {
  const c = h.cards;
  if (!h.complete || typeof c.BITPIX !== "number" || typeof c.NAXIS !== "number") return undefined;
  let pixels = c.NAXIS > 0 ? 1 : 0;
  for (let i = 1; i <= c.NAXIS; i++) {
    const v = c[`NAXIS${i}`];
    if (typeof v !== "number") return undefined;
    pixels *= v;
  }
  const data = (pixels * Math.abs(c.BITPIX)) / 8;
  return h.headerBytes + Math.ceil(data / FITS_BLOCK) * FITS_BLOCK;
}
