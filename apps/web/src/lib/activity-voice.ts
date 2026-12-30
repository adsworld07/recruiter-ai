/**
 * Each Activity entry in the right voice (partner-ready brief, A1b), from who
 * did it and what was stored. The assistant's own entries speak in the first
 * person ("I drafted a screening question"); everyone else's keep their plain
 * title ("Shortlisted", "Message approved"). Stored titles are never changed:
 * the assistant's counts ("since you were last here") are keyed on them, so this is
 * display only, and older rows read the same as new ones.
 *
 * The descriptions under each title come from the API already in the first
 * person (`readable()` voices older rows the same way).
 */
import type { TimelineActor } from "@/lib/api";

/** The titles the assistant's own work is stored under, said by the assistant. */
const ASSISTANT_TITLES: Record<string, string> = {
  "candidate received": "I received their resume",
  "profile understood": "I read their background",
  "role fit assessed": "I read them against your requirements",
  "decision updated": "I updated my read",
  "investigation started": "I started screening",
  "screening session planned": "I planned a screening question",
  "screening question prepared": "I drafted a screening question",
  "waiting for recruiter approval": "I'm waiting for your approval",
  "evidence updated": "I read their answer",
  "screening complete": "I finished screening",
  "screening answer inconclusive": "A must-have is still open after their answer",
  "hidden text ignored": "I ignored hidden text in the resume",
  "resume couldn't be read": "I couldn't read the resume",
  "reading a self-reported profile": "I'm reading a self-reported profile",
  "feedback requested": "I asked for interview feedback",
  "feedback reminder": "I sent a feedback reminder",
  "rejection email prepared": "I drafted a rejection email",
  // G1: the assistant's read changed (or was checked) after an interview.
  "read again after the interview": "I read them again after the interview",
};

const key = (raw: string) => raw.replace(/_/g, " ").replace(/\s+/g, " ").trim().toLowerCase();

/** A stored title as plain sentence case ("Screening Question Approved" → "Screening question approved"). */
function sentenceCase(raw: string): string {
  // The one stored title that ends in a person's name.
  const replied = /^replied to (.+)$/i.exec(raw.trim());
  if (replied) return `Replied to ${replied[1]}`;
  const words = raw.replace(/_/g, " ").trim().split(/\s+/);
  return words
    .map((w, i) => (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1).toLowerCase() : w === "Assistant" ? w : /^[A-Z]{2,}$/.test(w) ? w : w.toLowerCase()))
    .join(" ");
}

/**
 * The title to show. An assistant title is voiced when the record says the assistant
 * wrote it, or when an older row has no actor but the title is one only the
 * Assistant ever writes.
 */
export function activityTitle(raw: string, actor: TimelineActor | null | undefined): string {
  const voiced = ASSISTANT_TITLES[key(raw)];
  if (voiced && (actor === "twin" || actor == null)) return voiced;
  return sentenceCase(raw);
}

/**
 * A description says what the title doesn't. One that repeats the title is
 * dropped; one that starts with it keeps only what it adds ("I started
 * screening to settle what the resume leaves unclear" under "I started
 * screening" reads "To settle what the resume leaves unclear.").
 */
export function activityWhy(title: string, why: string | null | undefined): string | null {
  if (!why) return null;
  const norm = (t: string) => t.toLowerCase().replace(/[.\s]+$/g, "").replace(/\s+/g, " ").trim();
  const t = norm(title), w = norm(why);
  if (w === t) return null;
  if (w.startsWith(t + " ")) {
    const rest = why.trim().slice(title.trim().length).trim();
    return rest.length > 3 ? rest.charAt(0).toUpperCase() + rest.slice(1) : null;
  }
  // The same opening four words: the same thing said twice ("I read them against your/the confirmed requirements").
  const head = (x: string) => x.split(" ").slice(0, 4).join(" ");
  if (t.split(" ").length >= 4 && head(w) === head(t)) return null;
  return why;
}
