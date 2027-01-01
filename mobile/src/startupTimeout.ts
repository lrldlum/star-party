/** Startup and auth-restore calls must finish quickly so a dead API cannot freeze the first screen. */
export const STARTUP_TIMEOUT_MS = 5000;

export function abortError(message = "The request timed out."): Error {
  const err = new Error(message);
  err.name = "AbortError";
  return err;
}

/** Race `work` against `ms`. AbortSignal is passed so fetch can cancel; the timer always clears. */
export async function withAbortTimeout<T>(
  work: (signal: AbortSignal) => Promise<T>,
  ms = STARTUP_TIMEOUT_MS,
): Promise<T> {
  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : undefined;
  const signal = ctrl?.signal ?? ({ aborted: false } as AbortSignal);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      try { ctrl?.abort(); } catch { /* already aborted */ }
      reject(abortError());
    }, ms);
  });
  try {
    return await Promise.race([work(signal), timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}
