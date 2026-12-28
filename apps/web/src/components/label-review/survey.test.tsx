import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { beforeEach, describe, expect, test, vi } from "vitest";
import type { Survey, SurveyCandidate, SurveyItem } from "@/lib/label-review-api";

const calls = vi.hoisted(() => ({ get: vi.fn(), about: vi.fn(), answer: vi.fn(), verdict: vi.fn(), overall: vi.fn() }));
vi.mock("@/lib/label-review-api", () => ({ survey: calls }));

import { LabelReviewSurvey, currentItem } from "./survey";

const CLAUDE = { state: "supported", words: "Shown", evidence: ["Designed the PostgreSQL tables for the parcel tracker."] };

function item(key: string, kind: SurveyItem["kind"], extra: Partial<SurveyItem> = {}): SurveyItem {
  return {
    key, kind, name: kind === "function" ? "Job type: Software Engineering" : key === "postgresql" ? "PostgreSQL" : "Mentoring",
    description: `About ${key}.`, level: kind === "function" ? null : key === "postgresql" ? "must_have" : "preferred",
    answer: null, claude: null, verdict: null, ...extra,
  };
}

function person(id: string, extra: Partial<SurveyCandidate> = {}): SurveyCandidate {
  return {
    id,
    lines: [
      { n: 0, text: "Imran Bhat" }, { n: 1, text: "" }, { n: 2, text: "Experience" },
      { n: 3, text: "- Designed the PostgreSQL tables for the parcel tracker." },
      { n: 4, text: "- Helped two students with their projects." },
    ],
    items: [item("function", "function"), item("postgresql", "competency"), item("mentoring", "competency")],
    overall: null, complete: false, ...extra,
  };
}

function open(candidates: SurveyCandidate[], about_done = true): Survey {
  return { status: "open", role: { code: "BE", title: "Senior Backend Engineer" }, about_done, expires_at: "2027-01-05T00:00:00Z",
    candidates, progress: { done: candidates.filter((c) => c.complete).length, of: candidates.length } };
}

const five = () => ["BE-X001", "BE-X002", "BE-X003", "BE-X004", "BE-X005"].map((id) => person(id));
const fetchSpy = vi.fn();

beforeEach(() => {
  Object.values(calls).forEach((f) => f.mockReset());
  fetchSpy.mockReset();
  vi.stubGlobal("fetch", fetchSpy);
});

describe("about you", () => {
  test("is asked first, and Start waits for the consent line", async () => {
    calls.get.mockResolvedValue(open(five(), false));
    calls.about.mockResolvedValue({ about_done: true });
    render(<LabelReviewSurvey token="tok" />);
    const form = await screen.findByRole("form", { name: "About you" });
    fireEvent.change(within(form).getByLabelText("Your name"), { target: { value: "Sunita" } });
    fireEvent.change(within(form).getByLabelText("Your email"), { target: { value: "s@x.example" } });
    fireEvent.change(within(form).getByLabelText("Years in recruiting"), { target: { value: "9" } });
    fireEvent.click(within(form).getByLabelText("Software engineering"));
    const start = within(form).getByRole("button", { name: "Start" });
    expect(start).toBeDisabled();
    fireEvent.click(within(form).getByLabelText(/Your answers help Recruiter AI check its test data/));
    expect(start).toBeEnabled();
    fireEvent.click(start);
    await waitFor(() => expect(calls.about).toHaveBeenCalledWith("tok", { name: "Sunita", email: "s@x.example", years: 9, role_types: ["Software engineering"], consent: true }));
    expect(await screen.findByText("Is this person's background the right kind of job for this role?")).toBeInTheDocument();
    expect(screen.getByLabelText("Progress")).toHaveTextContent("1 of 5");
  });
});

