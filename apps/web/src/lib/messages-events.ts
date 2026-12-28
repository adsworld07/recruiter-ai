/** Candidate emails were drafted, approved or cancelled somewhere on the page:
 * panels that list them reload instead of waiting for a page refresh. */
const EVENT = "recruiter-ai:messages-changed";

export function announceMessagesChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(EVENT));
}

export function onMessagesChanged(fn: () => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  window.addEventListener(EVENT, fn);
  return () => window.removeEventListener(EVENT, fn);
}

/** A decision or a note was recorded somewhere on the page (Ask your Twin):
 * lists and pages showing that person read themselves again. */
const PEOPLE_EVENT = "recruiter-ai:people-changed";

export function announcePeopleChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(PEOPLE_EVENT));
}

export function onPeopleChanged(fn: () => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  window.addEventListener(PEOPLE_EVENT, fn);
  return () => window.removeEventListener(PEOPLE_EVENT, fn);
}

/** A role went live or closed on this page: the sidebar's shortcuts read themselves again. */
const ROLES_EVENT = "recruiter-ai:roles-changed";

export function announceRolesChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(ROLES_EVENT));
}

export function onRolesChanged(fn: () => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  window.addEventListener(ROLES_EVENT, fn);
  return () => window.removeEventListener(ROLES_EVENT, fn);
}
