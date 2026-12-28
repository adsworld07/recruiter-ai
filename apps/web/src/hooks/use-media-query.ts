"use client";

import { useSyncExternalStore } from "react";

/**
 * Whether a media query matches, kept current as the window changes.
 * False on the server and wherever matchMedia is missing, so the wide
 * layout is the one rendered first.
 */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = typeof window !== "undefined" ? window.matchMedia?.(query) : undefined;
      if (!mq) return () => {};
      mq.addEventListener?.("change", notify);
      return () => mq.removeEventListener?.("change", notify);
    },
    () => (typeof window !== "undefined" ? window.matchMedia?.(query)?.matches ?? false : false),
    () => false,
  );
}

/** A phone: the width at which the candidate list becomes cards. */
export const PHONE_QUERY = "(max-width: 640px)";
