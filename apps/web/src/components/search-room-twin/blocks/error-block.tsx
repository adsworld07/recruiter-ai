import type { ErrorBlock as ErrorBlockType } from "../types";
import { AlertCircle } from "lucide-react";

export function ErrorBlock({ block }: { block: ErrorBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        gap: "12px",
        padding: "12px 14px",
        background: "var(--color-surface)",
        border: "1px solid var(--color-border)",
        borderRadius: "var(--radius-lg)",
        color: "var(--color-text-primary)",
      }}
    >
      <AlertCircle size={16} aria-hidden style={{ flexShrink: 0, marginTop: "2px", color: "var(--color-danger)" }} />
      <div>
        <p role="alert" style={{ margin: 0, fontSize: "14px", lineHeight: 1.5 }}>
          {block.message}
        </p>
        {!block.recoverable && (
          <p style={{ margin: "4px 0 0 0", fontSize: "13px", color: "var(--color-text-secondary)" }}>
            Refresh the page and try again.
          </p>
        )}
      </div>
    </div>
  );
}
