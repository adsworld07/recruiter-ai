"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import * as api from "@/lib/api";
import { toCanonical, CanonicalCandidate } from "@/lib/canonical-state";

export interface UseCandidateStatusPollingOptions {
  goalId: string | null | undefined;
  candidates: CanonicalCandidate[];
  onUpdateCandidates: (updatedCandidates: CanonicalCandidate[]) => void;
  initialIntervalMs?: number;
  backoffIntervalsMs?: number[];
  maxIntervalMs?: number;
  enabled?: boolean;
  onPollSuccess?: (updated: CanonicalCandidate[]) => void;
  onPollError?: (error: any) => void;
}

export interface UseCandidateStatusPollingReturn {
  isPolling: boolean;
  isPaused: boolean;
  currentIntervalMs: number;
  nonterminalCount: number;
  refresh: () => Promise<void>;
}

/**
 * Identifies if a candidate is actively in a nonterminal processing state.
 * Terminal states: "completed", "failed", "cancelled".
 * Failed candidates remain terminal with respect to automatic polling
 * until a recruiter explicitly clicks "Retry Processing".
 */
export function isCandidateActiveProcessing(c: CanonicalCandidate): boolean {
  if (c.processingStatus === "failed" || c.processingStatus === "cancelled") {
    return false;
  }
  if (
    c.processingStatus === "queued" ||
    c.processingStatus === "running" ||
    c.processingStatus === "retry_wait" ||
    c.processingStatus === "waiting"
  ) {
    return true;
  }
  if (c.judgment === "Processing") {
    return true;
  }
  const stage = (c.stage || "").toLowerCase();
  if (
    [
      "applied",
      "received",
      "parsing",
      "parsed",
      "understanding",
      "understood",
      "verifying",
      "verified",
      "evaluating_response",
    ].includes(stage)
  ) {
    return true;
  }
  return false;
}

/**
 * Checks whether the candidates list contains any candidates needing active status polling.
 */
export function hasNonterminalCandidates(candidates: CanonicalCandidate[]): boolean {
  return candidates.some(isCandidateActiveProcessing);
}

/**
 * Determines whether two criteria lists have identical assessment content.
 */
function areCriteriaEqual(
  a?: api.CriterionAssessmentOut[],
  b?: api.CriterionAssessmentOut[]
): boolean {
  if (!a && !b) return true;
  if (!a || !b) return false;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (
      a[i].characteristic_id !== b[i].characteristic_id ||
      a[i].assessment !== b[i].assessment ||
      a[i].name !== b[i].name ||
      a[i].is_core !== b[i].is_core
    ) {
      return false;
    }
  }
  return true;
}

/**
 * Intelligently merges fresh API responses into current state.
 * - Preserves existing candidate object references if no meaningful fields changed,
 *   preventing unnecessary React re-renders, selection loss, and table flicker.
 * - Appends or updates newly imported candidates seamlessly.
 * - If no records changed, returns the exact current array reference.
 */
export function mergeCandidateLists(
  current: CanonicalCandidate[],
  fresh: CanonicalCandidate[]
): { updated: CanonicalCandidate[]; hasChanges: boolean } {
  if (current.length === 0) {
    return { updated: fresh, hasChanges: fresh.length > 0 };
  }

  const currentMap = new Map<string, CanonicalCandidate>();
  for (const c of current) {
    currentMap.set(c.id, c);
  }

  let hasChanges = false;
  const merged: CanonicalCandidate[] = [];

  for (const f of fresh) {
    const existing = currentMap.get(f.id);
    if (!existing) {
      // Newly imported candidate
      merged.push(f);
      hasChanges = true;
    } else {
      const changed =
        existing.processingStatus !== f.processingStatus ||
        existing.processingError !== f.processingError ||
        existing.stage !== f.stage ||
        existing.stageLabel !== f.stageLabel ||
        existing.judgment !== f.judgment ||
        existing.lane !== f.lane ||
        existing.shortlistingStatus !== f.shortlistingStatus ||
        existing.shortlistingLabel !== f.shortlistingLabel ||
        existing.needsAttention !== f.needsAttention ||
        existing.lastActivityText !== f.lastActivityText ||
        existing.nextStep?.phase !== f.nextStep?.phase ||
        existing.nextStep?.kind !== f.nextStep?.kind ||
        existing.decision?.at !== f.decision?.at ||
        existing.displayName !== f.displayName ||
        existing.displayFunction !== f.displayFunction ||
        existing.email !== f.email ||
        existing.sourcePlatform !== f.sourcePlatform ||
        existing.externalProfileUrl !== f.externalProfileUrl ||
        !areCriteriaEqual(existing.criteria, f.criteria);

      if (changed) {
        merged.push(f);
        hasChanges = true;
      } else {
        merged.push(existing);
      }
      currentMap.delete(f.id);
    }
  }

  if (currentMap.size > 0) {
    hasChanges = true;
  }

  return {
    updated: hasChanges ? merged : current,
    hasChanges,
  };
}

