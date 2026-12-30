import { describe, expect, it } from "vitest";
import { needsYouSentence, needsYouWords } from "./needs-you-words";

const one = { name: "Arjun Mehta", count: 1 };

describe("Needs you, in two parts: what the assistant did, then what is left", () => {
  it("someone who meets every must-have", () => {
    expect(needsYouWords({ kind: "decide", label: "Meets every must-have. Shortlist?" }, one)).toEqual({
      did: "I read their resume. They meet every must-have.",
      next: "Shortlist Arjun, or decide otherwise.",
    });
  });

  it("G1: a read made after the interview names the interview too", () => {
    expect(needsYouWords({ kind: "decide", label: "Meets every must-have, read again after the interview. Shortlist?" }, one)).toEqual({
      did: "I read their resume and the interview. They meet every must-have.",
      next: "Shortlist Arjun, or decide otherwise.",
    });
    expect(needsYouWords({ kind: "decide", label: "The resume and the interview leave something open. Your call." }, one).did).toBe(
      "I read their resume and the interview. Something is still open.");
  });

  it("a group says it once for all of them", () => {
    const w = needsYouWords({ kind: "decide", label: "Meets every must-have. Shortlist?" }, { name: "", count: 3 });
    expect(w.did).toBe("I read their resumes. They each meet every must-have.");
    expect(w.next).toBe("Shortlist them, or decide otherwise.");
  });

  it("a screening question names who it goes to, and that it waits for approval", () => {
    expect(needsYouWords({ kind: "screening_approval", label: "I drafted a screening question. It needs your approval." }, one)).toEqual({
      did: "I drafted one screening question for Arjun.",
      next: "Approve it and I'll send it to Arjun.",
    });
  });

  it("a client's yes: the client's words, then the one step, and no claim of free times", () => {
    const w = needsYouWords({ kind: "schedule", label: "Kavya said yes. No interview arranged yet." }, one);
    // The yes is the client's doing, not the assistant's: marked so it carries no Assistant glyph.
    expect(w).toEqual({ did: "Kavya said yes.", next: "Pick a time and I'll draft the invitation to Arjun.", by: "others" });
    expect(`${w.did} ${w.next}`).not.toMatch(/found|free time/i);
  });

  it("125: a client's yes with a note keeps the note: it may say when they want to meet", () => {
    const label = "Fiona Ashby said yes: “Top choice. Can we meet her next week?” No interview arranged yet.";
    expect(needsYouWords({ kind: "schedule", label }, one)).toEqual({
      did: "Fiona Ashby said yes: “Top choice. Can we meet her next week?”", next: "Pick a time and I'll draft the invitation to Arjun.", by: "others" });
    const two = "Fiona said yes: “Good.” Vivek said yes. No interview arranged yet.";
    expect(needsYouWords({ kind: "schedule", label: two }, one).did).toBe("Fiona said yes: “Good.” Vivek said yes.");
  });

  it("112 and 39: never asks for something the page can't do; writing to them is there", () => {
    expect(needsYouWords({ kind: "screening_inconclusive", label: "x" }, one).next).toBe("Decide, or write to them yourself.");
    expect(needsYouWords({ kind: "must_haves_open", label: "x" }, one).next).toBe("Decide, or write to them yourself.");
    expect(needsYouWords({ kind: "decide", label: "The resume leaves something open. Your call." }, one).next).toBe("This one is your call. You can also write to them.");
  });

  it("interview feedback is the interviewers' doing, so it is not drawn as the assistant's", () => {
    expect(needsYouWords({ kind: "decide_after_interviews", label: "" }, one).by).toBe("others");
    expect(needsYouWords({ kind: "decide", label: "Meets every must-have. Shortlist?" }, one).by).toBeUndefined();
  });

  it("claims nothing when the assistant did nothing for the step", () => {
    for (const kind of ["reviewer_question", "client_no", "message_failed", "cancel_interview", "offer_quiet", "feedback_late"]) {
      expect(needsYouWords({ kind, label: "Priya asked: “Notice period?”" }, one).did).toBeNull();
    }
    // A draft may be the recruiter's own: the assistant does not say it wrote it.
    const draft = needsYouWords({ kind: "message_draft", label: "The interview invitation is drafted but not sent." }, one);
    expect(draft.did).toBeNull();
    expect(draft.next).toBe("The interview invitation is drafted but not sent. Review it; nothing reaches Arjun until you approve.");
  });

  it("an unknown step falls back to the server's own words", () => {
    expect(needsYouWords({ kind: "something_new", label: "Do the thing." }, one)).toEqual({ did: null, next: "Do the thing." });
  });

  it("while the assistant reads, it says so in the first person and asks nothing", () => {
    expect(needsYouWords({ kind: "reading", label: "I'm reading their resume." }, one)).toEqual({ did: "I'm reading their resume.", next: null });
  });

  it("the assistant's no is its view, in D38's words, and the decision stays the recruiter's", () => {
    const w = needsYouWords({ kind: "confirm_no", label: "I don't see a match on the evidence. The decision is yours." }, one);
    expect(w).toEqual({ did: "I read their resume. Not a match on the evidence.", next: "The decision is yours." });
    expect(needsYouSentence(w)).not.toMatch(/reject/i);
  });

  it("a question still waiting for someone no longer progressing is declined, never offered for sending", () => {
    const w = needsYouWords({ kind: "screening_approval", label: "A screening question is still waiting for approval." }, one);
    expect(w.did).toBe("I drafted one screening question for Arjun.");
    expect(w.next).toBe("They're no longer progressing, so decline it. Nothing was sent.");
    expect(w.next).not.toMatch(/send it/i);
  });

  it("F2: a file I refused to open says why, and never tells the recruiter to open it themselves", () => {
    const why = "This file unpacks to something far larger than a resume, so I stopped opening it.";
    expect(needsYouWords({ kind: "unreadable_resume", label: why }, one)).toEqual({ did: why, next: "They haven't been judged. Ask for another copy." });
    expect(needsYouWords({ kind: "unreadable_resume", label: why }, { name: "", count: 2 })).toEqual({
      did: "I couldn't open their resumes.", next: "They haven't been judged. Ask for other copies." });
    // A scan is safe to open, and opening it is the right next step.
    expect(needsYouWords({ kind: "unreadable_resume", label: "Their resume couldn't be read." }, one)).toEqual({
      did: "I couldn't read their resume.", next: "Open it and check the file." });
  });

  it("never speaks of the assistant in the third person, for any step the server sends", () => {
    const kinds = ["decide", "screening_approval", "screening_inconclusive", "must_haves_open", "function_review", "unknown_function",
      "screening_unanswered", "possible_duplicate", "unreadable_resume", "read_failed", "processing_failed", "message_draft", "schedule",
      "decide_after_interviews", "reading", "confirm_no", "feedback_late", "client_no", "reviewer_question"];
    for (const kind of kinds) {
      const said = needsYouSentence(needsYouWords({ kind, label: "Meets every must-have. Shortlist?" }, one));
      expect(said, kind).not.toMatch(/\bthe Assistant\b|\byour Assistant\b/i);
    }
  });

  it("joins the two parts for a one-line place, without an empty part", () => {
    expect(needsYouSentence({ did: "I read their resume.", next: "Decide." })).toBe("I read their resume. Decide.");
    expect(needsYouSentence({ did: null, next: "Reply." })).toBe("Reply.");
    expect(needsYouSentence({ did: "I'm reading their resume.", next: null })).toBe("I'm reading their resume.");
  });
});

