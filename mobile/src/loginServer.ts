export function loopbackServer(url: string): boolean {
  return /(?:^|\/\/)(?:127\.0\.0\.1|localhost|\[::1\])(?::|\/|$)/i.test(String(url || ""));
}

/** Packaged desktop sign-in hides loopback/debug servers. Same-origin web already hides the line. */
export function loginServerHint(
  server: string | null | undefined,
  opts: { sameOrigin?: boolean; desktopShell?: boolean } = {},
): string | null {
  if (opts.sameOrigin) return null;
  const value = String(server || "").trim();
  if (opts.desktopShell && (!value || loopbackServer(value))) return null;
  return value || "auto";
}
