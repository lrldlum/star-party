import { useEffect, useMemo, useState } from "react";
import { qrModules } from "./qrSvg";
import {
  WALKUP_QR_COPY, WALKUP_QR_FULLSCREEN, WALKUP_QR_HINT, WALKUP_QR_LABEL, WALKUP_QR_ROTATE,
  walkupQrSvg,
} from "./walkupQr";

type Props = {
  open: boolean;
  url: string;
  targetName?: string | null;
  night?: boolean;
  revoked?: boolean;
  onClose: () => void;
  onCopy?: () => void;
  onRotate?: () => void;
};

export function WalkupQrModal({ open, url, targetName, night, revoked, onClose, onCopy, onRotate }: Props) {
  const [fullscreen, setFullscreen] = useState(false);
  const svg = useMemo(() => (url && !revoked ? walkupQrSvg(url, !!night) : ""), [url, night, revoked]);
  const modules = useMemo(() => {
    if (!url || revoked) return [];
    try { return qrModules(url); } catch { return []; }
  }, [url, revoked]);

  useEffect(() => {
    if (!open) setFullscreen(false);
  }, [open]);

  if (!open) return null;
  const title = (targetName || "Star Party").trim() || "Star Party";
  return (
    <div
      className={fullscreen ? "sb-walkup-layer sb-walkup-full" : "sb-walkup-layer"}
      data-testid="walkup-qr-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="walkup-qr-title"
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        if (fullscreen) setFullscreen(false);
        else onClose();
      }}
    >
      <div className={night ? "sb-walkup-card sb-walkup-night" : "sb-walkup-card"} data-testid="walkup-qr-card">
        <p className="sb-walkup-kicker">{WALKUP_QR_LABEL}</p>
        <h2 id="walkup-qr-title">{title}</h2>
        <p data-testid="walkup-qr-hint">{WALKUP_QR_HINT}</p>
        {revoked || !url ? (
          <p data-testid="walkup-qr-revoked">This spectator link is no longer available. Create a new link to show a QR code.</p>
        ) : (
          <div className="sb-walkup-qr" data-testid="walkup-qr-svg" dangerouslySetInnerHTML={{ __html: svg }} />
        )}
        <p className="sb-walkup-url" data-testid="walkup-qr-url">{revoked ? "" : url}</p>
        <div className="sb-walkup-actions">
          <button type="button" className="sb-button" data-testid="walkup-qr-copy" onClick={onCopy} disabled={!url || !!revoked}>{WALKUP_QR_COPY}</button>
          <button type="button" className="sb-button sb-primary" data-testid="walkup-qr-fullscreen" onClick={() => setFullscreen(!fullscreen)} disabled={!url || !!revoked}>
            {fullscreen ? "Exit fullscreen" : WALKUP_QR_FULLSCREEN}
          </button>
          {onRotate ? <button type="button" className="sb-button" data-testid="walkup-qr-rotate" onClick={onRotate}>{WALKUP_QR_ROTATE}</button> : null}
          <button type="button" className="sb-button" data-testid="walkup-qr-close" onClick={onClose}>Close</button>
        </div>
        <span hidden data-modules={modules.length} />
      </div>
    </div>
  );
}
