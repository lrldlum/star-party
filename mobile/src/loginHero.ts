/** Designer drop-in hero artwork for the Home + Login screens. */
export const HERO_DESKTOP_FILE = "login_hero_desktop.webp";
export const HERO_MOBILE_FILE = "login_hero_mobile.webp";

export function loginHeroPath(portrait: boolean): string {
  return `/static/starboard/${portrait ? HERO_MOBILE_FILE : HERO_DESKTOP_FILE}`;
}

export function loginHeroUrl(server: string, portrait: boolean): string {
  return `${server.replace(/\/$/, "")}${loginHeroPath(portrait)}`;
}
