/** Offline QR encoder (ISO/IEC 18004), byte mode, error correction M.
 * Ported from host/network/qr.py. No network calls and no third-party library.
 */

export const MAX_QR_CHARS = 512;
const QUIET = 4;

const ECC_M: ReadonlyArray<ReadonlyArray<readonly [number, number, number]>> = [
    [],
    [[1, 16, 10],],
    [[1, 28, 16],],
    [[1, 44, 26],],
    [[2, 32, 18],],
    [[2, 43, 24],],
    [[4, 27, 16],],
    [[4, 31, 18],],
    [[2, 38, 22], [2, 39, 22]],
    [[3, 36, 22], [2, 37, 22]],
    [[4, 43, 26], [1, 44, 26]],
    [[1, 50, 30], [4, 51, 30]],
    [[6, 36, 22], [2, 37, 22]],
    [[8, 37, 22], [1, 38, 22]],
    [[4, 40, 24], [5, 41, 24]],
    [[5, 41, 24], [5, 42, 24]],
    [[7, 45, 28], [3, 46, 28]],
    [[10, 46, 28], [1, 47, 28]],
    [[9, 43, 26], [4, 44, 26]],
    [[3, 44, 26], [11, 45, 26]],
    [[3, 41, 26], [13, 42, 26]],
    [[17, 42, 26],],
    [[17, 46, 28],],
    [[4, 47, 28], [14, 48, 28]],
    [[6, 45, 28], [14, 46, 28]],
    [[8, 47, 28], [13, 48, 28]],
    [[19, 46, 28], [4, 47, 28]],
    [[22, 45, 28], [3, 46, 28]],
    [[3, 45, 28], [23, 46, 28]],
    [[21, 45, 28], [7, 46, 28]],
    [[19, 47, 28], [10, 48, 28]],
    [[2, 46, 28], [29, 47, 28]],
    [[10, 46, 28], [23, 47, 28]],
    [[14, 46, 28], [21, 47, 28]],
    [[14, 46, 28], [23, 47, 28]],
    [[12, 47, 28], [26, 48, 28]],
    [[6, 47, 28], [34, 48, 28]],
    [[29, 46, 28], [14, 47, 28]],
    [[13, 46, 28], [32, 47, 28]],
    [[40, 47, 28], [7, 48, 28]],
    [[18, 47, 28], [31, 48, 28]],
];

const ALIGN: ReadonlyArray<readonly number[]> = [
    [],
    [6, 18],
    [6, 22],
    [6, 26],
    [6, 30],
    [6, 34],
    [6, 22, 38],
    [6, 24, 42],
    [6, 26, 46],
    [6, 28, 50],
    [6, 30, 54],
    [6, 32, 58],
    [6, 34, 62],
    [6, 26, 46, 66],
    [6, 26, 48, 70],
    [6, 26, 50, 74],
    [6, 30, 54, 78],
    [6, 30, 56, 82],
    [6, 30, 58, 86],
    [6, 34, 62, 90],
    [6, 28, 50, 72, 94],
    [6, 26, 50, 74, 98],
    [6, 30, 54, 78, 102],
    [6, 28, 54, 80, 106],
    [6, 32, 58, 84, 110],
    [6, 30, 58, 86, 114],
    [6, 34, 62, 90, 118],
    [6, 26, 50, 74, 98, 122],
    [6, 30, 54, 78, 102, 126],
    [6, 26, 52, 78, 104, 130],
    [6, 30, 56, 82, 108, 134],
    [6, 34, 60, 86, 112, 138],
    [6, 30, 58, 86, 114, 142],
    [6, 34, 62, 90, 118, 146],
    [6, 30, 54, 78, 102, 126, 150],
    [6, 24, 50, 76, 102, 128, 154],
    [6, 28, 54, 80, 106, 132, 158],
    [6, 32, 58, 84, 110, 136, 162],
    [6, 26, 54, 82, 110, 138, 166],
    [6, 30, 58, 86, 114, 142, 170],
];

const EXP = new Array<number>(512).fill(0);
const LOG = new Array<number>(256).fill(0);
const GEN_CACHE = new Map<number, number[]>();

