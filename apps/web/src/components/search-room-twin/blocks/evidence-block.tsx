import type { EvidenceBlock as EvidenceBlockType } from "../types";
import { FileText } from "lucide-react";

export function EvidenceBlock({ block }: { block: EvidenceBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "12px",
      }}
    >
      {block.characteristic_name && (
        <div style={{ fontSize: "13px", fontWeight: 500, color: "var(--text-primary)" }}>
          Evidence for {block.characteristic_name}
        </div>
      )}
      
      <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
        {block.items.map((item, i) => (
          <div
            key={i}
            style={{
              display: "flex",
              gap: "12px",
              padding: "12px",
              background: "var(--bg-surface)",
              border: "1px solid var(--border-subtle)",
              borderLeft: `4px solid ${item.state === 'supported' ? 'var(--positive)' : item.state === 'adjacent' ? 'var(--warning)' : 'var(--border-focus)'}`,
              borderRadius: "var(--radius-md)",
            }}
          >
            <FileText size={16} style={{ color: "var(--text-tertiary)", flexShrink: 0, marginTop: "2px" }} />
            <div style={{ fontSize: "13px", lineHeight: 1.5, color: "var(--text-primary)" }}>
              "{item.text}"
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
