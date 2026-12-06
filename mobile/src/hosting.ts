// A phone joins a party and uploads from its own ASIAIR.
// Starting a party, renaming it, and changing the target happen on the computer that hosts.

export const PHONE_CANNOT_HOST = "A phone cannot host a party. Start it on the computer running Star Party.";

export function isDesktopHostShell(): boolean {
  const g = globalThis as { __STARPARTY_DESKTOP__?: boolean; window?: { __STARPARTY_DESKTOP__?: boolean } };
  return g.__STARPARTY_DESKTOP__ === true || g.window?.__STARPARTY_DESKTOP__ === true;
}

/** The Windows desktop window may host. A phone may only join. */
export function phoneCanHostParty(desktopShell: boolean): boolean {
  return desktopShell === true;
}

export function partyActions(desktopShell: boolean): ("create" | "join")[] {
  return phoneCanHostParty(desktopShell) ? ["create", "join"] : ["join"];
}

export function assertPhoneMayHost(desktopShell: boolean): void {
  if (!phoneCanHostParty(desktopShell)) throw new Error(PHONE_CANNOT_HOST);
}