function initGf(): void {
  let value = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = value;
    LOG[value] = i;
    value <<= 1;
    if (value & 0x100) value ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
}
initGf();


function utf8Bytes(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

export function qrSvg(text: string, options?: { dark?: string; light?: string }): string {
  const modules = qrModules(text);
  const size = modules.length + QUIET * 2;
  const dark = options?.dark || "#000000";
  const light = options?.light || "#ffffff";
  const parts = [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size}" shape-rendering="crispEdges" role="img" aria-label="Walk-up spectator QR code">`,
    `<rect width="${size}" height="${size}" fill="${light}"/>`,
  ];
  for (let row = 0; row < modules.length; row++) {
    const line = modules[row];
    for (let col = 0; col < line.length; col++) {
      if (line[col]) {
        parts.push(`<rect x="${col + QUIET}" y="${row + QUIET}" width="1" height="1" fill="${dark}"/>`);
      }
    }
  }
  parts.push("</svg>");
  return parts.join("");
}

export function qrModules(text: string): boolean[][] {
  if (typeof text !== "string") throw new TypeError("QR text must be a string.");
  if (text.length > MAX_QR_CHARS) throw new Error("QR text is limited to 512 characters.");
  const payload = utf8Bytes(text);
  const version = smallestVersion(payload.length);
  const codewords = finalCodewords(payload, version);
  return render(codewords, version);
}

export function versionBits(version: number): number {
  let rem = version << 12;
  for (let i = 17; i > 11; i--) {
    if (rem & (1 << i)) rem ^= 0x1f25 << (i - 12);
  }
  return (version << 12) | (rem & 0xfff);
}

function formatBits(mask: number): number {
  const data = mask & 7;
  let rem = data << 10;
  for (let i = 14; i > 9; i--) {
    if (rem & (1 << i)) rem ^= 0x537 << (i - 10);
  }
  return ((data << 10) | (rem & 0x3ff)) ^ 0x5412;
}

function smallestVersion(nbytes: number): number {
  for (let version = 1; version <= 40; version++) {
    const countBits = version <= 9 ? 8 : 16;
    const needed = 4 + countBits + 8 * nbytes;
    if (needed <= dataCodewordCount(version) * 8) return version;
  }
  throw new Error("QR text is too long to encode.");
}

function dataCodewordCount(version: number): number {
  return ECC_M[version].reduce((sum, [count, data]) => sum + count * data, 0);
}

function finalCodewords(payload: Uint8Array, version: number): number[] {
  const capacity = dataCodewordCount(version);
  const countBits = version <= 9 ? 8 : 16;
  const bits: number[] = [];
  const put = (value: number, length: number) => {
    for (let shift = length - 1; shift >= 0; shift--) bits.push((value >> shift) & 1);
  };
  put(0b0100, 4);
  put(payload.length, countBits);
  for (const byte of payload) put(byte, 8);
  const capacityBits = capacity * 8;
  const terminator = Math.min(4, capacityBits - bits.length);
  for (let i = 0; i < terminator; i++) bits.push(0);
  while (bits.length % 8 !== 0) bits.push(0);
  const pads = [0xec, 0x11];
  let padIndex = 0;
  while (bits.length + 8 <= capacityBits) {
    put(pads[padIndex], 8);
    padIndex ^= 1;
  }
  if (bits.length !== capacityBits) throw new Error("QR data padding did not fill the codeword capacity");
  const data: number[] = [];
  for (let index = 0; index < bits.length; index += 8) {
    let value = 0;
    for (const bit of bits.slice(index, index + 8)) value = (value << 1) | bit;
    data.push(value);
  }
  return interleave(data, version);
}

