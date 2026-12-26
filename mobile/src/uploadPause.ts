// iPhone pauses uploads when the phone locks or the app leaves the foreground.

export const UPLOAD_PAUSE_BANNER =
  "Keep Star Party open. Locking the phone or switching apps pauses uploads; it resumes when you return.";

export const KEEP_AWAKE_PREF = "st_keep_awake";

export type UploadPauseInput = {
  watching?: boolean;
  uploading?: boolean;
  queued?: number;
  desktop?: boolean;
};

export function queuedSubCount(input: { pending?: number | null; queued?: number | null; uploading?: number | null }): number {
  const pending = Number(input.pending);
  const queued = Number(input.queued);
  const uploading = Number(input.uploading);
  const values = [pending, queued, uploading].filter((value) => Number.isFinite(value) && value > 0);
  if (!values.length) return 0;
  return Math.max(...values.map((value) => Math.round(value)));
}

export function uploadPauseBanner(input: UploadPauseInput): { visible: boolean; text: string; queued: number; queuedLine: string } {
  const queued = Math.max(0, Math.round(Number(input.queued) || 0));
  const visible = !input.desktop && (!!input.watching || !!input.uploading);
  const queuedLine = queued === 1 ? "1 sub queued" : `${queued} subs queued`;
  return {
    visible,
    text: UPLOAD_PAUSE_BANNER,
    queued,
    queuedLine,
  };
}

export function shouldKeepAwake(input: { watching?: boolean; uploading?: boolean; enabled?: boolean }): boolean {
  if (input.enabled === false) return false;
  return !!input.watching || !!input.uploading;
}
