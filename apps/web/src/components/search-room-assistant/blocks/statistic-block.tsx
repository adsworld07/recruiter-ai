import type { StatisticBlock as StatisticBlockType } from "../types";

export function StatisticBlock({ block }: { block: StatisticBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        padding: "16px",
        background: "var(--panel)",
        border: "1px solid var(--rule)",
        borderRadius: "var(--round-l)",
      }}
    >
      <div style={{ fontSize: "13px", color: "var(--text-2)", letterSpacing: "0", fontWeight: 500, marginBottom: "4px" }}>
        {block.label}
      </div>
      <div style={{ fontSize: "24px", fontWeight: 600, color: "var(--text)" }}>
        {block.value}
      </div>
      {block.detail && (
        <div style={{ fontSize: "13px", color: "var(--text-3)", marginTop: "4px" }}>
          {block.detail}
        </div>
      )}
    </div>
  );
}