function interleave(data: number[], version: number): number[] {
  const groups = ECC_M[version];
  const ecLen = groups[0][2];
  const blocks: number[][] = [];
  const ecc: number[][] = [];
  let offset = 0;
  for (const [count, dataLen, thisEc] of groups) {
    if (thisEc !== ecLen) throw new Error("QR block groups disagree on the EC length");
    for (let n = 0; n < count; n++) {
      const block = data.slice(offset, offset + dataLen);
      offset += dataLen;
      blocks.push(block);
      ecc.push(reedSolomon(block, ecLen));
    }
  }
  if (offset !== data.length) throw new Error("QR data was not split across every block");
  const out: number[] = [];
  const longest = Math.max(...blocks.map((block) => block.length));
  for (let index = 0; index < longest; index++) {
    for (const block of blocks) {
      if (index < block.length) out.push(block[index]);
    }
  }
  for (let index = 0; index < ecLen; index++) {
    for (const block of ecc) out.push(block[index]);
  }
  return out;
}

function reedSolomon(data: number[], nsym: number): number[] {
  const generator = generatorPoly(nsym);
  const msg = data.concat(new Array(nsym).fill(0));
  for (let index = 0; index < data.length; index++) {
    const coef = msg[index];
    if (coef === 0) continue;
    for (let genIndex = 0; genIndex < generator.length; genIndex++) {
      msg[index + genIndex] ^= mul(generator[genIndex], coef);
    }
  }
  return msg.slice(-nsym);
}

function generatorPoly(nsym: number): number[] {
  const cached = GEN_CACHE.get(nsym);
  if (cached) return cached;
  let poly = [1];
  for (let i = 0; i < nsym; i++) poly = polyMul(poly, [1, EXP[i]]);
  GEN_CACHE.set(nsym, poly);
  return poly;
}

function polyMul(left: number[], right: number[]): number[] {
  const out = new Array(left.length + right.length - 1).fill(0);
  for (let i = 0; i < left.length; i++) {
    const a = left[i];
    if (a === 0) continue;
    for (let j = 0; j < right.length; j++) {
      const b = right[j];
      if (b) out[i + j] ^= mul(a, b);
    }
  }
  return out;
}

function mul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return EXP[LOG[a] + LOG[b]];
}

function render(codewords: number[], version: number): boolean[][] {
  const size = 17 + 4 * version;
  const modules = Array.from({ length: size }, () => new Array<boolean>(size).fill(false));
  const func = Array.from({ length: size }, () => new Array<boolean>(size).fill(false));
  reserveFormat(modules, func, size);
  if (version >= 7) reserveVersion(modules, func, size);
  drawFinders(modules, func, size);
  drawTiming(modules, func, size);
  drawAlignment(modules, func, version);
  mark(modules, func, 4 * version + 9, 8, true);

  const bits = codewordBits(codewords);
  let free = 0;
  for (const row of func) for (const cell of row) if (!cell) free++;
  const remainder = free - bits.length;
  if (remainder < 0 || remainder > 7) throw new Error("QR function patterns do not leave room for the codewords");
  placeBits(modules, func, bits.concat(new Array(remainder).fill(0)));

  let bestMask = 0;
  let bestScore: number | null = null;
  let best: boolean[][] | null = null;
  for (let mask = 0; mask < 8; mask++) {
    const candidate = applyMask(modules, func, mask);
    const score = penalty(candidate);
    if (bestScore === null || score < bestScore) {
      bestScore = score;
      bestMask = mask;
      best = candidate;
    }
  }
  if (!best) throw new Error("QR mask selection failed");
  drawFormat(best, bestMask);
  drawVersion(best, version);
  return best;
}

function codewordBits(codewords: number[]): number[] {
  const bits: number[] = [];
  for (const word of codewords) {
    for (let shift = 7; shift >= 0; shift--) bits.push((word >> shift) & 1);
  }
  return bits;
}

function mark(modules: boolean[][], func: boolean[][], row: number, col: number, dark: boolean): void {
  modules[row][col] = dark;
  func[row][col] = true;
}

function reserveFormat(modules: boolean[][], func: boolean[][], size: number): void {
  for (let i = 0; i < 9; i++) {
    mark(modules, func, i, 8, false);
    mark(modules, func, 8, i, false);
  }
  for (let i = 0; i < 8; i++) {
    mark(modules, func, size - 1 - i, 8, false);
    mark(modules, func, 8, size - 1 - i, false);
  }
}

