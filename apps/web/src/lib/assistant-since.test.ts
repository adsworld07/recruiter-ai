import { beforeEach, describe, expect, it } from "vitest";
import { _resetLastVisits, SINCE_SHOWN, sinceItems, takeLastVisit, assistantSinceSentence } from "./assistant-since";

const zero = { read: 0, questions: 0, answers: 0, feedback: 0, rejection_drafts: 0 };

describe("assistantSinceSentence", () => {
  it("says nothing when nothing happened", () => {
    expect(assistantSinceSentence({ counts: zero, clamped: false, total: 0 })).toBeNull();
  });

  it("says each count, singular and plural, with approval named on drafts", () => {
    expect(assistantSinceSentence({ counts: { ...zero, read: 1 }, clamped: false, total: 1 }))
      .toBe("Since your last visit, the assistant read 1 resume.");
    expect(assistantSinceSentence({ counts: { read: 12, questions: 2, answers: 1, feedback: 0, rejection_drafts: 3 }, clamped: false, total: 18 }))
      .toBe("Since your last visit, the assistant read 12 resumes, drafted 2 screening questions for your approval, read 1 candidate's answers and prepared 3 rejection emails for your approval.");
  });

  it("an old visit says which period it counts", () => {
    expect(assistantSinceSentence({ counts: { ...zero, feedback: 2 }, clamped: true, total: 2 }))
      .toBe("In the last 90 days, the assistant asked for interview feedback on 2 candidates.");
  });
});

describe("takeLastVisit", () => {
  beforeEach(() => { window.localStorage.clear(); _resetLastVisits(); });

  it("is nothing on a first visit, then the previous visit", () => {
    const first = new Date("2026-12-17T09:00:00Z");
    expect(takeLastVisit("u1", "home", first)).toBeNull();
    _resetLastVisits(); // a new page load
    expect(takeLastVisit("u1", "home", new Date("2026-12-18T09:00:00Z"))).toBe(first.toISOString());
  });

  it("answers the same way for the whole page load, so a re-render cannot read its own visit", () => {
    takeLastVisit("u1", "home", new Date("2026-12-17T09:00:00Z"));
    _resetLastVisits();
    const now = new Date("2026-12-18T09:00:00Z");
    expect(takeLastVisit("u1", "home", now)).toBe("2026-12-17T09:00:00.000Z");
    expect(takeLastVisit("u1", "home", now)).toBe("2026-12-17T09:00:00.000Z");
  });

  it("keeps each person and each place apart, and ignores a nonsense or future value", () => {
    takeLastVisit("u1", "home", new Date("2026-12-17T09:00:00Z"));
    _resetLastVisits();
    expect(takeLastVisit("u2", "home")).toBeNull();
    expect(takeLastVisit("u1", "role.abc")).toBeNull();
    window.localStorage.setItem("recruiter-ai.lastVisit.u3.home", "not a date");
    expect(takeLastVisit("u3", "home")).toBeNull();
    window.localStorage.setItem("recruiter-ai.lastVisit.u4.home", "2999-01-01T00:00:00Z");
    expect(takeLastVisit("u4", "home")).toBeNull();
  });
});

describe("sinceItems: the 'Since you were last here' card", () => {
  const zero = { read: 0, questions: 0, answers: 0, feedback: 0, rejection_drafts: 0, meets_all: 0, client_replies: 0 };

  it("resumes read, and how many of them meet every must-have", () => {
    expect(sinceItems({ total: 6, counts: { ...zero, read: 6, meets_all: 2 } })).toEqual([
      { key: "read", count: 6, line: "resumes read. 2 meet every must-have." },
    ]);
    expect(sinceItems({ total: 1, counts: { ...zero, read: 1, meets_all: 1 } })[0].line).toBe("resume read. 1 meets every must-have.");
    expect(sinceItems({ total: 3, counts: { ...zero, read: 3 } })[0].line).toBe("resumes read.");
  });

  it("a client's reply, in their words", () => {
    const items = sinceItems({
      total: 1, counts: { ...zero, client_replies: 1 },
      client_replies: [{ verdict: "yes", application_id: "a", reviewer: "Kavya Rao", candidate_name: "Arjun Mehta" }],
    });
    expect(items).toEqual([{ key: "client_replies", count: 1, line: "client reply: Kavya said yes to Arjun." }]);
  });

  it("someone who can't make the times, or who chose one, is news", () => {
    const one = (answer: "chose_time" | "other_times", n = 1) => sinceItems({
      total: n, counts: { ...zero, interview_replies: n },
      interview_replies: [{ answer, application_id: "a", candidate_name: "Priya Nair" }],
    });
    expect(one("other_times")).toEqual([{ key: "interview_replies", count: 1, line: "interview reply: Priya needs other times." }]);
    expect(one("chose_time", 2)[0].line).toBe("interview replies: newest, Priya chose a time.");
  });

  it("an interviewer's feedback is news", () => {
    const with_ = (n: number) => sinceItems({
      total: n, counts: { ...zero, interviewer_feedback: n },
      interviewer_feedback: [{ interviewer: "Dev Malhotra", application_id: "a", candidate_name: "K. Sandhya Pai" }],
    });
    expect(with_(1)).toEqual([{ key: "interviewer_feedback", count: 1, line: "interviewer's feedback: Dev on K. Sandhya Pai." }]);
    expect(with_(2)[0].line).toBe("interviewers' feedback: newest, Dev on K. Sandhya Pai.");
  });

  it("only kinds that happened, in a fixed order; the card shows the first three", () => {
    const items = sinceItems({ total: 9, counts: { ...zero, read: 4, questions: 2, answers: 1, feedback: 1, rejection_drafts: 1 } });
    expect(items.map((i) => i.key)).toEqual(["read", "questions", "rejection_drafts", "answers", "feedback"]);
    expect(SINCE_SHOWN).toBe(3);
  });

  it("nothing happened: nothing to list", () => {
    expect(sinceItems({ total: 0, counts: zero })).toEqual([]);
  });
});
