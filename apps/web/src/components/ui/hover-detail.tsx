"use client";

/**
 * A detail shown on hover AND on keyboard focus (never hover only): the trigger
 * is focusable, describes itself by the detail, and Escape hides it. Drawn in a
 * fixed layer so a table's overflow can't cut it off.
 */

import { useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

export function HoverDetail({ children, detail, className, label }: {
  children: ReactNode;
  detail: ReactNode;
  className?: string;
  /** Read by a screen reader with the trigger, e.g. "Must-haves: Meets 4 of 4". */
  label?: string;
}) {
  const id = useId();
  const ref = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; up: boolean } | null>(null);
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const up = r.bottom + 220 > window.innerHeight && r.top > 220;
    setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - 300)), top: up ? r.top - 6 : r.bottom + 6, up });
  };
  const hide = () => setAt(null);
  return (
    <span
      ref={ref}
      tabIndex={0}
      className={className}
      aria-label={label}
      aria-describedby={at ? id : undefined}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      onKeyDown={(e) => { if (e.key === "Escape" && at) { e.stopPropagation(); hide(); } }}
      onClick={(e) => e.stopPropagation()}
    >
      {children}
      {at && typeof document !== "undefined" && createPortal(
        <div
          id={id}
          role="tooltip"
          className="ui-hover-detail"
          style={{ left: at.left, top: at.top, transform: at.up ? "translateY(-100%)" : undefined }}
        >
          {detail}
        </div>,
        document.body,
      )}
    </span>
  );
}
