"use client";

import { useState } from "react";
import styles from "./admin.module.css";

export interface IntervalPoint {
  label: string; // x label (a commit)
  detail: string; // tooltip line (run, date, count)
  rate: number | null;
  low: number | null;
  high: number | null;
}

/**
 * One metric across runs: a dot for the rate and a whisker for its Wilson 95%
 * bracket, on a fixed 0–100% axis so families can be compared by eye. One hue
 * (the accent), so no legend; the tooltip names the run; the table toggle gives
 * the same numbers as text.
 */
export function IntervalChart({ title, points, height = 128 }: { title: string; points: IntervalPoint[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const width = 300;
  const pad = { top: 10, bottom: 20, left: 40, right: 8 };
  const plotH = height - pad.top - pad.bottom;
  const slot = (width - pad.left - pad.right) / Math.max(1, points.length);
  const y = (v: number) => pad.top + plotH - v * plotH;
  const x = (i: number) => pad.left + i * slot + slot / 2;
  const labelEvery = Math.ceil(points.length / 5);
  const pct = (v: number | null) => (v === null ? "—" : `${Math.round(v * 100)}%`);

  if (asTable) {
    return (
      <div>
        <table className={styles.table} aria-label={title}>
          <thead><tr><th>Run</th><th className={styles.num}>Rate</th><th className={styles.num}>95% CI</th></tr></thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.detail}>
                <td>{p.detail}</td>
                <td className={styles.num}>{pct(p.rate)}</td>
                <td className={styles.num}>{p.low === null ? "—" : `${Math.floor((p.low ?? 0) * 100)}–${Math.ceil((p.high ?? 0) * 100)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <button type="button" className={styles.chartToggle} onClick={() => setAsTable(false)}>Show chart</button>
      </div>
    );
  }

  return (
    <div className={styles.chartWrap}>
      <svg className={styles.chart} viewBox={`0 0 ${width} ${height}`} role="img"
        aria-label={`${title}: ${points.map((p) => `${p.label} ${pct(p.rate)}`).join(", ")}`}
        onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((g) => (
          <g key={g}>
            <line className={styles.chartGrid} x1={pad.left} x2={width - pad.right} y1={y(g)} y2={y(g)} />
            <text className={styles.chartLabel} x={pad.left - 4} y={y(g) + 3} textAnchor="end">{g * 100}%</text>
          </g>
        ))}
        {points.length > 1 && (
          <polyline className={styles.chartLine}
            points={points.map((p, i) => (p.rate === null ? null : `${x(i)},${y(p.rate)}`)).filter(Boolean).join(" ")} />
        )}
        {points.map((p, i) => (
          <g key={p.detail} onMouseEnter={() => setHover(i)}>
            <rect x={pad.left + i * slot} y={pad.top} width={slot} height={plotH} fill="transparent" />
            {p.low !== null && p.high !== null && (
              <line className={styles.chartWhisker} x1={x(i)} x2={x(i)} y1={y(p.low)} y2={y(p.high)} />
            )}
            {p.rate !== null && <circle className={hover === i ? styles.chartDotHover : styles.chartDot} cx={x(i)} cy={y(p.rate)} r={4} />}
            {i % labelEvery === 0 && (
              <text className={styles.chartLabel} x={x(i)} y={height - 5} textAnchor="middle">{p.label}</text>
            )}
          </g>
        ))}
      </svg>
      {hover !== null && points[hover] && (
        <div className={styles.tooltip} role="status"
          style={{ left: `${(x(hover) / width) * 100}%`, top: `${(y(points[hover].rate ?? 0) / height) * 100}%` }}>
          {points[hover].detail}: <strong>{pct(points[hover].rate)}</strong>
        </div>
      )}
      <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 2 }}>
        <button type="button" className={styles.chartToggle} onClick={() => setAsTable(true)}>Show table</button>
      </div>
    </div>
  );
}