function reserveVersion(modules: boolean[][], func: boolean[][], size: number): void {
  for (let i = 0; i < 6; i++) {
    for (let offset = 0; offset < 3; offset++) {
      mark(modules, func, i, size - 11 + offset, false);
      mark(modules, func, size - 11 + offset, i, false);
    }
  }
}

function drawFinders(modules: boolean[][], func: boolean[][], size: number): void {
  finder(modules, func, 0, 0);
  finder(modules, func, 0, size - 7);
  finder(modules, func, size - 7, 0);
}

function finder(modules: boolean[][], func: boolean[][], top: number, left: number): void {
  for (let dr = 0; dr < 7; dr++) {
    for (let dc = 0; dc < 7; dc++) {
      const border = dr === 0 || dr === 6 || dc === 0 || dc === 6;
      const core = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
      mark(modules, func, top + dr, left + dc, border || core);
    }
  }
  if (top === 0 && left === 0) {
    for (let i = 0; i < 8; i++) {
      mark(modules, func, 7, i, false);
      mark(modules, func, i, 7, false);
    }
    return;
  }
  if (top === 0) {
    for (let i = 0; i < 8; i++) {
      mark(modules, func, 7, left - 1 + i, false);
      mark(modules, func, i, left - 1, false);
    }
    return;
  }
  for (let i = 0; i < 8; i++) {
    mark(modules, func, top - 1, i, false);
    mark(modules, func, top - 1 + i, 7, false);
  }
}

function drawTiming(modules: boolean[][], func: boolean[][], size: number): void {
  let dark = true;
  for (let i = 8; i < size - 8; i++) {
    mark(modules, func, 6, i, dark);
    mark(modules, func, i, 6, dark);
    dark = !dark;
  }
}

function drawAlignment(modules: boolean[][], func: boolean[][], version: number): void {
  const positions = ALIGN[version - 1];
  if (!positions.length) return;
  const low = positions[0];
  const high = positions[positions.length - 1];
  const skip = new Set([`${low},${low}`, `${low},${high}`, `${high},${low}`]);
  for (const rowC of positions) {
    for (const colC of positions) {
      if (skip.has(`${rowC},${colC}`)) continue;
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          const border = Math.abs(dr) === 2 || Math.abs(dc) === 2;
          const center = dr === 0 && dc === 0;
          mark(modules, func, rowC + dr, colC + dc, border || center);
        }
      }
    }
  }
}

function placeBits(modules: boolean[][], func: boolean[][], bits: number[]): void {
  const size = modules.length;
  let index = 0;
  for (let right = size - 1; right > 0; right -= 2) {
    // ISO placement skips the vertical timing column. Match the Python encoder:
    // the adjustment applies to this pair only, not to later loop steps.
    const pair = right <= 6 ? right - 1 : right;
    for (let vertical = 0; vertical < size; vertical++) {
      for (const shift of [0, 1]) {
        const col = pair - shift;
        const upward = ((pair & 2) === 0) !== (col < 6);
        const row = upward ? size - 1 - vertical : vertical;
        if (func[row][col]) continue;
        modules[row][col] = Boolean(bits[index]);
        index += 1;
      }
    }
  }
  if (index !== bits.length) throw new Error("QR bit placement did not cover the data region");
}

function applyMask(modules: boolean[][], func: boolean[][], mask: number): boolean[][] {
  const size = modules.length;
  const out = modules.map((row) => row.slice());
  for (let row = 0; row < size; row++) {
    for (let col = 0; col < size; col++) {
      if (func[row][col]) continue;
      if (maskOn(mask, row, col)) out[row][col] = !out[row][col];
    }
  }
  return out;
}

function maskOn(mask: number, row: number, col: number): boolean {
  if (mask === 0) return (row + col) % 2 === 0;
  if (mask === 1) return row % 2 === 0;
  if (mask === 2) return col % 3 === 0;
  if (mask === 3) return (row + col) % 3 === 0;
  if (mask === 4) return (Math.floor(row / 2) + Math.floor(col / 3)) % 2 === 0;
  if (mask === 5) return ((row * col) % 2) + ((row * col) % 3) === 0;
  if (mask === 6) return (((row * col) % 2) + ((row * col) % 3)) % 2 === 0;
  return (((row + col) % 2) + ((row * col) % 3)) % 2 === 0;
}

