// CDS 75b2656 must-fix 1: docks and sheets end 16 pt above the home indicator: paddingBottom = 16 + insets.bottom
// (34 pt inset on notch phones -> 50). On web, when the provider reports 0 (inset unknown), CSS env() supplies it.
export function bottomPad(insetBottom: number, os: string, base = 16): number | string {
  if (os === "web" && !insetBottom) return `calc(${base}px + env(safe-area-inset-bottom, 0px))`;
  return base + (insetBottom || 0);
}

/** CDS 75b2656 must-fix 2: header right inset. The avatar is 36 pt wide with a 4 pt hitSlop each side, so its 44 pt hit
 * box is centred on it and its right edge sits 12 pt from the screen edge (x = 378 on a 390 pt screen). */
export const HEADER_RIGHT_INSET = 12;
export const HEADER_AVATAR = { size: 36, hit: 44 } as const;
export function avatarRightEdge(screenW: number, inset = HEADER_RIGHT_INSET): number { return screenW - inset; }
