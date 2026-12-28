/**
 * What a recruiter reads when a request fails for a reason that is not about
 * their work: the network dropped, the session ended, or the server broke.
 * Never a status code, an exception name or "Failed to fetch".
 */

export const OFFLINE_MESSAGE =
  "Recruiter AI can't be reached. Check your connection and try again; nothing you entered has been lost.";

export const SESSION_ENDED_MESSAGE =
  "You've been signed out. Sign in again to carry on; this page stays as it is.";

export const SERVER_MESSAGE =
  "Something went wrong on our side. Your work is still here; try again in a moment.";

export const SESSION_ENDED_EVENT = "recruiter-ai:session-ended";

/** Paths whose 401 is an answer about credentials, not an ended session. */
const AUTH_PATH = /^\/v1\/(auth|public|s|i|r|f|invitations|jobs)\b/;

export function isSessionEnd(path: string, status: number): boolean {
  return status === 401 && !AUTH_PATH.test(path);
}

export function announceSessionEnded(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(SESSION_ENDED_EVENT));
}

/** The message to show for a failed response: the server's own words when it
 * gave any, otherwise a plain sentence. `fallback` is the server text, if any. */
export function plainMessage(path: string, status: number, serverText?: string | null): string {
  if (isSessionEnd(path, status)) return SESSION_ENDED_MESSAGE;
  const text = (serverText || "").trim();
  const raw = !text || /^(request|upload) failed \(\d+\)$/i.test(text) || /^internal server error$/i.test(text) || /^an internal error occurred\.?$/i.test(text);
  if (raw) {
    if (status >= 500 || status === 0) return SERVER_MESSAGE;
    return "That didn't go through. Try again in a moment.";
  }
  return text;
}

/** A safe place to return to after signing in: a path on this site only. */
export function safeNext(next: string | null | undefined): string | null {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return null;
  if (/^\/(login|register|forgot-password|reset-password)\b/.test(next)) return null;
  return next;
}
