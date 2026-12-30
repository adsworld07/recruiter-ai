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
        background: "var(--panel)",
        border: "1px solid var(--rule)",
        borderRadius: "var(--round-l)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "var(--text-2)", fontSize: "13px", fontWeight: 500 }}>
        <Search size={14} aria-hidden />
        From {block.candidate_name}&apos;s resume
      </div>
      
      <div style={{ fontSize: "15px", fontWeight: 500, color: "var(--text)" }}>
        {block.conclusion}
      </div>
      
      {block.spans.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "8px", marginTop: "4px" }}>
          <div style={{ fontSize: "12px", color: "var(--text-3)", fontWeight: 500 }}>
            Quoted from the resume
          </div>
          {block.spans.map((span, i) => (
            <div
              key={i}
              style={{
                fontSize: "13px",
                lineHeight: 1.5,
                color: "var(--text-2)",
                paddingLeft: "12px",
                borderLeft: "2px solid var(--rule)",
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
