"use client";

import { useState } from "react";
import styles from "./admin.module.css";

export interface BarDatum {
  label: string; // shown under the bar (sparsely) and in the tooltip
  value: number;
  detail?: string; // tooltip line
}

/**
 * One series of counts over time, as bars anchored to a zero baseline.
 * One hue (the accent), so no legend; the tooltip names the period and value,
 * and "Show table" offers the same numbers as text.
 */
export function BarChart({
  data,
  title,
  format = (v) => v.toLocaleString("en-GB"),
  height = 140,
}: {
  data: BarDatum[];
  title: string;
  format?: (v: number) => string;
  height?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const width = 560;
  const pad = { top: 14, bottom: 22, left: 4, right: 4 };
  const plotH = height - pad.top - pad.bottom;
  const max = Math.max(1, ...data.map((d) => d.value));
  const slot = (width - pad.left - pad.right) / Math.max(1, data.length);
  const barW = Math.max(4, Math.min(28, slot - 6));
  const labelEvery = Math.ceil(data.length / 6);
  const total = data.reduce((s, d) => s + d.value, 0);

  if (asTable) {
    return (
      <div>
        <table className={styles.table} aria-label={title}>
          <thead>
            <tr><th>Period</th><th className={styles.num}>{title}</th></tr>
          </thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.label}><td>{d.label}</td><td className={styles.num}>{format(d.value)}</td></tr>
            ))}
          </tbody>
        </table>
        <button type="button" className={styles.chartToggle} onClick={() => setAsTable(false)}>Show chart</button>
      </div>
    );
  }

  return (
    <div className={styles.chartWrap}>
      <svg
        className={styles.chart}
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${title}: ${data.map((d) => `${d.label} ${format(d.value)}`).join(", ")}`}
        onMouseLeave={() => setHover(null)}
      >
        <line className={styles.chartAxis} x1={pad.left} x2={width - pad.right} y1={pad.top + plotH} y2={pad.top + plotH} />
        {data.map((d, i) => {
          const h = d.value === 0 ? 0 : Math.max(2, (d.value / max) * plotH);
          const x = pad.left + i * slot + (slot - barW) / 2;
          const y = pad.top + plotH - h;
          const r = Math.min(4, barW / 2, h);
          // Rounded data end, square at the baseline.
          const path = h === 0 ? "" : `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + barW - r} Q${x + barW},${y} ${x + barW},${y + r} V${y + h} Z`;
          return (
            <g key={d.label} onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)}>
              {/* Hit target: the whole column, bigger than the bar. */}
              <rect x={pad.left + i * slot} y={pad.top} width={slot} height={plotH} fill="transparent" />
              {path && <path d={path} className={hover === i ? styles.chartBarHover : styles.chartBar} />}
              {i % labelEvery === 0 && (
                <text className={styles.chartLabel} x={x + barW / 2} y={height - 6} textAnchor="middle">{d.label}</text>
              )}
            </g>
          );
        })}
        {/* Direct label on the latest value only. */}
        {data.length > 0 && (() => {
          const i = data.length - 1;
          const d = data[i];
          const h = (d.value / max) * plotH;
          return (
            <text className={styles.chartLabel} x={pad.left + i * slot + slot / 2} y={pad.top + plotH - h - 4} textAnchor="middle">
              {format(d.value)}
            </text>
          );
        })()}
      </svg>
      {hover !== null && data[hover] && (
        <div
          className={styles.tooltip}
          style={{
            left: `${((pad.left + hover * slot + slot / 2) / width) * 100}%`,
            top: `${((pad.top + plotH - (data[hover].value / max) * plotH) / height) * 100}%`,
          }}
          role="status"
        >
          {data[hover].detail || data[hover].label}: <strong>{format(data[hover].value)}</strong>
        </div>
      )}
      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 4 }}>
        <span className={styles.muted} style={{ fontSize: "var(--size-xs)" }}>Total {format(total)}</span>
        <button type="button" className={styles.chartToggle} onClick={() => setAsTable(true)}>Show table</button>
      </div>
    </div>
  );
}
