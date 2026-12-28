"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { readingNow } from "@/lib/home-tasks";

/**
 * How many résumés the Twin is reading right now: applications whose newest
 * reading job is queued, running or waiting to retry (`roles[].reading` on
 * GET /v1/next-steps), the same source as Home's "Now:" line (D48). Scoped to
 * one role when given. Asked again every 15 s while above zero, and once more
 * whenever `nudge` changes (e.g. after an upload), so the working line (D59)
 * appears with real work and stops when it ends.
 */
export function useReadingNow(hiringGoalId?: string, nudge: unknown = 0, pollMs = 15_000): number {
  const [reading, setReading] = useState(0);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    api.getNextSteps(hiringGoalId).then((s) => live && setReading(readingNow(s)), () => undefined);
    return () => { live = false; };
  }, [hiringGoalId, nudge, tick]);
  useEffect(() => {
    if (reading <= 0) return;
    const t = window.setTimeout(() => setTick((n) => n + 1), pollMs);
    return () => window.clearTimeout(t);
  }, [reading, tick, pollMs]);
  return reading;
}
