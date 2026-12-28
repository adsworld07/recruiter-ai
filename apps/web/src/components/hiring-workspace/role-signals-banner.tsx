"use client";

/** At most two things about a role, by counting: something is off (B-18), or the
 * recruiter keeps passing over a must-have (B-13). Nothing here changes a role
 * until they say so. */

import { useEffect, useState } from "react";
import * as api from "@/lib/api";

const box: React.CSSProperties = {
  margin: "16px 32px 0", border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: "12px 16px", background: "var(--color-surface)",
  display: "flex", gap: "12px", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", fontSize: "14px",
};

export function RoleSignalsBanner({ hiringGoalId, onEditCriteria, onShare, onChanged }: {
  hiringGoalId: string; onEditCriteria: () => void; onShare: () => void; onChanged: () => void | Promise<void>;
}) {
  const [signals, setSignals] = useState<api.RoleSignals | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.getRoleSignals(hiringGoalId).then((all) => live && setSignals(all[hiringGoalId] ?? null), () => undefined);
    return () => { live = false; };
  }, [hiringGoalId]);
  if (!signals?.health && !signals?.suggestion) return null;
  const { health, suggestion } = signals;
  const answer = async (accept: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await api.answerSuggestion(hiringGoalId, suggestion!.requirement_id, accept);
      setSignals((s) => s && { ...s, suggestion: null });
      if (accept) await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {health && (
        <div role="status" style={{ ...box, borderColor: "var(--color-warning-border)", background: "var(--color-warning-subtle)" }}>
          <span>{health.text}</span>
          {health.action && (
            <button type="button" className="hw-btn-secondary" onClick={health.action === "share" ? onShare : onEditCriteria}>
              {health.action === "share" ? "Share the job" : "Review the requirements"}
            </button>
          )}
        </div>
      )}
      {suggestion && (
        <div role="group" aria-label={`Suggestion about ${suggestion.requirement}`} style={box}>
          <span title={suggestion.people.join(", ")}>{suggestion.text}</span>
          <span style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <button type="button" className="hw-btn-secondary" disabled={busy} onClick={() => void answer(true)}>Make it a nice-to-have</button>
            <button type="button" className="hw-btn-secondary" disabled={busy} onClick={() => void answer(false)}>Keep it a must-have</button>
          </span>
          {error && <span role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{error}</span>}
        </div>
      )}
    </>
  );
}
