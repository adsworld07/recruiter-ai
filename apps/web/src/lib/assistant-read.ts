/**
 * The assistant's read on a candidate, said the way a colleague would say it: one
 * short paragraph built only from the per-requirement verdicts the record
 * already holds and the assistant's call. No score, no new judgment, no guessed
 * pronoun (the first name, or "they").
 */

import type { CandidateStory, Verdict } from "@/lib/api";
import { firstName } from "@/lib/first-name";

type Req = CandidateStory["requirements"][number];

const YOUR_CALL = "This one is your call.";

/** The assistant's call (canonical judgment) as the closing words. */
const CLOSE: Record<string, string> = {
  "Strongly Recommended": "Worth a shortlist.",
  "Needs Investigation": "Worth a closer look before you decide.",
  "Recruiter Review": YOUR_CALL,
  "Needs Review": YOUR_CALL,
  "Not a match": "Not a match for this role, though the decision is yours.",
  "Hold / Stalled": "Still open for now.",
};

const list = (names: string[]) =>
  names.length <= 1 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

const NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const countWord = (n: number) => NUMBER_WORDS[n] ?? String(n);

const nameOf = (name: string | null | undefined) => {
  if (/^Erased person$|\(name not read\)$/.test(name ?? "")) return null; // nobody's name
  const first = firstName(name);
  return first && first.toLowerCase() !== "candidate" && first.toLowerCase() !== "unnamed" ? first : null;
};

const named = (rs: Req[], v: Verdict[]) => rs.filter((r) => v.includes(r.verdict)).map((r) => r.name);

/** Nothing has been learned about them on any requirement, from any source. */
export const nothingKnown = (story: Pick<CandidateStory, "requirements"> | null) =>
  (story?.requirements ?? []).every((r) => r.verdict === "open" && !r.resume.length && !r.answers.length && !r.ratings.length && !r.said.length);

export function assistantReadParagraph(
  story: Pick<CandidateStory, "requirements" | "your_call_because"> | null,
  call: string | null | undefined,
  displayName: string | null | undefined,
): string | null {
  const musts = (story?.requirements ?? []).filter((r) => r.importance === "must_have");
  if (!musts.length) return null;
  const who = nameOf(displayName);
  const they = who ?? "They";
  const s = (one: string, many: string) => (who ? one : many); // "meets" / "meet"
  const shown = named(musts, ["shown"]);
  const part = named(musts, ["partly", "claimed"]);
  const against = named(musts, ["against"]);
  const mixed = named(musts, ["mixed"]);
  const open = named(musts, ["open"]);
  const total = musts.length;

  const out: string[] = [];
  if (shown.length === total) {
    out.push(total === 1 ? `${they} ${s("meets", "meet")} the must-have, ${shown[0]}.` : `${they} ${s("meets", "meet")} all ${total} must-haves.`);
  } else if (shown.length === 0) {
    out.push(`${they} ${s("doesn't", "don't")} show any of the ${total} must-haves yet.`);
  } else {
    out.push(`${they} ${s("shows", "show")} ${shown.length} of ${total} must-haves: ${list(shown)}.`);
  }
  if (part.length) out.push(`Only partly shown: ${list(part)}.`);
  if (against.length) out.push(`Not met: ${list(against)}.`);
  if (mixed.length) out.push(`The sources disagree on ${list(mixed)}.`);
  if (open.length && shown.length > 0) out.push(`Nothing yet on ${list(open)}.`);

  // A nice-to-have is a name the recruiter wrote ("Payments", "Kafka", "UPI or gateway work"), so it is
  // never used as a bare object ("Also shows Payments"): it is named as one of their nice-to-haves.
  const nice = named((story?.requirements ?? []).filter((r) => r.importance !== "must_have"), ["shown"]);
  if (nice.length) {
    const shownNice = nice.length > 2 ? `${nice.slice(0, 2).join(", ")} and ${nice.length - 2} more` : list(nice);
    out.push(`Also has ${countWord(nice.length)} of your nice-to-haves: ${shownNice}.`);
  }

  const close = call ? CLOSE[call] : undefined;
  const because = story?.your_call_because;
  if (because && close === YOUR_CALL) {
    // Meeting every must-have and still being "your call" reads as a contradiction unless the reason is said.
    const t = because.job_titles;
    const titles = t.length > 3 ? `${t.slice(0, 3).join(", ")} and ${t.length - 3} more` : list(t);
    const one = t.length === 1;
    const why = !t.length ? "I found no job title on the resume that shows this kind of work"
      : because.another_field ? `the job title${one ? "" : "s"} on the resume (${titles}) ${one ? "is" : "are"} for another kind of work`
      : `the job title${one ? "" : "s"} on the resume (${titles}) ${one ? "doesn't" : "don't"} show this kind of work`;
    out.push(`${shown.length === total ? "But " + why : why[0].toUpperCase() + why.slice(1)}, so this one is your call.`);
  } else if (call === "Strongly Recommended" && open.length) {
    // Only someone who met every must-have is recommended, so one still open was added since.
    out.push("You changed what you look for since I read this, so read it again before you decide.");
  } else if (close) out.push(close);
  return out.join(" ");
}

/** An Activity line that only repeats the assistant's read is said once, above. */
export function repeatsTheRead(why: string | null | undefined, read: string | null | undefined): boolean {
  const norm = (t: string) => t.replace(/\s+/g, " ").trim().toLowerCase();
  if (!why || !read) return false;
  const w = norm(why);
  return w.length >= 24 && norm(read).includes(w);
}
