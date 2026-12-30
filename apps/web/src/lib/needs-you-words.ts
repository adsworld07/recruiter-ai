import type { NextStep } from "@/lib/api";
import { firstName } from "@/lib/first-name";

/**
 * The ONE place where a person's next step is put into words (and the
 * assistant-voice brief of 2026-12-20). Home's "Needs you", the role page's "Needs
 * you" box, the assistant tab, the list's Next step column, the phone cards and the
 * candidate panel all read from here, so they cannot drift apart.
 *
 * Two parts: what the assistant already did (first person, led by the assistant glyph),
 * then the one thing left. Pure: the server's next step in, words out.
 *
 * It claims only what the record shows. `did` is null when the assistant did
 * nothing for this step (a client's question, a failed send, an interview to
 * cancel, a draft the recruiter may have written themselves): the line then
 * says only what is left. It never says the assistant found times, because nothing
 * here looks at anyone's calendar.
 */
export interface NeedsYouWords {
  /** First person: "I read their résumé. They meet every must-have." */
  did: string | null;
  /** What happens next, naming who it reaches where it reaches someone. Null when nothing is left to say. */
  next: string | null;
  /**
   * Set when `did` is someone else's doing (a client's yes, interviewers'
   * feedback): the line then has no Assistant glyph, because the glyph marks only
   * the assistant's own work.
   */
  by?: "others";
}

const first = (name: string) => firstName(name) || "them";

export function needsYouWords(step: Pick<NextStep, "kind" | "label">, person: { name: string; count: number }): NeedsYouWords {
  const many = person.count > 1;
  const them = many ? "them" : first(person.name);
  const their = "their";
  const resume = many ? "resumes" : "resume";
  const label = step.label;

  switch (step.kind) {
    case "decide": {
      // G1: a read made again after an interview names the interview too.
      const read = `${their} ${resume}${/after the interview|and the interview/i.test(label) ? " and the interview"
        : /their answer/i.test(label) ? ` and their ${many ? "answers" : "answer"}` : ""}`;
      if (/earlier list/i.test(label)) {
        return { did: `I read ${read} before you changed what you look for.`, next: "Read again on the role's page, or decide." };
      }
      if (/every must-have/i.test(label)) {
        return { did: `I read ${read}. ${many ? "They each meet" : "They meet"} every must-have.`, next: `Shortlist ${them}, or decide otherwise.` };
      }
      return { did: `I read ${read}. Something is still open.`, next: "This one is your call. You can also write to them." };
    }
    case "screening_approval":
      // Their process ended while the question waited: it must not be sent, only declined.
      if (/still waiting/i.test(label)) {
        return { did: `I drafted one screening question for ${them}.`, next: `They're no longer progressing, so decline it. Nothing was sent.` };
      }
      return { did: `I drafted one screening question for ${them}.`, next: `Approve it and I'll send it to ${them}.` };
    case "screening_inconclusive":
      return { did: `I read ${their} ${many ? "answers" : "answer"}. ${many ? "Some must-haves are" : "A must-have is"} still open.`, next: "Decide, or write to them yourself." };
    case "must_haves_open":
      return { did: `I read ${their} ${resume}. Some must-haves aren't shown yet.`, next: "Decide, or write to them yourself." };
    case "function_review":
    case "unknown_function":
      return { did: `I read ${their} ${resume}. ${many ? "Their backgrounds differ" : "Their background differs"} from the role, or is unclear.`, next: "Decide." };
    case "screening_unanswered":
      return { did: `I asked ${them} one screening question. No reply yet.`, next: "Decide without it, or wait." };
    case "possible_duplicate": {
      const kept = label.match(/^Probably (the same person as another entry here, who is .+?\.) (Check, .+)$/);
      if (kept && !many) return { did: `I noticed ${them} is probably ${kept[1]}`, next: kept[2] };
      return { did: `I noticed ${them} may be the same person as another candidate.`, next: "Check, then keep one." };
    }
    case "unreadable_resume":
    case "read_failed":
    case "processing_failed":
      // F2: a file the server refused to open comes with its reason. It may be
      // harmful, so the next step is another copy, never "open it".
      if (/^This file /.test(label)) {
        return { did: many ? "I couldn't open their resumes." : label, next: `They haven't been judged. Ask for ${many ? "other copies" : "another copy"}.` };
      }
      return { did: `I couldn't read ${their} ${resume}.`, next: "Open it and check the file." };
    case "message_draft":
      // A draft may be the recruiter's own (an interview invitation they wrote), so the assistant claims nothing.
      return { did: null, next: `${label} Review it; nothing reaches ${them} until you approve.` };
    case "schedule": {
      // The client's own words stay: "can we meet them next week?" is what to act on.
      const yes = label.match(/^(.+? said yes(?:\.|: “.*”)(?: .+ said yes(?:\.|: “.*”))*) No interview arranged yet\.$/);
      if (yes) return { did: yes[1], next: `Pick a time and I'll draft the invitation to ${them}.`, by: "others" };
      return { did: null, next: `Shortlisted. Pick a time and I'll draft the invitation to ${them}.` };
    }
    case "client_yes": {
      // They said yes with an interview already arranged: is it still needed?
      const yes = label.match(/^(.+? said yes(?:\.|: “.*”)(?: .+ said yes(?:\.|: “.*”))*) (.+)$/);
      const next = "Make the offer, or keep the interview.";
      return yes ? { did: yes[1], next: `${yes[2]} ${next}`, by: "others" } : { did: label, next, by: "others" };
    }
    case "decide_after_interviews":
      return { did: "Interview feedback is in.", next: "Make an offer, arrange another interview, or decide.", by: "others" };
    // Steps that are not the recruiter's, where the assistant is the one at work.
    case "reading":
      return { did: `I'm reading ${their} ${resume}.`, next: null };
    case "confirm_no":
      // D38: the assistant's "no" is "Not a match on the evidence"; the decision stays the recruiter's.
      return { did: `I read ${their} ${resume}. Not a match on the evidence.`, next: "The decision is yours." };
    case "feedback_late":
    case "feedback_ask":
    case "feedback_not_sent":
      return { did: null, next: label };
    default:
      return { did: null, next: label };
  }
}

/** The same words as one sentence, for a place that has room for only one line of text (a screen reader's label, a title). */
export function needsYouSentence(words: NeedsYouWords): string {
  return [words.did, words.next].filter(Boolean).join(" ");
}
