export const PORTRAIT_PATHS = [/^\/connect\/?$/, /^\/me\/?$/, /^\/community(\/|$)/];

export function isPortraitPath(path: string): boolean {
  return PORTRAIT_PATHS.some((rule) => rule.test(path || ""));
}
