export const POLL_OK_MS = 2000;
export const POLL_BACKOFF_MS = 10000;

export function nextDelay(ok) {
  return ok ? POLL_OK_MS : POLL_BACKOFF_MS;
}