it("says when their answer is part of the read (finding 49)", () => {
  const one = { name: "Priyanka Das", count: 1 };
  expect(needsYouWords({ kind: "decide", label: "Meets every must-have, with their answer to my question. Shortlist?" }, one).did)
    .toBe("I read their resume and their answer. They meet every must-have.");
  expect(needsYouWords({ kind: "decide", label: "The resume and their answer leave something open. Your call." }, one).did)
    .toBe("I read their resume and their answer. Something is still open.");
});

test("an answer that settled what was asked is not blamed for a must-have nobody asked about", () => {
  expect(needsYouWords({ kind: "screening_inconclusive", label: "" }, { name: "Asha Rao", count: 1 }))
    .toEqual({ did: "I read their answer. A must-have is still open.", next: "Decide, or write to them yourself." });
});

test("someone read before the list changed is never said to meet it", () => {
  const step = { kind: "decide", label: "Met every must-have on your earlier list. Read them again, or decide." };
  expect(needsYouWords(step, { name: "Asha Rao", count: 1 }))
    .toEqual({ did: "I read their resume before you changed what you look for.", next: "Read again on the role's page, or decide." });
  expect(needsYouWords(step, { name: "x", count: 3 }))
    .toEqual({ did: "I read their resumes before you changed what you look for.", next: "Read again on the role's page, or decide." });
});

it("a second entry says where the other one stands (recruiter run, finding 199)", () => {
  const label = "Probably the same person as another entry here, who is shortlisted. Check, then close this one.";
  expect(needsYouWords({ kind: "possible_duplicate", label }, { name: "Asha Rao", count: 1 })).toEqual({
    did: "I noticed Asha is probably the same person as another entry here, who is shortlisted.", next: "Check, then close this one.",
  });
});

it("keeps the client's yes apart from the booked interview (finding 253)", () => {
  expect(needsYouWords({ kind: "client_yes", label: "Anita said yes: “Please make the offer at 20.” First interview with Rohan: Mon 28 Dec, 13:00." }, { name: "Kavya Raman", count: 1 }))
    .toEqual({ did: "Anita said yes: “Please make the offer at 20.”", next: "First interview with Rohan: Mon 28 Dec, 13:00. Make the offer, or keep the interview.", by: "others" });
});
