import { api } from "./api";

export type HostRequirement = {
  ram_gb: number;
  cpu_cores: number;
  free_disk_gb: number;
  vram_gb: number;
  gpu: string;
  notes?: string;
};

export type HostReadiness = {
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

export async function loadHostReadiness(): Promise<HostReadiness> {
  return api("/api/host/readiness") as Promise<HostReadiness>;
}
