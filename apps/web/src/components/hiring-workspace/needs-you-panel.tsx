"use client";

/**
 * "Needs you" for one role: everyone whose next step is the recruiter's, in the
 * same words and the same number as Home and the rest of this page (B-01).
 */

import { useEffect, useMemo, useState } from "react";
import * as api from "@/lib/api";
import type { CanonicalCandidate } from "@/lib/canonical-state";
import { byArrival, compareKeys, instant, strengthKey } from "@/lib/candidate-order";
import { StepWords, candidateWords } from "@/components/step-words";

const LIMIT = 3;

/**
 * The order Home and the assistant use (next_step.in_turn, D42): a client's answer
 * first; people waiting for the same kind of step together, the longest wait
 * first; inside a group the list's own order (D52): strongest first, then whoever
 * was added first, then the id. So the box, the list and Home always agree, and
 * equal people never swap places.
 */
export function needsYou(candidates: CanonicalCandidate[]): CanonicalCandidate[] {
  const waiting = candidates.filter((c) => c.needsAttention);
  const since = (c: CanonicalCandidate) => instant(c.nextStep?.since ?? c.createdAt);
  const group = (c: CanonicalCandidate) => `${c.nextStep?.kind ?? ""}|${Boolean(c.nextStep?.client_replied)}`;
  const oldest = new Map<string, number>();
  for (const c of waiting) oldest.set(group(c), Math.min(oldest.get(group(c)) ?? Infinity, since(c)));
  return [...waiting].sort((a, b) =>
    Number(Boolean(b.nextStep?.client_replied)) - Number(Boolean(a.nextStep?.client_replied))
    || oldest.get(group(a))! - oldest.get(group(b))!
    || group(a).localeCompare(group(b))
    || compareKeys(strengthKey(a), strengthKey(b))
    || byArrival(a, b));
}

export function NeedsYouPanel({
  hiringGoalId, candidates, onOpen, onChanged,
}: {
  hiringGoalId: string;
  candidates: CanonicalCandidate[];
  onOpen: (applicationId: string) => void;
  onChanged: () => void | Promise<void>;
}) {
  const people = useMemo(() => needsYou(candidates), [candidates]);
  const [items, setItems] = useState<api.AttentionOut[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  // Only to know which of these the recruiter may settle without opening them.
  const key = people.map((p) => `${p.id}:${p.nextStep?.kind}`).join(",");
  useEffect(() => {
    if (!key) return;
    let live = true;
    api.listAttention(hiringGoalId).then((found) => live && setItems(found)).catch(() => live && setItems([]));
    return () => { live = false; };
  }, [hiringGoalId, key]);

  if (people.length === 0) return null;

  const resolve = async (id: string) => {
    setBusy(id);
    setError(null);
    try {
      await api.resolveAttention(id, "Reviewed by recruiter");
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That wasn't saved. Try again.");
    } finally {
      setBusy(null);
    }
  };

  // A client's answer is never behind "Show all".
  const first = Math.max(LIMIT, people.filter((p) => p.nextStep?.client_replied).length);
  const shown = expanded ? people : people.slice(0, first);

  return (
    <section aria-labelledby="needs-you-panel-title" className="hw-needs">
      <div className="hw-needs-head">
        <h2 id="needs-you-panel-title" className="hw-needs-title">
          Needs you <span className="hw-needs-count">{people.length === 1 ? "1 person" : `${people.length} people`}</span>
        </h2>
      </div>
      {error && <div role="alert" style={{ color: "var(--danger)", fontSize: "13px" }}>{error}</div>}
      <ul className="hw-needs-list">
        {shown.map((c) => {
          const item = items.find((i) => i.application_id === c.id && i.resolvable_here && i.kind === c.nextStep?.kind);
          const action = c.nextStep?.action ?? "Open";
          return (
            <li key={c.id} data-testid="needs-you-item" className="hw-needs-item">
              <span className="hw-needs-text">
                <strong>{c.displayName}</strong>
                {/* What the assistant already did, then the one thing left: the same words as Home. */}
                <span><StepWords words={candidateWords(c)} stacked /></span>
              </span>
              <span className="hw-needs-actions">
                {item && (
                  <button type="button" className="hw-needs-quiet" disabled={busy === item.id} onClick={() => resolve(item.id)}>
                    Mark reviewed
                  </button>
                )}
                <button type="button" onClick={() => onOpen(c.id)} className="hw-btn-secondary needs-you-open" aria-label={`${action}: ${c.displayName}`}>
                  {action}
                </button>
              </span>
            </li>
          );
        })}
      </ul>
      {people.length > first && (
        <button type="button" className="hw-needs-more" onClick={() => setExpanded((v) => !v)} aria-expanded={expanded}>
          {expanded ? "Show fewer" : `Show all ${people.length}`}
        </button>
      )}
    </section>
  );
}
