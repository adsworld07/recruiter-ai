"use client";

import { X } from "lucide-react";
import { useId, useRef, type ReactNode } from "react";
import { useDialogFocus } from "@/lib/use-dialog-focus";

/** A centred dialog with a title, a close button and Escape. Mount it only while it is open.
 * `footer` stays in sight while the rest scrolls. */
export function Modal({ title, onClose, children, footer, width = 560 }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; width?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useDialogFocus(ref, true, onClose);
  return (
    <div
      role="dialog" aria-modal="true" aria-labelledby={id}
      style={{ position: "fixed", inset: 0, background: "var(--scrim)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000, padding: "16px" }}
    >
      <div
        ref={ref} tabIndex={-1}
        style={{ background: "var(--color-surface)", borderRadius: "var(--radius-lg)", width: "100%", maxWidth: `${width}px`, maxHeight: "90vh", overflow: "auto", padding: footer ? "20px 20px 0" : "20px", color: "var(--color-text-primary)", textAlign: "left" }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "12px", marginBottom: "12px" }}>
          <h2 id={id} style={{ fontSize: "16px", fontWeight: 500, margin: 0 }}>{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" style={{ background: "none", border: "none", cursor: "pointer", color: "var(--color-text-tertiary)", padding: "2px", display: "flex" }}>
            <X size={18} />
          </button>
        </div>
        {children}
        {footer && (
          <div data-modal-footer style={{ position: "sticky", bottom: 0, background: "var(--color-surface)", borderTop: "1px solid var(--color-border-subtle)", margin: "14px -20px 0", padding: "12px 20px" }}>
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
