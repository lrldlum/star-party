import { formatGb, requirementLine, type HostHardwareReadiness } from "./hostReadiness";
import { hostGpuStatusCopy } from "./hostGpuStatus";

export function HostReadinessPanel({ ready, error }: { ready: HostHardwareReadiness | null; error?: string }) {
  if (error) return <p role="alert">{error}</p>;
  if (!ready) return <p role="status">Checking this computer…</p>;
  const hw = ready.hardware;
  const fallback = ready.gpu_fallback;
  return (
    <div className="sb-host-ready" data-testid="host-readiness">
      {fallback?.show ? (
        <p className="sb-host-alert" role="alert" data-testid="gpu-fallback-alert">
          <strong>{fallback.title || "GPU stacking is not active"}.</strong> {fallback.body}
        </p>
      ) : null}
      {hw.gpu_stacking_active ? (
        <p className="sb-host-ok" role="status" data-testid="gpu-stacking-status">{hostGpuStatusCopy(true)}</p>
      ) : (
        <p className="sb-host-cpu" role="status" data-testid="gpu-stacking-status">{hostGpuStatusCopy(false)}</p>
      )}
      <dl className="sb-summary">
        <dt>Minimum</dt>
        <dd>{requirementLine(ready.requirements?.minimum)}</dd>
        <dt>Recommended</dt>
        <dd>{requirementLine(ready.requirements?.recommended)}</dd>
        <dt>GPU</dt>
        <dd>{hw.gpu_model || "No GPU detected"}</dd>
        <dt>VRAM / unified</dt>
        <dd>{formatGb(hw.vram_bytes || hw.unified_memory_bytes)}</dd>
        <dt>System RAM</dt>
        <dd>{formatGb(hw.ram_bytes)}</dd>
        <dt>CPU cores</dt>
        <dd>{hw.cpu_cores}</dd>
        <dt>Free disk</dt>
        <dd>{formatGb(hw.free_disk_bytes)}</dd>
        <dt>Stack backend</dt>
        <dd>
          {hw.stack_backend_requested} → {hw.stack_backend_active}
          {hw.gpu_stacking_active ? " · GPU stacking active" : " · CPU fallback"}
        </dd>
        <dt>Host tier</dt>
        <dd>{ready.tier_label || ready.tier}</dd>
        <dt>Max party size</dt>
        <dd>{ready.max_party_size} imaging members</dd>
      </dl>
      <p>{ready.requirements?.frame_note || "Each 26 MP frame is about 313 MB as float32 RGB. Each member and filter accumulator is about 626 MB of RAM."}</p>
    </div>
  );
}
