/** Host computer / GPU readiness copy for creating or hosting a Star Party. */

export type HostReadinessKind = "gpu_ready" | "cpu_only" | "incapable";

export type HostReadiness = {
  kind: HostReadinessKind;
  capable: boolean;
  gpu: boolean;
  backend: string;
  gpu_name: string | null;
  show_warning: boolean;
  blocks_hosting: boolean;
  title: string;
  body: string;
};

export const GPU_READY_TITLE = "GPU ready for live stacking";
export const CPU_ONLY_TITLE = "CPU-only stacking on this computer";
export const INCAPABLE_TITLE = "This computer is not ready to stack";
export const CPU_ONLY_BODY =
  "A stacking-capable computer with a GPU is recommended for fast live stacking. This host can still stack frames on the CPU.";
export const INCAPABLE_BODY =
  "A stacking-capable computer, preferably with a GPU for fast live stacking, is recommended before hosting a Star Party.";

export function classifyHostReadiness(input: {
  capable?: boolean;
  backend?: string | null;
  gpu_name?: string | null;
  gpu?: boolean;
  disk_full?: boolean;
  reason?: string | null;
}): HostReadiness {
  const backend = String(input.backend || "cpu").toLowerCase();
  const gpu = input.gpu === true || ((backend === "cuda" || backend === "metal") && input.capable !== false);
  if (input.disk_full || input.capable === false) {
    return {
      kind: "incapable",
      capable: false,
      gpu: false,
      backend,
      gpu_name: input.gpu_name ?? null,
      show_warning: true,
      blocks_hosting: false,
      title: INCAPABLE_TITLE,
      body: input.reason ? `${INCAPABLE_BODY} ${input.reason}` : INCAPABLE_BODY,
    };
  }
  if (gpu) {
    return {
      kind: "gpu_ready",
      capable: true,
      gpu: true,
      backend,
      gpu_name: input.gpu_name ?? null,
      show_warning: false,
      blocks_hosting: false,
      title: GPU_READY_TITLE,
      body: input.gpu_name ? `This computer has a GPU available for fast live stacking (${input.gpu_name}).` : "This computer has a GPU available for fast live stacking.",
    };
  }
  return {
    kind: "cpu_only",
    capable: true,
    gpu: false,
    backend: backend || "cpu",
    gpu_name: input.gpu_name ?? null,
    show_warning: true,
    blocks_hosting: false,
    title: CPU_ONLY_TITLE,
    body: CPU_ONLY_BODY,
  };
}

export function readinessFromStatus(status: {
  backend?: { active?: string | null; gpu_name?: string | null; reason?: string | null };
  storage?: { full?: boolean; full_reason?: string | null };
  readiness?: Partial<HostReadiness> | null;
} | null | undefined): HostReadiness | null {
  if (!status) return null;
  if (status.readiness?.kind) {
    return classifyHostReadiness({
      capable: status.readiness.capable,
      backend: status.readiness.backend,
      gpu_name: status.readiness.gpu_name,
      gpu: status.readiness.gpu,
      reason: status.readiness.body,
    });
  }
  return classifyHostReadiness({
    capable: true,
    backend: status.backend?.active,
    gpu_name: status.backend?.gpu_name,
    disk_full: !!status.storage?.full,
    reason: status.storage?.full_reason || status.backend?.reason,
  });
}
