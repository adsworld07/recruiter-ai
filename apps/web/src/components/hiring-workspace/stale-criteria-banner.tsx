"use client";

/**
 * G-28: some candidates were assessed against earlier criteria. Re-evaluation
 * runs only when the recruiter asks (it uses model calls), never automatically.
 */

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";

const CHECK_MS = 5000;
/** A read takes under a minute; past this, stop asking and leave the line as it is. */
const MAX_CHECKS = 120;
const people = (n: number) => `${n} ${n === 1 ? "candidate" : "candidates"}`;

export function StaleCriteriaBanner({
  hiringGoalId,
  onStarted,
}: {
  hiringGoalId: string;
  onStarted?: () => void;
}) {
  const [count, setCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  // Being read now: not offered again. Holds how many could not be.
  const [skippedNow, setSkippedNow] = useState<number | null>(null);
  const started = skippedNow !== null;

  const load = useCallback(async () => {
    try {
      setCount((await api.getReEvaluationSummary(hiringGoalId)).stale_count);
    } catch {
      setCount(0);
    }
  }, [hiringGoalId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (skippedNow === null) return;
    let checks = 0;
    const timer = setInterval(async () => {
      checks += 1;
      if (checks >= MAX_CHECKS) clearInterval(timer);
      let left: number;
      try {
        left = (await api.getReEvaluationSummary(hiringGoalId)).stale_count;
      } catch {
        return;
      }
      if (left > skippedNow) return;
      clearInterval(timer);
      setCount(left);
      setMessage(left ? `I've read the others again. ${people(left)} ${left === 1 ? "wasn't" : "weren't"}: already being read, or no readable resume.` : null);
    }, CHECK_MS);
    return () => clearInterval(timer);
  }, [skippedNow, hiringGoalId]);

  if (count === 0 && !message) return null;

  const start = async () => {
    setBusy(true);
    try {
      const result = await api.startReEvaluation(hiringGoalId);
      const skipped = result.skipped.length;
      setMessage(
        `Reading ${people(result.queued)} again against what you look for now.` +
          (skipped ? ` ${skipped} skipped: already being read, or no readable resume.` : ""),
      );
      setSkippedNow(skipped);
      onStarted?.();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Couldn't start. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div role="status" className="stale-criteria-banner">
      <span>
        {message ?? (
          <>
            <strong>{people(count)} {count === 1 ? "was" : "were"} read against an earlier version</strong> of what you
            look for. Their read may be out of date.
          </>
        )}
      </span>
      {count > 0 && !started && (
        <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={start}>
          {busy ? "Starting…" : `Read ${count} again`}
        </button>
      )}
    </div>
  );
}