function penalty(modules: boolean[][]): number {
  const size = modules.length;
  let score = 0;
  for (const row of modules) score += runPenalty(row);
  for (let col = 0; col < size; col++) score += runPenalty(modules.map((row) => row[col]));
  for (let row = 0; row < size - 1; row++) {
    for (let col = 0; col < size - 1; col++) {
      const value = modules[row][col];
      if (value === modules[row][col + 1] && value === modules[row + 1][col] && value === modules[row + 1][col + 1]) {
        score += 3;
      }
    }
  }
  const pattern = [true, false, true, true, true, false, true];
  for (const row of modules) score += finderPenalty(row, pattern);
  for (let col = 0; col < size; col++) score += finderPenalty(modules.map((row) => row[col]), pattern);
  const dark = modules.reduce((sum, row) => sum + row.filter(Boolean).length, 0);
  const percent = (dark * 100) / (size * size);
  score += 10 * Math.floor(Math.abs(percent - 50) / 5);
  return score;
}

function runPenalty(line: boolean[]): number {
  let score = 0;
  let run = 1;
  for (let index = 1; index < line.length; index++) {
    if (line[index] === line[index - 1]) {
      run += 1;
      continue;
    }
    if (run >= 5) score += 3 + (run - 5);
    run = 1;
  }
  if (run >= 5) score += 3 + (run - 5);
  return score;
}

function finderPenalty(line: boolean[], pattern: boolean[]): number {
  let score = 0;
  const window = pattern.length;
  const last = line.length - window;
  let index = 0;
  while (index <= last) {
    let match = true;
    for (let i = 0; i < window; i++) {
      if (line[index + i] !== pattern[i]) {
        match = false;
        break;
      }
    }
    if (!match) {
      index += 1;
      continue;
    }
    const before = line.slice(Math.max(0, index - 4), index);
    const after = line.slice(index + window, index + window + 4);
    if ((before.length === 4 && before.every((cell) => !cell)) || (after.length === 4 && after.every((cell) => !cell))) {
      score += 40;
    }
    index += 4;
  }
  return score;
}

function drawFormat(modules: boolean[][], mask: number): void {
  const bits = formatBits(mask);
  const size = modules.length;
  let vOffset = 0;
  let hOffset = 0;
  for (let i = 0; i < 8; i++) {
    const low = Boolean((bits >> i) & 1);
    const high = Boolean((bits >> (14 - i)) & 1);
    if (i === 6) {
      vOffset = 1;
      hOffset = 1;
    }
    modules[i + vOffset][8] = low;
    modules[8][i + hOffset] = high;
    modules[8][size - 1 - i] = low;
    modules[size - 1 - i][8] = high;
  }
  modules[size - 8][8] = true;
}

function drawVersion(modules: boolean[][], version: number): void {
  if (version < 7) return;
  const info = versionBits(version);
  const size = modules.length;
  for (let i = 0; i < 6; i++) {
    const bit0 = Boolean((info >> (i * 3)) & 1);
    const bit1 = Boolean((info >> (i * 3 + 1)) & 1);
    const bit2 = Boolean((info >> (i * 3 + 2)) & 1);
    modules[size - 11][i] = bit0;
    modules[size - 10][i] = bit1;
    modules[size - 9][i] = bit2;
    modules[i][size - 11] = bit0;
    modules[i][size - 10] = bit1;
    modules[i][size - 9] = bit2;
  }
}

export function qrSvgIsOffline(svg: string): boolean {
  const lowered = svg.toLowerCase();
  return svg.includes("<svg") && !/https?:\/\//.test(lowered.replace('xmlns="http://www.w3.org/2000/svg"', ""))
    && !lowered.includes("<image") && !lowered.includes("<script") && !lowered.includes("href");
}
