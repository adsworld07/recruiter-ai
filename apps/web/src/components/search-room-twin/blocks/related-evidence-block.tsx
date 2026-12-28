import type { RelatedEvidenceBlock as RelatedEvidenceBlockType } from "../types";
import { FileText } from "lucide-react";

/** Evidence of something close to the requirement, but not the requirement itself. */
export function RelatedEvidenceBlock({ block }: { block: RelatedEvidenceBlockType }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--color-text-primary)" }}>
        {block.characteristic_name ? `Related to ${block.characteristic_name}` : "Related evidence"}
        {block.candidate_name ? (
          <span style={{ fontWeight: 400, color: "var(--color-text-tertiary)" }}> · {block.candidate_name}</span>
        ) : null}
      </div>
      <p style={{ margin: 0, fontSize: "14px", lineHeight: 1.5, color: "var(--color-text-secondary)" }}>{block.explanation}</p>
      {block.evidence_items.map((item, i) => (
        <blockquote
          key={item.evidence_id ?? i}
          style={{
            margin: 0,
            display: "flex",
            gap: "10px",
            padding: "10px 12px",
            background: "var(--color-surface)",
            border: "1px solid var(--color-border-subtle)",
            borderRadius: "var(--radius-lg)",
            fontSize: "14px",
            lineHeight: 1.5,
            color: "var(--color-text-primary)",
          }}
        >
          <FileText size={15} aria-hidden style={{ color: "var(--color-text-tertiary)", flexShrink: 0, marginTop: "2px" }} />
          <span>&ldquo;{item.text}&rdquo;</span>
        </blockquote>
      ))}
    </div>
  );
}