export function useCandidateStatusPolling({
  goalId,
  candidates,
  onUpdateCandidates,
  initialIntervalMs = 4000,
  backoffIntervalsMs = [4000, 8000, 12000],
  maxIntervalMs = 120000,
  enabled = true,
  onPollSuccess,
  onPollError,
}: UseCandidateStatusPollingOptions): UseCandidateStatusPollingReturn {
  const [isPolling, setIsPolling] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [currentIntervalMs, setCurrentIntervalMs] = useState(initialIntervalMs);

  // References to avoid stale closures in timeouts and event listeners
  const candidatesRef = useRef(candidates);
  candidatesRef.current = candidates;

  const onUpdateRef = useRef(onUpdateCandidates);
  onUpdateRef.current = onUpdateCandidates;

  const onSuccessRef = useRef(onPollSuccess);
  onSuccessRef.current = onPollSuccess;

  const onErrorRef = useRef(onPollError);
  onErrorRef.current = onPollError;

  const stepIndexRef = useRef(0);
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const isFetchingRef = useRef(false);
  const requestSeqRef = useRef(0);
  const abortControllerRef = useRef<AbortController | null>(null);

  const nonterminalCount = candidates.filter(isCandidateActiveProcessing).length;
  const shouldPoll = Boolean(enabled && goalId && nonterminalCount > 0);

  const getIntervalForStep = useCallback(
    (step: number): number => {
      if (step < backoffIntervalsMs.length) {
        return backoffIntervalsMs[step];
      }
      const last = backoffIntervalsMs[backoffIntervalsMs.length - 1];
      const extraSteps = step - backoffIntervalsMs.length + 1;
      return Math.min(maxIntervalMs, last + extraSteps * 8000);
    },
    [backoffIntervalsMs, maxIntervalMs]
  );

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const performFetch = useCallback(
    async (isManual = false) => {
      if (!goalId || isFetchingRef.current) return;
      if (!isManual && typeof document !== "undefined" && document.visibilityState === "hidden") {
        return;
      }

      isFetchingRef.current = true;
      const seq = ++requestSeqRef.current;

      // Abort prior in-flight request if any
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        const rawApps = await api.listApplications(
          goalId,
          undefined,
          { signal: controller.signal }
        );

        if (seq !== requestSeqRef.current) {
          return;
        }

        const freshCandidates = rawApps.map(toCanonical);
        const { updated, hasChanges } = mergeCandidateLists(
          candidatesRef.current,
          freshCandidates
        );

        if (hasChanges) {
          onUpdateRef.current(updated);
          // Progress detected: reset backoff to start interval
          stepIndexRef.current = 0;
          setCurrentIntervalMs(initialIntervalMs);
        } else {
          // No changes: progress to next backoff step
          const nextStep = stepIndexRef.current + 1;
          stepIndexRef.current = nextStep;
          setCurrentIntervalMs(getIntervalForStep(nextStep));
        }

        onSuccessRef.current?.(updated);
      } catch (err: any) {
        if (err?.name === "AbortError") {
          return;
        }
        // Transient error: back off safely without aggressive request loop
        const nextStep = stepIndexRef.current + 1;
        stepIndexRef.current = nextStep;
        setCurrentIntervalMs(getIntervalForStep(nextStep));
        onErrorRef.current?.(err);
      } finally {
        isFetchingRef.current = false;
      }
    },
    [goalId, initialIntervalMs, getIntervalForStep]
  );

  // Manual refresh trigger
  const refresh = useCallback(async () => {
    stepIndexRef.current = 0;
    setCurrentIntervalMs(initialIntervalMs);
    await performFetch(true);
  }, [initialIntervalMs, performFetch]);

  // Main polling scheduler effect
  useEffect(() => {
    if (!shouldPoll) {
      clearTimer();
      setIsPolling(false);
      stepIndexRef.current = 0;
      setCurrentIntervalMs(initialIntervalMs);
      return;
    }

    setIsPolling(true);

    const scheduleNext = () => {
      clearTimer();

      if (typeof document !== "undefined" && document.visibilityState === "hidden") {
        setIsPaused(true);
        return;
      }
      setIsPaused(false);

      const delay = getIntervalForStep(stepIndexRef.current);
      timerRef.current = setTimeout(async () => {
        await performFetch();
        if (hasNonterminalCandidates(candidatesRef.current)) {
          scheduleNext();
        } else {
          setIsPolling(false);
          clearTimer();
        }
      }, delay);
    };

    scheduleNext();

    return () => {
      clearTimer();
    };
  }, [shouldPoll, getIntervalForStep, performFetch, clearTimer, initialIntervalMs]);

  // Visibility state listener (pauses in background tab, resumes on visible)
  useEffect(() => {
    if (typeof document === "undefined") return;

    const handleVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        clearTimer();
        setIsPaused(true);
      } else {
        setIsPaused(false);
        if (shouldPoll && !isFetchingRef.current) {
          // Immediately perform fetch and resume polling on tab return
          stepIndexRef.current = 0;
          setCurrentIntervalMs(initialIntervalMs);
          performFetch().then(() => {
            if (hasNonterminalCandidates(candidatesRef.current)) {
              clearTimer();
              const delay = getIntervalForStep(0);
              timerRef.current = setTimeout(async () => {
                await performFetch();
              }, delay);
            }
          });
        }
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [shouldPoll, initialIntervalMs, performFetch, clearTimer, getIntervalForStep]);

  // Component unmount cleanup
  useEffect(() => {
    return () => {
      clearTimer();
      abortControllerRef.current?.abort();
    };
  }, [clearTimer]);

  return {
    isPolling: isPolling && !isPaused,
    isPaused,
    currentIntervalMs,
    nonterminalCount,
    refresh,
  };
}
