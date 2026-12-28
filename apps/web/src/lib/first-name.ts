const INITIALS = /^(?:[a-z]\.?|(?:[a-z]\.)+[a-z]?)$/i;

/** What someone is called in a sentence. "S Balaji" keeps the whole name: "S" is
 * nobody's name, and which part is theirs isn't ours to guess (as the emails do). */
export function firstName(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/);
  return INITIALS.test(parts[0]) ? parts.join(" ") : parts[0];
}
