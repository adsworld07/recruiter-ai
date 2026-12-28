"use client";

/**
 * Changing what a live role looks for (B-03). Saving writes a new version:
 * decisions already made stay as they are, and the recruiter is then offered to
 * have people read again.
 */

import { useState } from "react";
import * as api from "@/lib/api";
import { Button } from "@/components/ui/button";

interface Row extends api.CriterionIn { key: string }

const IMPORTANCE: [string, string][] = [["must_have", "Must-have"], ["preferred", "Nice-to-have, matters more"], ["nice_to_have", "Nice-to-have"]];
let added = 0;

export function CriteriaEditor({ goal, onSaved, onCancel }: {
  goal: api.HiringGoalOut;
  onSaved: (goal: api.HiringGoalOut) => void;
  onCancel: () => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => goal.requirements.map((r) => ({
    key: r.stable_id, stable_id: r.stable_id, name: r.name, description: r.description, importance: r.importance,
  })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fairness, setFairness] = useState<string | null>(null);

  const change = (key: string, patch: Partial<Row>) => {
    setFairness(null);
    setRows((all) => all.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };
  // A row added and left blank was never a requirement: it holds nothing up and isn't saved.
  const blank = (r: Row) => !r.stable_id && !r.name.trim() && !r.description.trim();
  const kept = rows.filter((r) => !blank(r));
  const named = kept.every((r) => r.name.trim());
  const hasMustHave = kept.some((r) => r.importance === "must_have");

  const save = async (acknowledged: boolean) => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.editCriteria(
        goal.id, kept.map(({ stable_id, name, description, importance }) => ({ stable_id, name: name.trim(), description: description.trim(), importance })),
        acknowledged));
    } catch (err) {
      const message = err instanceof Error ? err.message : "Couldn't save. Try again.";
      if (err instanceof api.ApiError && err.code === api.FAIRNESS_REVIEW_REQUIRED) setFairness(message);
      else setError(message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      aria-label="Edit what to look for"
      className="hw-criteria-editor"
      onSubmit={(e) => {
        e.preventDefault();
        void save(false);
      }}
    >
      <p className="hw-criteria-note">
        Decisions you&apos;ve made don&apos;t change. After saving you can have people read again against the new list.
      </p>
      {rows.map((r, i) => (
        <div key={r.key} className="hw-criteria-row">
          <input
            className="form-control" aria-label={`Requirement ${i + 1}`} value={r.name} maxLength={200} required={!blank(r)}
            autoFocus={r.key.startsWith("new-")}
            placeholder="e.g. Has run Kafka in production" onChange={(e) => change(r.key, { name: e.target.value })}
          />
          <select
            className="form-control" aria-label={`Importance of ${r.name || `requirement ${i + 1}`}`} value={r.importance}
            onChange={(e) => change(r.key, { importance: e.target.value })}
          >
            {IMPORTANCE.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
          <button
            type="button" className="hw-btn-secondary" aria-label={`Remove ${r.name || `requirement ${i + 1}`}`}
            onClick={() => { setFairness(null); setRows((all) => all.filter((x) => x.key !== r.key)); }}
          >
            Remove
          </button>
          <textarea
            className="form-control" aria-label={`Details of ${r.name || `requirement ${i + 1}`}`} value={r.description} rows={2} maxLength={2000}
            placeholder="What would show this on a resume? (optional)" onChange={(e) => change(r.key, { description: e.target.value })}
          />
        </div>
      ))}
      <button
        type="button" className="hw-btn-secondary"
        onClick={() => setRows((all) => [...all, { key: `new-${(added += 1)}`, stable_id: null, name: "", description: "", importance: "must_have" }])}
      >
        Add a requirement
      </button>
      {!named && <p className="hw-criteria-note">Give every requirement a name, or remove it.</p>}
      {!hasMustHave && (
        <p className="hw-criteria-note">Keep at least one must-have. Without one I can&apos;t tell who meets the bar.</p>
      )}
      {fairness && (
        <div role="alert" className="hw-criteria-warning">
          <p>{fairness}</p>
          <Button type="button" variant="ghost" disabled={busy} onClick={() => void save(true)}>
            It&apos;s genuinely required. Save anyway
          </Button>
        </div>
      )}
      {error && <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{error}</p>}
      <div style={{ display: "flex", gap: "8px", marginTop: "12px" }}>
        <Button type="submit" disabled={busy || !named || !hasMustHave}>{busy ? "Saving…" : "Save"}</Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
