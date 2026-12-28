"use client";

import type { ReactNode } from "react";
import { LoadingState } from "@/components/ui/state";
import styles from "./admin.module.css";

export function Tile({ label, value, note, warn }: { label: string; value: ReactNode; note?: ReactNode; warn?: boolean }) {
  return (
    <div className={`${styles.tile} ${warn ? styles.tileWarn : ""}`}>
      <span className={styles.tileLabel}>{label}</span>
      <span className={styles.tileValue}>{value}</span>
      {note && <span className={styles.tileNote}>{note}</span>}
    </div>
  );
}

export function Panel({ title, hint, actions, children }: { title: string; hint?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className={styles.panel} aria-label={title}>
      <div className={styles.panelHeader}>
        <div>
          <h2 className={styles.panelTitle}>{title}</h2>
          {hint && <p className={styles.panelHint}>{hint}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Loadable({ loading, error, retry, children }: { loading: boolean; error: string | null; retry: () => void; children: ReactNode }) {
  if (error) {
    return (
      <div className={styles.banner} role="alert">
        {error}{" "}
        <button type="button" className={styles.chartToggle} onClick={retry}>Try again</button>
      </div>
    );
  }
  if (loading && !children) return <LoadingState text="Loading…" />;
  return <>{children}</>;
}

export function Meter({ value, max, label }: { value: number; max: number; label: string }) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div className={styles.meter} role="meter" aria-valuenow={value} aria-valuemin={0} aria-valuemax={max} aria-label={label}>
      <div className={`${styles.meterFill} ${pct >= 80 ? styles.meterWarn : ""}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function KeyCounts({ counts, empty = "None" }: { counts: Record<string, number>; empty?: string }) {
  const entries = Object.entries(counts).filter(([, v]) => v > 0);
  if (entries.length === 0) return <span className={styles.muted}>{empty}</span>;
  return (
    <span>
      {entries.map(([k, v], i) => (
        <span key={k}>
          {i > 0 && " · "}
          {k.replace(/_/g, " ")} <strong style={{ fontVariantNumeric: "tabular-nums" }}>{v.toLocaleString("en-GB")}</strong>
        </span>
      ))}
    </span>
  );
}
