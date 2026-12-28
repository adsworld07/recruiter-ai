import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { TranscriptBrief } from "./transcript-brief";

const note = (over: Partial<api.InterviewNoteOut> = {}) => ({
  id: "n1", application_id: "a1", interview_id: "i1", kind: "transcript", title: "Call", body: "x",
  speakers: [{ name: "Harper", turns: 9 }, { name: "Asha", turns: 8 }], likely_candidate: "Asha",
  candidate_speaker: null, consent_confirmed: false, brief: null, ...over,
}) as api.InterviewNoteOut;
const ready: api.InterviewBrief = {
  id: "b1", status: "ready", error: null, updated_at: null, outdated: false,
  content: {
    candidate_speaker: "Asha", complete: true,
    requirements: [
      { requirement_id: "r1", name: "Kafka", importance: "must_have", difference: "The resume says 3 years; they said one.", resume: "3 years of Kafka",
        said: [{ stance: "shows", quote: "I ran Kafka for a year", asked: "How long with Kafka?" }] },
      { requirement_id: "r2", name: "Go", importance: "nice_to_have", difference: null, resume: null, said: [] }],
    also_discussed: [{ topic: "Notice period", quote: "I can start in thirty days" }], not_discussed: ["Go"],
    next_questions: [{ about: "Go", ask: "What have you built in Go?", why: "It didn't come up." }],
    draft: { strengths: "Ran Kafka", concerns: "One year only", observations: "Can start in 30 days" },
  },
};

describe("reading an interview transcript (B-10)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("needs to know who the candidate is and that everyone agreed to the recording", async () => {
    const ask = vi.spyOn(api, "askForBrief").mockResolvedValue(note());
    const onChanged = vi.fn();
    render(<TranscriptBrief note={note()} onChanged={onChanged} onUseDraft={vi.fn()} />);
    expect(screen.getByLabelText("Who is the candidate?")).toHaveValue("Asha");
    const go = screen.getByRole("button", { name: "Read this transcript" });
    expect(go).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /agreed to it being recorded/ }));
    fireEvent.click(go);
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(ask).toHaveBeenCalledWith("n1", { candidate_speaker: "Asha", consent_confirmed: true });
  });

  it("doesn't guess the candidate when it can't tell", () => {
    render(<TranscriptBrief note={note({ likely_candidate: null, consent_confirmed: true })} onChanged={vi.fn()} onUseDraft={vi.fn()} />);
    expect(screen.getByLabelText("Who is the candidate?")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Read this transcript" })).toBeDisabled();
  });

  it("says why a transcript without speaker names can't be read", () => {
    render(<TranscriptBrief note={note({ speakers: [] })} onChanged={vi.fn()} onUseDraft={vi.fn()} />);
    expect(screen.getByText(/doesn't say who is speaking/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read this transcript" })).toBeNull();
  });

  it("shows their words, the difference from the resume, what's left to ask, and offers a draft", () => {
    const onUseDraft = vi.fn();
    render(<TranscriptBrief note={note({ brief: ready, candidate_speaker: "Asha", consent_confirmed: true })} onChanged={vi.fn()} onUseDraft={onUseDraft} />);
    expect(screen.getByText("“I ran Kafka for a year”")).toBeInTheDocument();
    expect(screen.getByText("The resume says 3 years; they said one.")).toBeInTheDocument();
    expect(screen.getByText(/Didn't come up: Go/)).toBeInTheDocument();
    expect(screen.getByText("What have you built in Go?")).toBeInTheDocument();
    expect(screen.getByText("“I can start in thirty days”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start feedback from this" }));
    expect(onUseDraft).toHaveBeenCalledWith(ready.content!.draft);
  });

  it("an edited transcript or an unfinished reading is said plainly", () => {
    render(<TranscriptBrief note={note({ brief: { ...ready, outdated: true, content: { ...ready.content!, complete: false } }, consent_confirmed: true })} onChanged={vi.fn()} onUseDraft={vi.fn()} />);
    expect(screen.getByText(/edited after I read it/)).toBeInTheDocument();
    expect(screen.getByText(/too long to read to the end/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read it again" })).toBeEnabled();
  });

  it("a failure keeps the reason and a way to try again", () => {
    render(<TranscriptBrief note={note({ brief: { ...ready, status: "failed", content: null, error: "The reading didn't finish." }, candidate_speaker: "Asha", consent_confirmed: true })} onChanged={vi.fn()} onUseDraft={vi.fn()} />);
    expect(screen.getByText("The reading didn't finish.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });
});
