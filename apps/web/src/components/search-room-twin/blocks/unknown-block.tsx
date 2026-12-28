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
        background: "var(--color-surface)",
        border: "1px solid var(--color-border-subtle)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      <HelpCircle size={16} aria-hidden style={{ flexShrink: 0, color: "var(--color-text-tertiary)", marginTop: "2px" }} />
      <div style={{ minWidth: 0 }}>
        <p style={{ margin: 0, fontSize: "14px", fontWeight: 500, color: "var(--color-text-primary)" }}>
          {block.characteristic_name ? `${block.characteristic_name}: not settled yet` : "Not settled yet"}
          {block.candidate_name ? (
            <span style={{ fontWeight: 400, color: "var(--color-text-tertiary)" }}> · {block.candidate_name}</span>
          ) : null}
        </p>
        <p style={{ margin: "4px 0 0", fontSize: "14px", lineHeight: 1.5, color: "var(--color-text-secondary)" }}>{inPanelWords(block.explanation)}</p>
        {block.note && (
          <p style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--color-text-tertiary)" }}>{block.note}</p>
        )}
      </div>
    </div>
  );
}