describe("the blind lock", () => {
  test("Claude's draft is never shown before the recruiter's own answer is saved, and never fetched on its own", async () => {
    // Even if a draft arrived for an unanswered item, the survey would not show it.
    const leaky = person("BE-X001", { items: [item("function", "function", { answer: { choice: "match", words: "Same kind", evidence: [] } }),
      item("postgresql", "competency", { claude: CLAUDE }), item("mentoring", "competency")] });
    calls.get.mockResolvedValue(open([leaky, ...five().slice(1)]));
    calls.answer.mockResolvedValue(item("postgresql", "competency", { answer: { choice: "shown", words: "Shown", evidence: [CLAUDE.evidence[0]] }, claude: CLAUDE }));
    render(<LabelReviewSurvey token="tok" />);
    await screen.findByText("Does the resume show PostgreSQL?");
    expect(screen.queryByText(/Claude's draft/)).toBeNull();
    expect(screen.queryByText(/37 million row ledger table\.”/)).toBeNull();

    fireEvent.click(screen.getByLabelText("Shown"));
    const save = screen.getByRole("button", { name: "Save answer" });
    expect(save).toBeDisabled(); // evidence first
    expect(screen.getByText("Click at least one resume line your answer rests on.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Designed the PostgreSQL/ }));
    expect(save).toBeEnabled();
    expect(calls.answer).not.toHaveBeenCalled();
    expect(screen.queryByText(/Claude's draft said/)).toBeNull();
    fireEvent.click(save);
    await waitFor(() => expect(calls.answer).toHaveBeenCalledWith("tok", { candidate_id: "BE-X001", item: "postgresql", choice: "shown", lines: [3] }));
    const reveal = await screen.findByRole("region", { name: "Claude's draft" });
    expect(within(reveal).getByText(/It can't be changed now/)).toBeInTheDocument();
    expect(reveal).toHaveTextContent("Claude's draft said: Shown");
    expect(reveal).toHaveTextContent(CLAUDE.evidence[0]);
    expect(fetchSpy).not.toHaveBeenCalled(); // no request but the survey's own: never a separate draft fetch
  });

  test("the survey's source never asks for the draft by itself", () => {
    const src = readFileSync(path.resolve(__dirname, "survey.tsx"), "utf8") + readFileSync(path.resolve(__dirname, "../../lib/label-review-api.ts"), "utf8");
    expect(src).not.toMatch(/\/claude/);
  });

  test("Agree or Disagree, with a reason, then the next question", async () => {
    const answered = item("postgresql", "competency", { answer: { choice: "partly", words: "Partly shown", evidence: ["x"] }, claude: CLAUDE });
    const c = person("BE-X001", { items: [item("function", "function", { answer: { choice: "match", words: "Same kind", evidence: [] } }), answered, item("mentoring", "competency")] });
    calls.get.mockResolvedValue(open([c, ...five().slice(1)]));
    calls.verdict.mockResolvedValue({ ...answered, verdict: { verdict: "disagree", reason: "Only one migration." } });
    render(<LabelReviewSurvey token="tok" />);
    const reveal = await screen.findByRole("region", { name: "Claude's draft" });
    const next = within(reveal).getByRole("button", { name: "Next question" });
    expect(next).toBeDisabled();
    fireEvent.click(within(reveal).getByRole("button", { name: "Disagree" }));
    fireEvent.change(within(reveal).getByLabelText("Why (optional)"), { target: { value: "Only one migration." } });
    fireEvent.click(next);
    await waitFor(() => expect(calls.verdict).toHaveBeenCalledWith("tok", { candidate_id: "BE-X001", item: "postgresql", verdict: "disagree", reason: "Only one migration." }));
    expect(await screen.findByText("Does the resume show Mentoring?")).toBeInTheDocument();
    expect(screen.getByText(/You disagreed/)).toBeInTheDocument();
  });
});

describe("not shown", () => {
  test("splits into missing from a detailed history (cite a line) or too little to tell (no line)", async () => {
    const c = person("BE-X001", { items: [item("function", "function", { answer: { choice: "match", words: "Same kind", evidence: [] } }), item("postgresql", "competency"), item("mentoring", "competency")] });
    calls.get.mockResolvedValue(open([c, ...five().slice(1)]));
    calls.answer.mockResolvedValue(item("postgresql", "competency", { answer: { choice: "not_shown_unknown", words: "Not shown: too little to tell", evidence: [] }, claude: CLAUDE }));
    render(<LabelReviewSurvey token="tok" />);
    await screen.findByText("Does the resume show PostgreSQL?");
    fireEvent.click(screen.getByLabelText("Not shown"));
    const save = screen.getByRole("button", { name: "Save answer" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByLabelText("The history is detailed, and this is missing from it"));
    expect(save).toBeDisabled(); // absent rests on a line too
    fireEvent.click(screen.getByLabelText("There is too little here to tell"));
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(calls.answer).toHaveBeenCalledWith("tok", { candidate_id: "BE-X001", item: "postgresql", choice: "not_shown_unknown", lines: [] }));
  });
});

describe("resuming and the end", () => {
  test("opens on the first person not finished", async () => {
    const all = five();
    all[0] = { ...all[0], complete: true };
    calls.get.mockResolvedValue(open(all));
    render(<LabelReviewSurvey token="tok" />);
    expect(await screen.findByLabelText("Progress")).toHaveTextContent("2 of 5");
    expect(screen.getByRole("heading", { name: "BE-X002 · Senior Backend Engineer" })).toBeInTheDocument();
  });

  test("the overall question comes last and the final one finishes", async () => {
    const done = (key: string, kind: SurveyItem["kind"]) => item(key, kind, { answer: { choice: "shown", words: "Shown", evidence: ["x"] }, claude: kind === "function" ? null : CLAUDE, verdict: kind === "function" ? null : { verdict: "agree", reason: null } });
    const all = five().map((c, i) => (i < 4 ? { ...c, complete: true } : { ...c, items: [done("function", "function"), done("postgresql", "competency"), done("mentoring", "competency")] }));
    calls.get.mockResolvedValue(open(all));
    calls.overall.mockResolvedValue({ advance: "maybe", reason: null, review_done: true });
    render(<LabelReviewSurvey token="tok" />);
    await screen.findByText("Would you advance this person to a first interview?");
    fireEvent.click(screen.getByLabelText("Maybe"));
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    expect(await screen.findByText("Thank you. You're done.")).toBeInTheDocument();
  });

  test("a finished link says so; a dead one says it isn't available", async () => {
    calls.get.mockResolvedValueOnce({ status: "done", answers: 20 });
    const { unmount } = render(<LabelReviewSurvey token="tok" />);
    expect(await screen.findByText("Already completed")).toBeInTheDocument();
    expect(screen.getByText(/You gave 20 answers/)).toBeInTheDocument();
    unmount();
    calls.get.mockRejectedValueOnce(new Error("Not found"));
    render(<LabelReviewSurvey token="gone" />);
    expect(await screen.findByText("This review link isn't available")).toBeInTheDocument();
  });

  test("currentItem waits for Agree or Disagree before moving on", () => {
    const c = person("X", { items: [item("function", "function", { answer: { choice: "match", words: "Same kind", evidence: [] } }), item("postgresql", "competency", { answer: { choice: "shown", words: "Shown", evidence: ["x"] }, claude: CLAUDE })] });
    expect(currentItem(c)?.key).toBe("postgresql");
  });
});
