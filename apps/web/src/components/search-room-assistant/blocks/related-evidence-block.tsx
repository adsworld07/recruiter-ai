import type { RelatedEvidenceBlock as RelatedEvidenceBlockType } from "../types";
import { Cited } from "@/components/cited";

/** Evidence of something close to the requirement, but not the requirement itself. */
export function RelatedEvidenceBlock({ block }: { block: RelatedEvidenceBlockType }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--text)" }}>
        {block.characteristic_name ? `Related to ${block.characteristic_name}` : "Related evidence"}
        {block.candidate_name ? (
          <span style={{ fontWeight: 400, color: "var(--text-3)" }}> · {block.candidate_name}</span>
        ) : null}
      </div>
      <p style={{ margin: 0, fontSize: "14px", lineHeight: 1.5, color: "var(--text-2)" }}>{block.explanation}</p>
      <div>
        {block.evidence_items.map((item, i) => <Cited key={item.evidence_id ?? i}>{item.text}</Cited>)}
      </div>
    </div>
  );
}
