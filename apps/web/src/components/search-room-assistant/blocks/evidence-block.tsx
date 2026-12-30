import type { EvidenceBlock as EvidenceBlockType } from "../types";
import { Cited } from "@/components/cited";

export function EvidenceBlock({ block }: { block: EvidenceBlockType }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      {block.characteristic_name && (
        <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--text)" }}>
          Evidence for {block.characteristic_name}
        </div>
      )}
      <div>
        {block.items.map((item, i) => <Cited key={item.evidence_id ?? i}>{item.text}</Cited>)}
      </div>
    </div>
  );
}
