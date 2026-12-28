import type { CandidateListBlock as CandidateListBlockType } from "../types";
import { ChevronRight } from "lucide-react";
import { useRouter, useParams } from "next/navigation";

export function CandidateListBlock({ block }: { block: CandidateListBlockType }) {
  const router = useRouter();
  const params = useParams();

  const handleSelect = (appId: string) => {
    if (params.id) {
      router.push(`/goals/${params.id}?candidate=${appId}`, { scroll: false });
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px", width: "100%", margin: "8px 0" }}>
      {block.title && (
        <h4 style={{ margin: 0, fontSize: "15px", fontWeight: 500, color: "var(--text-primary)" }}>
          {block.title}
        </h4>
      )}
      <div style={{ display: "flex", flexDirection: "column", background: "var(--color-surface)", borderRadius: "var(--radius-lg)", border: "1px solid var(--border-subtle)", overflow: "hidden" }}>
        {block.candidates.map((card, i) => (
          <div 
            key={i} 
            onClick={() => handleSelect(card.application_id)}
            style={{ display: "flex", alignItems: "center", padding: "12px 16px", borderBottom: i < block.candidates.length - 1 ? "1px solid var(--border-subtle)" : "none", cursor: "pointer" }}
          >
            <div style={{ width: "26px", height: "26px", borderRadius: "var(--radius-lg)", background: "var(--color-surface-sunken)", color: "var(--color-text-secondary)", display: "flex", alignItems: "center", justifyContent: "center", fontSize: "12px", fontWeight: 500, marginRight: "12px", flexShrink: 0 }}>
              {card.name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase()}
            </div>
            <div style={{ flex: 1, fontSize: "15px", color: "var(--text-primary)" }}>{card.name}</div>
            <div style={{ color: "var(--text-tertiary)" }}><ChevronRight size={16} /></div>
          </div>
        ))}
      </div>
      {block.total > block.candidates.length && (
        <div style={{ fontSize: "13px", color: "var(--text-secondary)", textAlign: "center", marginTop: "4px" }}>
          and {block.total - block.candidates.length} more in the Candidates tab
        </div>
      )}
    </div>
  );
}
