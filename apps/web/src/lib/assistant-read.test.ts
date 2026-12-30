import { describe, expect, it } from "vitest";
import type { CandidateStory, Verdict } from "./api";
import { repeatsTheRead, assistantReadParagraph } from "./assistant-read";

const req = (name: string, verdict: Verdict, importance = "must_have"): CandidateStory["requirements"][number] => ({
  requirement_id: name, name, importance, state: null, verdict, resume: [], answers: [], ratings: [], said: [],
});
const story = (...requirements: CandidateStory["requirements"]) => ({ requirements });

describe("assistantReadParagraph", () => {
  it("says it as a colleague would, from the verdicts and the assistant's call", () => {
    const s = story(req("Python", "shown"), req("PostgreSQL", "shown"), req("Kubernetes", "shown"), req("5+ years backend", "shown"), req("Docker", "shown", "nice_to_have"));
    expect(assistantReadParagraph(s, "Strongly Recommended", "Arjun Mehta"))
      .toBe("Arjun meets all 4 must-haves. Also has one of your nice-to-haves: Docker. Worth a shortlist.");
  });

  it("names what is missing, partly shown or still open", () => {
    const s = story(req("Python", "shown"), req("Kubernetes", "partly"), req("Go", "against"), req("Payments", "open"));
    expect(assistantReadParagraph(s, "Needs Investigation", "Priya Rao"))
      .toBe("Priya shows 1 of 4 must-haves: Python. Only partly shown: Kubernetes. Not met: Go. Nothing yet on Payments. Worth a closer look before you decide.");
  });

  it("never guesses a pronoun: no name means 'they', with the verb agreeing", () => {
    const s = story(req("Python", "open"), req("Go", "open"));
    expect(assistantReadParagraph(s, "Not a match", "Candidate"))
      .toBe("They don't show any of the 2 must-haves yet. Not a match for this role, though the decision is yours.");
    expect(assistantReadParagraph(story(req("Python", "shown")), null, null)).toBe("They meet the must-have, Python.");
  });

  it("has nothing to say before there is anything read, and never a number out of 100", () => {
    expect(assistantReadParagraph(null, "Strongly Recommended", "Arjun")).toBeNull();
    expect(assistantReadParagraph(story(req("Docker", "shown", "nice_to_have")), null, "Arjun")).toBeNull();
    const many = story(...Array.from({ length: 6 }, (_, i) => req(`R${i}`, i % 2 ? "shown" : "against")));
    expect(assistantReadParagraph(many, "Needs Investigation", "Dev")).not.toMatch(/\d+\s*(%|\/\s*100)/);
  });
});

it("doesn't call someone worth a shortlist on a must-have added since they were read", () => {
  expect(assistantReadParagraph(story(req("Python", "shown"), req("Kafka", "open")), "Strongly Recommended", "Asha Rao"))
    .toBe("Asha shows 1 of 2 must-haves: Python. Nothing yet on Kafka. You changed what you look for since I read this, so read it again before you decide.");
});

describe("why it is the recruiter's call", () => {
  const all = [req("Python", "shown"), req("Go", "shown")];
  const because = (job_titles: string[], another_field = false) => ({ ...story(...all), your_call_because: { job_titles, another_field } });

  it("names the job titles that don't show this kind of work", () => {
    expect(assistantReadParagraph(because(["Office Coordinator", "Store Assistant"]), "Recruiter Review", "Ravi Testcase"))
      .toBe("Ravi meets all 2 must-haves. But the job titles on the resume (Office Coordinator and Store Assistant) don't show this kind of work, so this one is your call.");
  });
  it("says so when the jobs are in another field, or have no titles", () => {
    expect(assistantReadParagraph(because(["Product Manager"], true), "Recruiter Review", "Ravi"))
      .toContain("But the job title on the resume (Product Manager) is for another kind of work, so this one is your call.");
    expect(assistantReadParagraph(because([]), "Recruiter Review", "Ravi"))
      .toContain("But I found no job title on the resume that shows this kind of work, so this one is your call.");
  });
  it("keeps to three titles, and says nothing once the call is another one", () => {
    expect(assistantReadParagraph(because(["A", "B", "C", "D", "E"]), "Recruiter Review", "Ravi")).toContain("(A, B, C and 2 more)");
    expect(assistantReadParagraph(because(["A"]), "Strongly Recommended", "Ravi")).toBe("Ravi meets all 2 must-haves. Worth a shortlist.");
  });
});

describe("repeatsTheRead", () => {
  const read = "The candidate provides strong evidence for 5 requirements. Recommended for the shortlist. Shown in the resume: Python, PostgreSQL.";
  it("catches an Activity line that only repeats the read", () => {
    expect(repeatsTheRead("Recommended for the shortlist.  Shown in the resume: Python, PostgreSQL.", read)).toBe(true);
  });
  it("keeps anything that says something new, and short common phrases", () => {
    expect(repeatsTheRead("Resume received.", read)).toBe(false);
    expect(repeatsTheRead("The assistant reviewed the candidate's background.", read)).toBe(false);
    expect(repeatsTheRead("Recommended", read)).toBe(false);
    expect(repeatsTheRead("anything", null)).toBe(false);
  });

  it("names a shown nice-to-have as one, never as a bare skill", () => {
    const req = (name: string, importance: "must_have" | "preferred", verdict: "shown" | "open") =>
      ({ requirement_id: name, name, importance, state: null, verdict, resume: [], answers: [], ratings: [], said: [] });
    const story = (nice: string[]) => ({ requirements: [req("Go", "must_have", "shown"), ...nice.map((n) => req(n, "preferred", "shown"))] }) as never;
    expect(assistantReadParagraph(story(["Kafka", "AWS"]), null, "Priya Rao")).toBe("Priya meets the must-have, Go. Also has two of your nice-to-haves: Kafka and AWS.");
    expect(assistantReadParagraph(story(["Kafka", "AWS", "UPI", "Payments"]), null, "Priya Rao"))
      .toBe("Priya meets the must-have, Go. Also has four of your nice-to-haves: Kafka, AWS and 2 more.");
    expect(assistantReadParagraph(story(["Payments"]), null, "Priya Rao")).not.toMatch(/Also shows Payments/);
  });
});

it("D95: closes with Still open, never On hold, when the assistant can't settle it", () => {
  expect(assistantReadParagraph(story(req("Python", "open")), "Hold / Stalled", "Asha Rao")).toMatch(/Still open for now\.$/);
});
