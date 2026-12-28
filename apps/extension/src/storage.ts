/**
 * Storage adapter for Recruiter AI Chrome Extension.
 *
 * Uses chrome.storage.local when available, falling back to an in-memory/localStorage
 * adapter for unit tests and local development.
 *
 * Enforces environment-aware API URL resolution and prevents untrusted overrides.
 */

import { getEnvironmentConfig, validateApiUrl } from "./config";
import type { AuthTokens } from "./types";

const KEY_TOKENS = "recruiter_ai_ext_tokens";
const KEY_BASE_URL = "recruiter_ai_ext_base_url";
const KEY_ACTIVE_GOAL = "recruiter_ai_ext_active_goal";
const KEY_ACTIVE_RUN = "recruiter_ai_ext_active_run";

const memoryStore: Record<string, string> = {};

function hasChromeStorage(): boolean {
  return typeof chrome !== "undefined" && !!chrome.storage?.local;
}

export async function getStoredTokens(): Promise<AuthTokens | null> {
  if (hasChromeStorage()) {
    const result = await chrome.storage.local.get(KEY_TOKENS);
    return (result[KEY_TOKENS] as AuthTokens) || null;
  }
  const raw = typeof localStorage !== "undefined" ? localStorage.getItem(KEY_TOKENS) : memoryStore[KEY_TOKENS];
  return raw ? JSON.parse(raw) : null;
}

export async function setStoredTokens(tokens: AuthTokens | null): Promise<void> {
  if (hasChromeStorage()) {
    if (tokens) {
      await chrome.storage.local.set({ [KEY_TOKENS]: tokens });
    } else {
      await chrome.storage.local.remove(KEY_TOKENS);
    }
    return;
  }
  if (tokens) {
    const val = JSON.stringify(tokens);
    if (typeof localStorage !== "undefined") localStorage.setItem(KEY_TOKENS, val);
    else memoryStore[KEY_TOKENS] = val;
  } else {
    if (typeof localStorage !== "undefined") localStorage.removeItem(KEY_TOKENS);
    else delete memoryStore[KEY_TOKENS];
  }
}

/**
 * Get the effective API base URL.
 * In staging/production, locked to the validated environment origin.
 * In local dev, falls back to stored custom URL if valid, otherwise config.apiUrl.
 */
export async function getStoredBaseUrl(): Promise<string> {
  const config = getEnvironmentConfig();

  // Staging and production builds lock to the build-configured origin
  if (config.isApiUrlLocked) {
    return config.apiUrl;
  }

  let raw: string | null = null;
  if (hasChromeStorage()) {
    const result = await chrome.storage.local.get(KEY_BASE_URL);
    raw = (result[KEY_BASE_URL] as string) || null;
  } else {
    raw = (typeof localStorage !== "undefined" ? localStorage.getItem(KEY_BASE_URL) : memoryStore[KEY_BASE_URL]) || null;
  }

  if (raw) {
    const check = validateApiUrl(raw, config.mode);
    if (check.valid && check.normalizedUrl) {
      return check.normalizedUrl;
    }
  }

  return config.apiUrl;
}

/**
 * Set the API base URL in storage.
 * Only permitted in local mode or when the URL is strictly validated for the mode.
 */
export async function setStoredBaseUrl(url: string): Promise<string> {
  const config = getEnvironmentConfig();

  if (config.isApiUrlLocked) {
    // In staging/production, keep the locked origin
    return config.apiUrl;
  }

  const check = validateApiUrl(url, config.mode);
  if (!check.valid || !check.normalizedUrl) {
    throw new Error(check.error || "Invalid API URL");
  }

  const clean = check.normalizedUrl;
  if (hasChromeStorage()) {
    await chrome.storage.local.set({ [KEY_BASE_URL]: clean });
  } else if (typeof localStorage !== "undefined") {
    localStorage.setItem(KEY_BASE_URL, clean);
  } else {
    memoryStore[KEY_BASE_URL] = clean;
  }

  return clean;
}

export async function getStoredActiveGoalId(): Promise<string | null> {
  if (hasChromeStorage()) {
    const result = await chrome.storage.local.get(KEY_ACTIVE_GOAL);
    return (result[KEY_ACTIVE_GOAL] as string) || null;
  }
  return (typeof localStorage !== "undefined" ? localStorage.getItem(KEY_ACTIVE_GOAL) : memoryStore[KEY_ACTIVE_GOAL]) || null;
}

export async function setStoredActiveGoalId(goalId: string | null): Promise<void> {
  if (hasChromeStorage()) {
    if (goalId) await chrome.storage.local.set({ [KEY_ACTIVE_GOAL]: goalId });
    else await chrome.storage.local.remove(KEY_ACTIVE_GOAL);
    return;
  }
  if (goalId) {
    if (typeof localStorage !== "undefined") localStorage.setItem(KEY_ACTIVE_GOAL, goalId);
    else memoryStore[KEY_ACTIVE_GOAL] = goalId;
  } else {
    if (typeof localStorage !== "undefined") localStorage.removeItem(KEY_ACTIVE_GOAL);
    else delete memoryStore[KEY_ACTIVE_GOAL];
  }
}

export async function getStoredActiveRunId(): Promise<string | null> {
  if (hasChromeStorage()) {
    const result = await chrome.storage.local.get(KEY_ACTIVE_RUN);
    return (result[KEY_ACTIVE_RUN] as string) || null;
  }
  return (typeof localStorage !== "undefined" ? localStorage.getItem(KEY_ACTIVE_RUN) : memoryStore[KEY_ACTIVE_RUN]) || null;
}

export async function setStoredActiveRunId(runId: string | null): Promise<void> {
  if (hasChromeStorage()) {
    if (runId) await chrome.storage.local.set({ [KEY_ACTIVE_RUN]: runId });
    else await chrome.storage.local.remove(KEY_ACTIVE_RUN);
    return;
  }
  if (runId) {
    if (typeof localStorage !== "undefined") localStorage.setItem(KEY_ACTIVE_RUN, runId);
    else memoryStore[KEY_ACTIVE_RUN] = runId;
  } else {
    if (typeof localStorage !== "undefined") localStorage.removeItem(KEY_ACTIVE_RUN);
    else delete memoryStore[KEY_ACTIVE_RUN];
  }
}

export async function clearAllStoredData(): Promise<void> {
  await setStoredTokens(null);
  await setStoredActiveGoalId(null);
  await setStoredActiveRunId(null);
}
