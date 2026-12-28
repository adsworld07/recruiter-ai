import type { ComparisonTableBlock as ComparisonTableBlockType } from "../types";
import { EvidenceStateIcon, evidenceStateLabel } from "./evidence-state";

export function ComparisonTableBlock({ block }: { block: ComparisonTableBlockType }) {
  const getIcon = (state: string | undefined) =>
    state ? (
      <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "13px", color: "var(--text-secondary)" }}>
        <EvidenceStateIcon state={state} size={14} />
        {evidenceStateLabel(state)}
      </span>
    ) : (
      <span style={{ fontSize: "13px", color: "var(--text-tertiary)" }}>—</span>
    );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      {block.key_difference && (
        <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--text-primary)" }}>
          {block.key_difference}
        </div>
      )}

      <div style={{ overflowX: "auto", border: "1px solid var(--border-subtle)", borderRadius: "var(--radius-lg)", background: "var(--bg-surface)" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px", textAlign: "left" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", background: "var(--bg-root)" }}>
              <th style={{ padding: "12px", fontWeight: 500, color: "var(--text-secondary)", width: "30%" }}>Characteristic</th>
              {block.columns.map((col, i) => (
                <th key={i} style={{ padding: "12px", fontWeight: 500, color: "var(--text-primary)" }}>
                  {col.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.characteristics.map((char, i) => (
              <tr key={i} style={{ borderBottom: i === block.characteristics.length - 1 ? "none" : "1px solid var(--border-subtle)" }}>
                <td style={{ padding: "12px", color: "var(--text-secondary)", fontWeight: 500 }}>
                  {char}
                </td>
                {block.columns.map((col, j) => (
                  <td key={j} style={{ padding: "12px", textAlign: "center" }}>
                    <div style={{ display: "flex", justifyContent: "center" }}>
                      {getIcon(col.assessments[char])}
                    </div>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
