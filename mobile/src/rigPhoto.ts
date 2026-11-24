// Rig photo pipeline, client side (rig-avatars SPEC 1.3): pick or take a photo -> square crop with a circle mask
// (pinch / drag) -> 1024 px JPEG q85 -> POST /api/me/rigs/{id}/photo (multipart "file"). The server strips EXIF/GPS
// and makes the 512/192/96 copies + blurhash. Pure crop math here; the UI is PhotoCropper.tsx.

export const PHOTO_OUT_PX = 1024;
export const PHOTO_JPEG_Q = 0.85;
export const MAX_ZOOM = 4;

export type CropState = { scale: number; tx: number; ty: number }; // user zoom (>= 1) and pan in view points
export type CropInput = { imgW: number; imgH: number; view: number } & CropState;

/** Base scale: the image covers the square view ("cover"). */
export function baseScale(imgW: number, imgH: number, view: number): number {
  return view / Math.max(1, Math.min(imgW, imgH));
}

/** Keep zoom in [1, MAX_ZOOM] and the pan so the image always covers the whole square (no empty edge in the circle). */
export function clampCrop(c: CropInput): CropState {
  const scale = Math.min(MAX_ZOOM, Math.max(1, c.scale));
  const k = baseScale(c.imgW, c.imgH, c.view) * scale;
  const maxX = Math.max(0, (c.imgW * k - c.view) / 2);
  const maxY = Math.max(0, (c.imgH * k - c.view) / 2);
  return { scale, tx: Math.min(maxX, Math.max(-maxX, c.tx)), ty: Math.min(maxY, Math.max(-maxY, c.ty)) };
}

/** The square of the source image (in image pixels) that the view shows: what ImageManipulator crops. */
export function cropRect(c: CropInput): { originX: number; originY: number; width: number; height: number } {
  const { scale, tx, ty } = clampCrop(c);
  const k = baseScale(c.imgW, c.imgH, c.view) * scale;
  const side = Math.min(c.imgW, c.imgH, Math.round(c.view / k));
  const cx = c.imgW / 2 - tx / k;
  const cy = c.imgH / 2 - ty / k;
  const originX = Math.round(Math.min(c.imgW - side, Math.max(0, cx - side / 2)));
  const originY = Math.round(Math.min(c.imgH - side, Math.max(0, cy - side / 2)));
  return { originX, originY, width: side, height: side };
}

/** Resize target: never upscale a small photo; else 1024 px. */
export function outputSize(side: number): number {
  return Math.min(PHOTO_OUT_PX, Math.max(1, Math.round(side)));
}

/** The multipart field for the upload: native {uri,name,type}; the web passes a Blob. */
export function photoFormPart(uri: string): { uri: string; name: string; type: string } {
  return { uri, name: "rig.jpg", type: "image/jpeg" };
}
