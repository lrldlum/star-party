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

// #120 host GPU check & hardware-tiered party caps.

export type HostRequirement = {
  ram_gb: number;
  cpu_cores: number;
  free_disk_gb: number;
  vram_gb: number;
  gpu: string;
  notes?: string;
};

export type HostHardwareReadiness = {
  requirements: {
    minimum: HostRequirement;
    recommended: HostRequirement;
    frame_rgb_bytes?: number;
    accumulator_bytes?: number;
    frame_note?: string;
  };
  hardware: {
    gpu_model: string | null;
    gpu_kind?: string | null;
    apple_chip?: string | null;
    unified_memory_bytes?: number | null;
    vram_bytes: number | null;
    ram_bytes: number;
    cpu_cores: number;
    free_disk_bytes: number;
    stack_backend_requested: string;
    stack_backend_active: string;
    stack_backend_reason?: string | null;
    gpu_stacking_active: boolean;
  };
  gpu_fallback: {
    show: boolean;
    title: string | null;
    body: string | null;
    requested?: string;
    active?: string;
    reason?: string | null;
  };
  tier: string;
  tier_label: string;
  max_party_size: number;
  meets_minimum: boolean;
  meets_recommended: boolean;
};

export function formatGb(bytes: number | null | undefined): string {
  const value = Number(bytes) || 0;
  if (value <= 0) return "—";
  return `${(value / 1024 ** 3).toFixed(1)} GB`;
}

export function requirementLine(spec: HostRequirement | undefined): string {
  if (!spec) return "—";
  return `${spec.ram_gb} GB RAM · ${spec.cpu_cores} CPU cores · ${spec.free_disk_gb} GB free disk · ${spec.gpu}`;
}

export async function loadHostReadiness(): Promise<HostHardwareReadiness> {
  // Loaded lazily so unit tests of the pure readiness helpers do not pull in
  // api.ts and React Native.
  const { api } = await import("./api");
  return api("/api/host/readiness") as Promise<HostHardwareReadiness>;
}
