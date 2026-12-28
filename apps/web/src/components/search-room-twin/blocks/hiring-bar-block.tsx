import type { HiringBarBlock as HiringBarBlockType } from "../types";

export function HiringBarBlock({ block }: { block: HiringBarBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "16px",
        padding: "16px",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-subtle)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      {block.narrative && (
        <div style={{ fontSize: "15px", lineHeight: 1.5, color: "var(--text-primary)" }}>
          {block.narrative}
        </div>
      )}

      {block.characteristics.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "12px", borderTop: "1px solid var(--border-subtle)", paddingTop: "12px" }}>
          {block.characteristics.map((char, i) => (
            <div key={i} style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <h5 style={{ margin: 0, fontSize: "14px", fontWeight: 500, color: "var(--text-primary)" }}>{char.name}</h5>
                <span style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>
                  {char.importance === "must_have" || char.importance === "required" ? "Must-have" : "Nice-to-have"}
                </span>
              </div>
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-secondary)", lineHeight: 1.4 }}>
                {char.description}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
