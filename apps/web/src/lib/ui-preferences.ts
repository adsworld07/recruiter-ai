"use client";

import { useEffect, useState } from "react";
import * as api from "./api";

type Viewing = Pick<api.UiPreferences, "candidate_display_mode" | "evidence_auto_expand">;
const DEFAULTS: Viewing = { candidate_display_mode: "comfortable", evidence_auto_expand: true };

let loaded: Promise<Viewing> | null = null;
/** Saved or signed in as someone else: ask again next time. */
export function forgetUiPreferences() { loaded = null; }

/** How this person likes their lists and evidence. The defaults until it loads, or if it can't. */
export function useUiPreferences(): Viewing {
  const [prefs, setPrefs] = useState(DEFAULTS);
  useEffect(() => {
    let live = true;
    loaded ??= Promise.resolve(api.getUiPreferences());
    loaded.then((p) => live && setPrefs(p ?? DEFAULTS)).catch(() => { loaded = null; });
    return () => { live = false; };
  }, []);
  return prefs;
}
