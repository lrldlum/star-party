/** Status copy for the host readiness panel. Gate GPU-active wording on the probe. */

export const GPU_STACKING_ACTIVE_COPY = "GPU stacking is active on this computer.";
export const CPU_STACKING_FALLBACK_COPY = "CPU stacking fallback is active (no supported GPU detected).";

export function hostGpuStatusCopy(gpuStackingActive: boolean): string {
  return gpuStackingActive ? GPU_STACKING_ACTIVE_COPY : CPU_STACKING_FALLBACK_COPY;
}
