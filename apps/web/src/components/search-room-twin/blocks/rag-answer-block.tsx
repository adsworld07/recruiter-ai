import type { RagAnswerBlock as RagAnswerBlockType } from "../types";
import { Search } from "lucide-react";

export function RagAnswerBlock({ block }: { block: RagAnswerBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "12px",
        padding: "16px",
        background: "var(--color-surface)",
        border: "1px solid var(--color-border-subtle)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "var(--color-text-secondary)", fontSize: "13px", fontWeight: 500 }}>
        <Search size={14} aria-hidden />
        From {block.candidate_name}&apos;s resume
      </div>
      
      <div style={{ fontSize: "15px", fontWeight: 500, color: "var(--text-primary)" }}>
        {block.conclusion}
      </div>
      
      {block.spans.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "8px", marginTop: "4px" }}>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 500 }}>
            Quoted from the resume
          </div>
          {block.spans.map((span, i) => (
            <div
              key={i}
              style={{
                fontSize: "13px",
                lineHeight: 1.5,
                color: "var(--text-secondary)",
                paddingLeft: "12px",
                borderLeft: "2px solid var(--border-subtle)",
              }}
            >
              &ldquo;{span}&rdquo;
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
