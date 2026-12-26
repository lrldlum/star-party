import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
// @ts-expect-error react-dom ships no type declarations in this project
import { createPortal } from "react-dom";

/**
 * Live view (Frames tab) "More" menu. The panel is rendered in a portal on document.body so no
 * ancestor stacking context (position:relative; z-index:0) or overflow:hidden can cover or clip it,
 * and it is anchored under the More button, clamped inside the viewport at every width.
 */
export function LiveMorePanel({ children }: { children: ReactNode }) {
  const detailsRef = useRef<HTMLDetailsElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [style, setStyle] = useState<CSSProperties | null>(null);
  const canPortal = typeof document !== "undefined" && !!document.body;

  const place = useCallback(() => {
    const details = detailsRef.current;
    if (!details) return;
    const btn = (details.querySelector("summary") || details).getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = Math.min(380, vw - 24);
    const left = Math.max(12, Math.min(btn.right - width, vw - width - 12));
    const top = Math.max(8, Math.min(btn.bottom + 8, vh - 160));
    const maxHeight = Math.max(140, vh - top - 12);
    setStyle({ position: "fixed", zIndex: 2000, top, left, right: "auto", bottom: "auto", width, maxWidth: width,
      maxHeight, overflowY: "auto", overscrollBehavior: "contain", boxSizing: "border-box" });
  }, []);

  useEffect(() => {
    const details = detailsRef.current;
    if (!details) return;
    const onToggle = () => setOpen(details.open);
    details.addEventListener("toggle", onToggle);
    setOpen(details.open);
    return () => details.removeEventListener("toggle", onToggle);
  }, []);

  useLayoutEffect(() => {
    if (!open || !canPortal) return;
    place();
    const onPointer = (event: Event) => {
      const target = event.target as Node | null;
      const details = detailsRef.current;
      if (!details || !target) return;
      if (details.contains(target) || panelRef.current?.contains(target)) return; // inside the button or the portaled panel
      details.open = false;
      setOpen(false);
    };
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", onPointer, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", onPointer, true);
    };
  }, [open, canPortal, place]);

  const onPanelKey = (event: React.KeyboardEvent) => {
    if (event.key === "Escape" && detailsRef.current?.open) {
      event.stopPropagation();
      detailsRef.current.open = false;
      setOpen(false);
      (detailsRef.current.querySelector("summary") as HTMLElement | null)?.focus();
    }
  };

  const panel = (
    <div ref={panelRef} onKeyDown={onPanelKey} className="sb-live-more-panel" data-portaled={canPortal ? "1" : undefined}
      style={canPortal ? (style ?? { position: "fixed", zIndex: 2000, visibility: "hidden" }) : undefined}>
      {children}
    </div>
  );

  return (
    <details ref={detailsRef} className="sb-live-more" onKeyDown={onPanelKey}>
      <summary className="sb-button" data-testid="live-more">More</summary>
      {open ? (canPortal ? createPortal(panel, document.body) : panel) : null}
    </details>
  );
}
