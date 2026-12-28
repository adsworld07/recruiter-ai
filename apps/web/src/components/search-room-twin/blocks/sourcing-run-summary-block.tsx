import { useEffect, useRef, useState } from "react";
import type { SourcingRunSummaryBlock as SourcingRunSummaryBlockType } from "../types";
import { CheckCircle2, Clock, AlertCircle, Compass } from "lucide-react";
import * as api from "@/lib/api";
import { displaySite } from "@/lib/canonical-state";
import { BrandLabel } from "@/components/ui/brand-logo";
import { brandForSource } from "@/lib/brands";

export function SourcingRunSummaryBlock({ block }: { block: SourcingRunSummaryBlockType }) {
  const [data, setData] = useState(block);

  useEffect(() => {
    setData(block);
  }, [block]);

  // Synchronize authoritative backend run counters while active or processing
  useEffect(() => {
    const isTerminal =
      (data.status.toLowerCase() === "completed" && data.processing_count === 0) ||
      data.status.toLowerCase() === "cancelled";

    if (isTerminal || !data.run_id || !data.hiring_goal_id) {
      return;
    }

    let isMounted = true;
    let timer: NodeJS.Timeout | null = null;
    let step = 0;
    const intervals = [4000, 8000, 12000];
    let isFetching = false;

    const poll = async () => {
      if (isFetching || !isMounted) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;

      isFetching = true;
      try {
        const fresh = await api.getSourcingRun(data.hiring_goal_id, data.run_id);
        if (!isMounted) return;

        setData((prev) => ({
          ...prev,
          status: fresh.status,
          imported_count: fresh.imported_count,
          completed_evaluations: fresh.completed_evaluations ?? 0,
          processing_count: fresh.processing_count ?? 0,
          failed_count: fresh.failed_count ?? 0,
          candidates:
            fresh.candidate_details?.map((cd) => ({
              application_id: cd.application_id,
              candidate_name: cd.candidate_name || "Unknown Candidate",
              source_platform: cd.source_platform,
              stage: cd.stage,
              processing_status: cd.processing_status,
              has_evaluation: Boolean(cd.decision_type) || cd.processing_status === "completed",
            })) || prev.candidates,
        }));

        const isNowTerminal =
          (fresh.status.toLowerCase() === "completed" && (fresh.processing_count ?? 0) === 0) ||
          fresh.status.toLowerCase() === "cancelled";

        if (!isNowTerminal) {
          step = Math.min(step + 1, intervals.length - 1);
          timer = setTimeout(poll, intervals[step]);
        }
      } catch {
        // Transient error: back off safely without tight loop
        if (isMounted) {
          step = Math.min(step + 1, intervals.length - 1);
          timer = setTimeout(poll, intervals[step]);
        }
      } finally {
        isFetching = false;
      }
    };

    timer = setTimeout(poll, intervals[0]);

    const handleVisibility = () => {
      if (document.visibilityState === "visible" && !isFetching) {
        step = 0;
        if (timer) clearTimeout(timer);
        timer = setTimeout(poll, 100);
      }
    };

    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      isMounted = false;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [data.run_id, data.hiring_goal_id, data.status, data.processing_count]);

  const STATUS: Record<string, { label: string; dot: string }> = {
    active: { label: "In progress", dot: "var(--color-text-secondary)" },
    completed: { label: "Finished", dot: "var(--color-success)" },
    cancelled: { label: "Stopped", dot: "var(--color-text-tertiary)" },
  };
  const statusStyle = STATUS[data.status.toLowerCase()] ?? { label: data.status, dot: "var(--color-text-tertiary)" };

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "14px",
        padding: "16px",
        background: "var(--color-surface)",
        border: "1px solid var(--border-subtle)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "4px" }}>
            <Compass size={14} style={{ color: "var(--text-tertiary)" }} />
            <span style={{ fontSize: "13px", fontWeight: 500, color: "var(--text-secondary)" }}>
              Sourcing run
            </span>
          </div>
          <h4 style={{ margin: 0, fontSize: "15px", fontWeight: 500, color: "var(--text-primary)" }}>
            Finding and reading candidates
          </h4>
        </div>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "13px", color: "var(--color-text-secondary)", whiteSpace: "nowrap" }}>
          <span aria-hidden style={{ width: 6, height: 6, borderRadius: "50%", background: statusStyle.dot }} />
          {statusStyle.label}
        </span>
      </div>

      {/* Metrics Row */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(90px, 1fr))",
          gap: "8px",
          background: "var(--color-surface-muted)",
          padding: "10px 12px",
          borderRadius: "var(--radius-lg)",
          border: "1px solid var(--color-border-subtle)",
        }}
      >
        <div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 400 }}>Target</div>
          <div style={{ fontSize: "16px", fontWeight: 500, fontVariantNumeric: "tabular-nums", color: "var(--color-text-primary)" }}>{data.target_count}</div>
        </div>
        <div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 400 }}>Added</div>
          <div style={{ fontSize: "16px", fontWeight: 500, fontVariantNumeric: "tabular-nums", color: "var(--color-text-primary)" }}>{data.imported_count}</div>
        </div>
        <div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 400 }}>Read</div>
          <div style={{ fontSize: "16px", fontWeight: 500, fontVariantNumeric: "tabular-nums", color: "var(--color-text-primary)" }}>{data.completed_evaluations}</div>
        </div>
        <div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 400 }}>Reading</div>
          <div style={{ fontSize: "16px", fontWeight: 500, fontVariantNumeric: "tabular-nums", color: "var(--color-text-primary)" }}>{data.processing_count}</div>
        </div>
        <div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", fontWeight: 400 }}>Couldn&apos;t read</div>
          <div style={{ fontSize: "16px", fontWeight: 500, fontVariantNumeric: "tabular-nums", color: data.failed_count > 0 ? "var(--color-danger)" : "var(--color-text-tertiary)" }}>
            {data.failed_count}
          </div>
        </div>
      </div>

      {/* Candidate Progress List (if any) */}
      {(() => {
        const candidates = data.recent_candidates || data.candidates || [];
        if (candidates.length === 0) return null;
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            <div style={{ fontSize: "12px", fontWeight: 500, color: "var(--color-text-tertiary)" }}>
              Added so far
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              {candidates.slice(0, 5).map((c, idx) => (
                <div
                  key={idx}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "6px 10px",
                    background: "var(--color-surface)",
                    border: "1px solid var(--color-border-subtle)",
                    borderRadius: "var(--radius-md)",
                    fontSize: "13px",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <span style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>{c.candidate_name}</span>
                    <span
                      style={{
                        fontSize: "12px",
                        padding: "1px 6px",
                        borderRadius: "var(--radius-md)",
                        background: "var(--color-surface-sunken)",
                        color: "var(--color-text-secondary)",
                      }}
                    >
                      {brandForSource(c.source_platform) ? (
                        <BrandLabel brand={brandForSource(c.source_platform)!}>{displaySite(c.source_platform)}</BrandLabel>
                      ) : (
                        displaySite(c.source_platform)
                      )}
                    </span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    {c.has_evaluation ? (
                      <span style={{ display: "flex", alignItems: "center", gap: "4px", color: "var(--color-text-secondary)", fontSize: "12px" }}>
                        <CheckCircle2 size={12} /> Read
                      </span>
                    ) : c.processing_status === "failed" ? (
                      <span style={{ display: "flex", alignItems: "center", gap: "4px", color: "var(--color-danger)", fontSize: "12px" }}>
                        <AlertCircle size={12} /> Couldn&apos;t read
                      </span>
                    ) : (
                      <span style={{ display: "flex", alignItems: "center", gap: "4px", color: "var(--color-text-tertiary)", fontSize: "12px" }}>
                        <Clock size={12} /> Reading…
                      </span>
                    )}
                  </div>
                </div>
              ))}
              {candidates.length > 5 && (
                <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", textAlign: "center", padding: "4px 0" }}>
                  and {candidates.length - 5} more
                </div>
              )}
            </div>
          </div>
        );
      })()}

      {/* Guidance */}
      {(() => {
        const guidanceItems = block.next_step_guidance
          ? [block.next_step_guidance]
          : (block.guidance || []);
        if (guidanceItems.length === 0) return null;
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: "4px", marginTop: "2px" }}>
            {guidanceItems.map((g, idx) => (
              <p key={idx} style={{ margin: 0, fontSize: "13px", lineHeight: 1.5, color: "var(--color-text-secondary)" }}>
                {g}
              </p>
            ))}
          </div>
        );
      })()}
    </div>
  );
}
