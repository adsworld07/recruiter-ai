import type { ComparisonTableBlock as ComparisonTableBlockType } from "../types";
import { EvidenceStateMark } from "./evidence-state";

export function ComparisonTableBlock({ block }: { block: ComparisonTableBlockType }) {
  const getIcon = (state: string | undefined) =>
    state ? (
      <EvidenceStateMark state={state} />
    ) : (
      <span style={{ fontSize: "13px", color: "var(--text-3)" }}>—</span>
    );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      {block.key_difference && (
        <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--text)" }}>
          {block.key_difference}
        </div>
      )}

      <div style={{ overflowX: "auto", border: "1px solid var(--rule)", borderRadius: "var(--round-l)", background: "var(--panel)" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px", textAlign: "left" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--rule)", background: "var(--ground)" }}>
              <th style={{ padding: "12px", fontWeight: 500, color: "var(--text-2)", width: "30%" }}>Characteristic</th>
              {block.columns.map((col, i) => (
                <th key={i} style={{ padding: "12px", fontWeight: 500, color: "var(--text)" }}>
                  {col.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.characteristics.map((char, i) => (
              <tr key={i} style={{ borderBottom: i === block.characteristics.length - 1 ? "none" : "1px solid var(--rule)" }}>
                <td style={{ padding: "12px", color: "var(--text-2)", fontWeight: 500 }}>
                  {char}
                </td>
                {block.columns.map((col, j) => (
                  <td key={j} style={{ padding: "12px" }}>
                    {getIcon(col.assessments[char])}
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
