import type { ErrorBlock as ErrorBlockType } from "../types";
import { AlertCircle } from "lucide-react";

export function ErrorBlock({ block }: { block: ErrorBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        gap: "12px",
        padding: "12px 14px",
        background: "var(--panel)",
        border: "1px solid var(--rule)",
        borderRadius: "var(--round-l)",
        color: "var(--text)",
      }}
    >
      <AlertCircle size={16} aria-hidden style={{ flexShrink: 0, marginTop: "2px", color: "var(--danger)" }} />
      <div>
        <p role="alert" style={{ margin: 0, fontSize: "14px", lineHeight: 1.5 }}>
          {block.message}
        </p>
        {!block.recoverable && (
          <p style={{ margin: "4px 0 0 0", fontSize: "13px", color: "var(--text-2)" }}>
            Refresh the page and try again.
          </p>
        )}
      </div>
    </div>
  );
}
