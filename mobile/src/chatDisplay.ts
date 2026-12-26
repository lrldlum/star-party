// Live Chat display helpers. System lines such as the framing lock must stay intact.

export const FRAMING_LOCK_CHAT =
  /^Framing lock v\d+ \(suggested settings, not a command\): .+ · RA -?\d+\.\d+° Dec [+-]\d+\.\d+° · rotation -?\d+\.\d+°\.(?: Mosaic .+\.)?(?: Filters .+\.)? The ASIAIR stays read-only\.$/;

/** Full chat body. Never drops the start of a framing-lock announcement. */
export function visibleChatBody(body: string | null | undefined): string {
  return String(body || "");
}

export function isFramingLockChat(body: string | null | undefined): boolean {
  return FRAMING_LOCK_CHAT.test(visibleChatBody(body));
}

/**
 * Stick to the newest message, but if that message is taller than the feed,
 * keep its first line on screen. scrollToEnd otherwise leaves only the tail,
 * which is how "rotation 0.0°. The ASIAIR stays read-only." appeared alone.
 */
export function stickChatAlign(lastHeight: number, viewportHeight: number): "end" | "last-start" {
  if (viewportHeight > 0 && lastHeight > viewportHeight - 4) return "last-start";
  return "end";
}

export function scrollChatList(list: { scrollHeight: number; clientHeight: number; scrollTop: number } | null, last: { offsetTop: number; offsetHeight: number } | null): void {
  if (!list) return;
  if (last && stickChatAlign(last.offsetHeight, list.clientHeight) === "last-start") {
    list.scrollTop = Math.max(0, last.offsetTop);
    return;
  }
  list.scrollTop = list.scrollHeight;
}
