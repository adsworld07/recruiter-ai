import type { CandidateCardBlock as CandidateCardBlockType } from "../types";
import { EvidenceStateIcon, evidenceStateLabel } from "./evidence-state";
import { inPanelWords } from "@/lib/panel-words";
import { useRouter, useParams } from "next/navigation";

export function CandidateCardBlock({ block }: { block: CandidateCardBlockType }) {
  const router = useRouter();
  const params = useParams();

  const handleSelect = () => {
    if (params.id) {
      router.push(`/goals/${params.id}?candidate=${block.application_id}`, { scroll: false });
    }
  };

  return (
    <div
      onClick={handleSelect}
      style={{
        padding: "16px",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-subtle)",
        borderRadius: "var(--radius-lg)",
        display: "flex",
        flexDirection: "column",
        gap: "12px",
        cursor: "pointer",
        transition: "background 0.2s, borderColor 0.2s",
      }}
      onMouseOver={(e) => e.currentTarget.style.borderColor = "var(--border-strong)"}
      onMouseOut={(e) => e.currentTarget.style.borderColor = "var(--border-subtle)"}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
        <div>
          <h4 style={{ margin: 0, fontSize: "16px", fontWeight: 500, color: "var(--text-primary)" }}>
            {block.name}
          </h4>
          {block.summary && (
            <p style={{ margin: "4px 0 0 0", fontSize: "13px", color: "var(--text-secondary)" }}>
              {inPanelWords(block.summary)}
            </p>
          )}
        </div>
        <div
          style={{
            background: "var(--bg-root)",
            padding: "4px 8px",
            borderRadius: "var(--radius-md)",
            fontSize: "13px",
            fontWeight: 500,
            color: "var(--text-secondary)",
            border: "1px solid var(--border-subtle)",
          }}
        >
          {block.core_met}/{block.core_total} must-haves shown
        </div>
      </div>

      {block.assessments.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
          {block.assessments.map((a, i) => (
            <div key={i} style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "13px", color: "var(--text-secondary)" }}>
              <EvidenceStateIcon state={a.state} />
              <span>{a.characteristic}</span>
              <span style={{ color: "var(--text-tertiary)" }}>· {a.label ? inPanelWords(a.label) : evidenceStateLabel(a.state)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
