import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
// @ts-expect-error react-dom ships no type declarations in this project
import { createPortal } from "react-dom";
import { useFocusEffect, usePathname } from "expo-router";

/**
 * Live view (Frames tab) "More" menu. The panel is rendered in a portal on document.body so no
 * ancestor stacking context (position:relative; z-index:0) or overflow:hidden can cover or clip it,
 * and it is anchored under the More button, clamped inside the viewport at every width.
 */
export function LiveMorePanel({
  children,
  summaryClassName = "sb-button",
  summaryLabel = "More",
  summaryContent,
  detailsClassName = "sb-live-more",
}: {
  children: ReactNode;
  summaryClassName?: string;
  summaryLabel?: string;
  summaryContent?: ReactNode;
  detailsClassName?: string;
}) {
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
    setStyle({ position: "fixed", zIndex: 30, top, left, right: "auto", bottom: "auto", width, maxWidth: width,
      maxHeight, overflowY: "auto", overscrollBehavior: "contain", boxSizing: "border-box" });
  }, []);

  const close = useCallback(() => {
    const details = detailsRef.current;
    if (details?.open) details.open = false;
    setOpen(false);
  }, []);

  // The router keeps this screen mounted on navigation (e.g. "Add subs" -> /asiair): never leave the
  // body portal floating over the next page.
  const pathname = usePathname();
  useEffect(() => {
    close();
  }, [pathname, close]);
  useFocusEffect(useCallback(() => () => close(), [close]));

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

  const onPanelClick = (event: React.MouseEvent) => {
    const el = event.target as HTMLElement | null;
    // Any action (button or link) inside the panel opens a dialog, toggles a view or navigates: close the panel.
    if (el && el.closest("button, a, [role=button]")) close();
  };

  const panel = (
    <div ref={panelRef} tabIndex={-1} onKeyDown={onPanelKey} onPointerDown={(event) => {
        const el = event.target as HTMLElement | null;
        if (!el || !el.closest("button, a, input, select, textarea, summary, [tabindex]")) {
          event.preventDefault(); // keep focus movable to the panel so Escape works after clicking plain text
          panelRef.current?.focus({ preventScroll: true });
        }
      }} onClick={onPanelClick} className="sb-live-more-panel" data-testid="live-more-menu" data-portaled={canPortal ? "1" : undefined}
      style={canPortal ? (style ?? { position: "fixed", zIndex: 30, visibility: "hidden" }) : undefined}>
      {children}
    </div>
  );

  return (
    <details ref={detailsRef} className={detailsClassName} onKeyDown={onPanelKey}>
      <summary className={summaryClassName} aria-label={summaryLabel} data-testid="live-more">{summaryContent ?? summaryLabel}</summary>
      {canPortal ? createPortal(open ? panel : null, document.body) : (open ? panel : null)}
      {open ? null : <div hidden data-testid="live-more-closed">{children}</div>}
    </details>
  );
}
