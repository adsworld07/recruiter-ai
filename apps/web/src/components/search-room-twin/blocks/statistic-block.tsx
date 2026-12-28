import type { StatisticBlock as StatisticBlockType } from "../types";

export function StatisticBlock({ block }: { block: StatisticBlockType }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        padding: "16px",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-subtle)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      <div style={{ fontSize: "13px", color: "var(--text-secondary)", letterSpacing: "0", fontWeight: 500, marginBottom: "4px" }}>
        {block.label}
      </div>
      <div style={{ fontSize: "24px", fontWeight: 600, color: "var(--text-primary)" }}>
        {block.value}
      </div>
      {block.detail && (
        <div style={{ fontSize: "13px", color: "var(--text-tertiary)", marginTop: "4px" }}>
          {block.detail}
        </div>
      )}
    </div>
  );
}
