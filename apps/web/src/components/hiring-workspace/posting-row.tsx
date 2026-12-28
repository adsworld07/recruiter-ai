"use client";

import { useState } from "react";
import { BrandLabel } from "@/components/ui/brand-logo";
import type { BrandId } from "@/lib/brands";

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="hw-btn-secondary"
      style={{ padding: "4px 10px", fontSize: "12px" }}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 2000);
        } catch {
          setDone(false);
        }
      }}
    >
      {done ? "Copied" : label}
    </button>
  );
}

/** One place a job can be posted. `brand` puts the site's logo beside its name (D60). */
export function Row({ name, state, brand, children }: { name: string; state: string; brand?: BrandId; children?: React.ReactNode }) {
  return (
    <li style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "10px", flexWrap: "wrap", padding: "8px 0", borderTop: "1px solid var(--color-border-subtle)" }}>
      <span style={{ minWidth: 0 }}>
        <strong style={{ fontSize: "13px" }}>{brand ? <BrandLabel brand={brand}>{name}</BrandLabel> : name}</strong>
        <span style={{ display: "block", fontSize: "12px", color: "var(--color-text-secondary)" }}>{state}</span>
      </span>
      <span style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>{children}</span>
    </li>
  );
}
