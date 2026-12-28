"use client";

import { useState } from "react";
import * as api from "@/lib/api";
import type { SourcingPlanBlock as SourcingPlanBlockType, SourcingQueryItem } from "../types";
import { ExternalLink, Copy, Check, Compass, ChevronDown, ChevronUp, Play, CheckCircle2 } from "lucide-react";

export function SourcingPlanBlock({ block }: { block: SourcingPlanBlockType }) {
  const [copiedPlatform, setCopiedPlatform] = useState<string | null>(null);
  const [expandedTips, setExpandedTips] = useState<Record<string, boolean>>({});
  const [isLaunching, setIsLaunching] = useState(false);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [launchError, setLaunchError] = useState<string | null>(null);

  const handleCopy = async (platform: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPlatform(platform);
      setTimeout(() => setCopiedPlatform(null), 2000);
    } catch {
      // fallback
    }
  };

  const toggleTips = (platform: string) => {
    setExpandedTips((prev) => ({
      ...prev,
      [platform]: !prev[platform],
    }));
  };

  const handleLaunchRun = async () => {
    setIsLaunching(true);
    setLaunchError(null);
    try {
      const run = await api.createSourcingRun(block.hiring_goal_id, {
        sources: block.sources,
        target_count: block.target_count,
      });
      setActiveRunId(run.id);
    } catch (err: any) {
      setLaunchError(err.message || "Failed to launch sourcing run");
    } finally {
      setIsLaunching(false);
    }
  };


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
              Sourcing plan
            </span>
          </div>
          <h4 style={{ margin: 0, fontSize: "16px", fontWeight: 500, color: "var(--text-primary)" }}>
            {block.role_title}
          </h4>
        </div>
        <span
          style={{
            fontSize: "13px",
            color: "var(--text-tertiary)",
            whiteSpace: "nowrap",
          }}
        >
          Aiming for {block.target_count} candidates
        </span>
      </div>

      {/* Platform Query Cards */}
      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        {block.queries.map((q: SourcingQueryItem) => {
          const tipsOpen = expandedTips[q.platform] ?? false;

          return (
            <div
              key={q.platform}
              style={{
                border: "1px solid var(--border-subtle)",
                borderRadius: "var(--radius-lg)",
                padding: "12px",
                background: "var(--bg-root)",
                display: "flex",
                flexDirection: "column",
                gap: "8px",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span style={{ fontWeight: 500, fontSize: "14px", color: "var(--text-primary)" }}>
                    {q.platform_name}
                  </span>
                  <span
                    style={{
                      fontSize: "12px",
                      color: "var(--text-tertiary)",
                    }}
                  >
                    You run this
                  </span>
                </div>

                <a
                  href={q.target_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "4px",
                    fontSize: "13px",
                    fontWeight: 500,
                    color: "var(--color-text-primary)",
                    textDecoration: "none",
                    padding: "4px 8px",
                    borderRadius: "var(--radius-md)",
                    background: "var(--color-surface)",
                    border: "1px solid var(--border-subtle)",
                  }}
                >
                  <span>Open search</span>
                  <ExternalLink size={12} />
                </a>
              </div>

              {/* Boolean Expression Box */}
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  background: "var(--color-surface)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: "var(--radius-md)",
                  padding: "6px 10px",
                  gap: "8px",
                }}
              >
                <code
                  style={{
                    fontSize: "12px",
                    fontFamily: "var(--font-mono)",
                    color: "var(--text-primary)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                    flex: 1,
                  }}
                  title={q.boolean_expression}
                >
                  {q.boolean_expression}
                </code>
                <button
                  type="button"
                  onClick={() => handleCopy(q.platform, q.boolean_expression)}
                  title="Copy search query"
                  style={{
                    background: "transparent",
                    border: "none",
                    cursor: "pointer",
                    display: "flex",
                    alignItems: "center",
                    gap: "4px",
                    fontSize: "12px",
                    color: copiedPlatform === q.platform ? "var(--color-success)" : "var(--text-secondary)",
                    padding: "2px 4px",
                  }}
                >
                  {copiedPlatform === q.platform ? (
                    <>
                      <Check size={12} />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy size={12} />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              </div>

              {/* Search Tips Accordion */}
              {q.search_tips && q.search_tips.length > 0 && (
                <div>
                  <button
                    type="button"
                    onClick={() => toggleTips(q.platform)}
                    style={{
                      background: "transparent",
                      border: "none",
                      padding: "2px 0",
                      fontSize: "12px",
                      color: "var(--text-secondary)",
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: "4px",
                    }}
                  >
                    <span>{tipsOpen ? "Hide search tips" : `Show search tips (${q.search_tips.length})`}</span>
                    {tipsOpen ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                  </button>

                  {tipsOpen && (
                    <ul
                      style={{
                        margin: "6px 0 0 0",
                        paddingLeft: "16px",
                        fontSize: "12px",
                        color: "var(--text-secondary)",
                        lineHeight: 1.4,
                      }}
                    >
                      {q.search_tips.map((tip: string, idx: number) => (
                        <li key={idx} style={{ marginBottom: "2px" }}>
                          {tip}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Instructions / Extension Callout */}
      {block.instructions && block.instructions.length > 0 && (
        <div
          style={{
            fontSize: "13px",
            color: "var(--color-text-secondary)",
            lineHeight: 1.5,
          }}
        >
          <div style={{ fontWeight: 500, marginBottom: "4px", color: "var(--color-text-primary)" }}>
            Adding people
          </div>
          <ol style={{ margin: 0, paddingLeft: "16px" }}>
            {block.instructions.map((inst: string, i: number) => (
              <li key={i}>{inst}</li>
            ))}
          </ol>
        </div>
      )}

      {/* Action / Launch Session */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: "4px" }}>
        {activeRunId ? (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "6px",
              color: "var(--color-text-secondary)",
              fontSize: "13px",
            }}
          >
            <CheckCircle2 size={15} style={{ color: "var(--color-success)" }} aria-hidden />
            <span>Tracking this run. People you add with the Chrome extension count here.</span>
          </div>
        ) : (
          <button
            type="button"
            onClick={handleLaunchRun}
            disabled={isLaunching}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              background: "var(--brand-primary)",
              color: "var(--white)",
              border: "none",
              padding: "7px 14px",
              borderRadius: "var(--radius-md)",
              fontSize: "13px",
              fontWeight: 500,
              cursor: isLaunching ? "not-allowed" : "pointer",
              opacity: isLaunching ? 0.7 : 1,
            }}
          >
            <Play size={13} />
            <span>{isLaunching ? "Starting…" : "Track this sourcing run"}</span>
          </button>
        )}

        {launchError && (
          <span style={{ fontSize: "12px", color: "var(--color-danger)" }}>
            {launchError}
          </span>
        )}
      </div>
    </div>
  );
}
