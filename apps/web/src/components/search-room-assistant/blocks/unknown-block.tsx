import type { UnknownBlock as UnknownBlockType } from "../types";
import { HelpCircle } from "lucide-react";
import { inPanelWords } from "@/lib/panel-words";

/** Something the resume does not establish: said plainly, never as a verdict. */
export function UnknownBlock({ block }: { block: UnknownBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        gap: "10px",
        padding: "12px 14px",
        background: "var(--panel)",
        border: "1px solid var(--rule)",
        borderRadius: "var(--round-l)",
      }}
    >
      <HelpCircle size={16} aria-hidden style={{ flexShrink: 0, color: "var(--text-3)", marginTop: "2px" }} />
      <div style={{ minWidth: 0 }}>
        <p style={{ margin: 0, fontSize: "14px", fontWeight: 500, color: "var(--text)" }}>
          {block.characteristic_name ? `${block.characteristic_name}: not settled yet` : "Not settled yet"}
          {block.candidate_name ? (
            <span style={{ fontWeight: 400, color: "var(--text-3)" }}> · {block.candidate_name}</span>
          ) : null}
        </p>
        <p style={{ margin: "4px 0 0", fontSize: "14px", lineHeight: 1.5, color: "var(--text-2)" }}>{inPanelWords(block.explanation)}</p>
        {block.note && (
          <p style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--text-3)" }}>{block.note}</p>
        )}
      </div>
    </div>
  );
}
