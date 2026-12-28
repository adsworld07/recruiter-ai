import { useEffect, useState } from "react";

/** True once `active` has stayed true for `ms`: time to say the wait is longer than usual. */
export function useTakingLong(active: boolean, ms = 12000): boolean {
  const [long, setLong] = useState(false);
  useEffect(() => {
    setLong(false);
    if (!active) return;
    const t = setTimeout(() => setLong(true), ms);
    return () => clearTimeout(t);
  }, [active, ms]);
  return long;
}

export const TAKING_LONG =
  "This is taking longer than usual. The AI service may be busy; I'm still working on it, and what you typed is kept.";
