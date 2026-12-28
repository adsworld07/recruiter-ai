import { useEffect, useRef } from "react";

/** Coming back twice within this time asks once. */
const JUST_ASKED_MS = 5000;

/**
 * Candidates and clients act while the page sits open: a time picked, an answer sent.
 * Calls `look` when the recruiter comes back to the tab or the window and, with
 * `everyMs`, now and then while the page is in view.
 */
export function useLookAgain(look: () => void, everyMs?: number) {
  const latest = useRef(look);
  latest.current = look;
  useEffect(() => {
    let last = 0;
    const back = () => {
      if (document.visibilityState === "hidden" || Date.now() - last < JUST_ASKED_MS) return;
      last = Date.now();
      latest.current();
    };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("focus", back);
    const timer = everyMs ? window.setInterval(back, everyMs) : undefined;
    return () => {
      document.removeEventListener("visibilitychange", back);
      window.removeEventListener("focus", back);
      window.clearInterval(timer);
    };
  }, [everyMs]);
}
