import type { HiringBarBlock as HiringBarBlockType } from "../types";

export function HiringBarBlock({ block }: { block: HiringBarBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "16px",
        padding: "16px",
        background: "var(--panel)",
        border: "1px solid var(--rule)",
        borderRadius: "var(--round-l)",
      }}
    >
      {block.narrative && (
        <div style={{ fontSize: "15px", lineHeight: 1.5, color: "var(--text)" }}>
          {block.narrative}
        </div>
      )}

      {block.characteristics.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: "12px", borderTop: "1px solid var(--rule)", paddingTop: "12px" }}>
          {block.characteristics.map((char, i) => (
            <div key={i} style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <h5 style={{ margin: 0, fontSize: "14px", fontWeight: 500, color: "var(--text)" }}>{char.name}</h5>
                <span style={{ fontSize: "12px", color: "var(--text-3)" }}>
                  {char.importance === "must_have" || char.importance === "required" ? "Must-have" : "Nice-to-have"}
                </span>
              </div>
              <p style={{ margin: 0, fontSize: "13px", color: "var(--text-2)", lineHeight: 1.4 }}>
                {char.description}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
