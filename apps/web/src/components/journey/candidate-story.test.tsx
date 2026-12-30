import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CandidateStoryView } from "./candidate-story";
import { ComparePeople } from "./compare-people";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async (o) => ({ ...(await o<typeof import("@/lib/api")>()), comparePeople: vi.fn() }));

const req = (over: Partial<api.CandidateStory["requirements"][0]> = {}): api.CandidateStory["requirements"][0] => ({
  requirement_id: "r1", name: "Kafka", importance: "must_have", state: "supported", verdict: "mixed",
  resume: ["Moved ledger events to Kafka"], answers: [],
  ratings: [{ interviewer: "Harper", rating: 4, label: "Strong", note: "ran it alone" }],
  said: [{ stance: "denies", quote: "I have not run Kafka myself", asked: "Who ran Kafka?", difference: "The resume says otherwise." }], ...over,
});
const story = (requirements = [req()]): api.CandidateStory => ({
  read: "The sources disagree on Kafka. That is worth settling before you decide.", requirements, open: ["Kafka"],
  recommendations: [{ interviewer: "Harper", recommendation: "Recommend" }],
});

describe("one story per person", () => {
  it("puts every source side by side, attributed, and says where they differ", () => {
    render(<CandidateStoryView story={story()} openEvidence />);
    const row = screen.getByRole("group", { name: /Kafka/ });
    expect(within(row).getByText("Sources disagree")).toBeInTheDocument();
    expect(within(row).getByText(/Moved ledger events to Kafka/)).toBeInTheDocument();
    expect(within(row).getByText(/Harper: Strong/)).toBeInTheDocument();
    expect(within(row).getByText(/I have not run Kafka myself/)).toBeInTheDocument();
    expect(within(row).getByText("The resume says otherwise.")).toBeInTheDocument();
    expect(screen.getByText(/worth settling before you decide/)).toBeInTheDocument();
  });

  it("the quotes stay closed for people who asked for that, one click away", () => {
    render(<CandidateStoryView story={story()} openEvidence={false} />);
    expect(screen.queryByText(/Moved ledger events/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Show evidence for Kafka/ }));
    expect(screen.getByText(/Moved ledger events/)).toBeInTheDocument();
  });

  it("an open requirement can be closed again from the keyboard, and its button says which way it goes", () => {
    render(<CandidateStoryView story={story()} openEvidence />);
    const hide = screen.getByRole("button", { name: "Hide evidence for Kafka" });
    expect(hide).toHaveAttribute("aria-expanded", "true");
    expect(hide).toHaveTextContent("Hide evidence");
    expect(hide.closest(".cw-req-row")).not.toBeNull();
    hide.focus();
    expect(hide).toHaveFocus();
    fireEvent.click(hide);
    const show = screen.getByRole("button", { name: "Show evidence for Kafka" });
    expect(show).toHaveAttribute("aria-expanded", "false");
    expect(show).toHaveTextContent("Show evidence");
  });

  it("B2: what an answer settled is never credited to the resume", () => {
    render(<CandidateStoryView story={story([req({ verdict: "shown" as never, state: "supported", resume: [], ratings: [], said: [],
      answers: ["I ran PostgreSQL for two years"] as never })])} openEvidence />);
    expect(screen.queryByText(/Shown on the resume/)).toBeNull();
    expect(screen.getByText(/Nothing on the resume settles this/)).toBeInTheDocument();
  });

  it("missing evidence is called unsettled, never a failure", () => {
    render(<CandidateStoryView story={story([req({ verdict: "open", state: "unknown", resume: [], ratings: [], said: [] })])} openEvidence />);
    expect(screen.getByText("Not settled yet")).toBeInTheDocument();
    expect(screen.getByText(/Nothing on the resume settles this/)).toBeInTheDocument();
  });
});

describe("G1: a read changed by the interview", () => {
  it("names every source: from the resume, from the interview, the interviewer's note", () => {
    render(<CandidateStoryView story={story()} openEvidence />);
    const row = screen.getByRole("group", { name: /Kafka/ });
    expect(within(row).getByText("From the resume")).toBeInTheDocument();
    expect(within(row).getByText("From the interview")).toBeInTheDocument();
    expect(within(row).getByText("Interviewer's note")).toBeInTheDocument();
  });

  it("what the interview settled is never credited to the resume", () => {
    render(<CandidateStoryView story={story([req({ verdict: "shown", state: "supported", resume: [], ratings: [], after_interview: true,
      said: [{ stance: "shows", quote: "I moved our cluster to Kubernetes in two weekends", asked: "", difference: null }] as never })])} openEvidence />);
    expect(screen.queryByText(/Shown on the resume/)).toBeNull();
    expect(screen.getByText(/Nothing on the resume settles this/)).toBeInTheDocument();
    expect(screen.getByText(/in two weekends/)).toBeInTheDocument();
  });
});

describe("D77: discussed in the interview, not shown", () => {
  const vague = req({ verdict: "open", state: "unknown", resume: [], ratings: [], discussed_not_shown: true,
    said: [{ stance: "shows", quote: "I think I've played with Kubernetes a bit", asked: "", difference: null }] as never });

  it("a must-have the interview talked about without showing it says so, in the assistant's voice, and holds nothing against them", () => {
    render(<CandidateStoryView story={story([vague])} openEvidence={false} />);
    const row = screen.getByRole("group", { name: /Kafka/ });
    const line = within(row).getByText(/Discussed in the interview, not shown/);
    expect(line.textContent).toBe("Discussed in the interview, not shown. I don't count that against them.");
    expect(line.closest(".cw-req-discussed")?.querySelector(".assistant-glyph")).not.toBeNull();
    // The verdict is untouched: still open, never "Not met".
    expect(within(row).getByText("Not settled yet")).toBeInTheDocument();
    expect(within(row).queryByText("Not met")).toBeNull();
  });

  it("a requirement nobody discussed, or one the interview showed, has no such line", () => {
    render(<CandidateStoryView story={story([req({ requirement_id: "a", name: "Kafka", verdict: "open", state: "unknown", said: [], ratings: [] }),
      req({ requirement_id: "b", name: "Go", verdict: "shown", said: [], ratings: [], after_interview: true })])} openEvidence={false} />);
    expect(screen.queryByText(/Discussed in the interview/)).toBeNull();
  });
});

describe("D75: a rating is the interviewer's view", () => {
  it("a rating with no note reads as their view beside the assistant's read, and settles nothing", () => {
    render(<CandidateStoryView openEvidence={false} story={story([req({ verdict: "open", state: "unknown", resume: [], said: [],
      ratings: [{ interviewer: "Harper", rating: 3, label: "Good", note: "", counts: false }] as never })])} />);
    const row = screen.getByRole("group", { name: /Kafka/ });
    expect(within(row).getByText("Harper rated this 3 of 4, no note.")).toBeInTheDocument();
    expect(within(row).getByText("Not settled yet")).toBeInTheDocument();
    expect(within(row).queryByText("Shown")).toBeNull();
  });

  it("a counted note is shown as the interviewer's note, with no 'no note' line", () => {
    render(<CandidateStoryView openEvidence story={story([req({ verdict: "shown", said: [],
      ratings: [{ interviewer: "Harper", rating: 4, label: "Strong", note: "Walked me through how they ran Kafka.", counts: true }] as never })])} />);
    expect(screen.queryByText(/no note/)).toBeNull();
    expect(screen.getByText("Walked me through how they ran Kafka.")).toBeInTheDocument();
  });
});

describe("claims and sums (simulation 7 and 10)", () => {
  it("a boast reads as claimed, with why, even with the quotes closed", () => {
    render(<CandidateStoryView openEvidence={false} story={story([req({ verdict: "claimed", state: "partially_supported", ratings: [], said: [],
      note: "Claimed, no detail: the resume says “Payments visionary”." })])} />);
    expect(screen.getByText("Claimed, no detail")).toBeInTheDocument();
    expect(screen.getByText(/the resume says “Payments visionary”/)).toBeInTheDocument();
  });

  it("the jobs are added up on screen", () => {
    render(<CandidateStoryView openEvidence={false} story={story([req({ verdict: "open", state: "unknown", resume: [], ratings: [], said: [],
      note: "Jobs on the resume add up to 1 year 6 months: Jul 2025 to now. You asked for 5 or more." })])} />);
    expect(screen.getByText(/add up to 1 year 6 months/)).toBeInTheDocument();
  });
});

describe("comparing finalists", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows each requirement once with everyone beside each other, and no winner", async () => {
    vi.mocked(api.comparePeople).mockResolvedValue({ people: [
      { ...story(), application_id: "a", name: "Asha" },
      { ...story([req({ verdict: "shown", said: [] })]), application_id: "b", name: "Ben" }] });
    const onOpen = vi.fn();
    render(<ComparePeople hiringGoalId="g" ids={["a", "b"]} onClose={vi.fn()} onOpen={onOpen} />);
    await waitFor(() => expect(screen.getByRole("row", { name: /Kafka/ })).toBeInTheDocument());
    const cells = within(screen.getByRole("row", { name: /Kafka/ })).getAllByRole("cell");
    expect(cells[0]).toHaveTextContent("Sources disagree");
    expect(cells[1]).toHaveTextContent("Shown");
    expect(document.body.textContent).not.toMatch(/best|winner|score|rank|%/i);
    fireEvent.click(screen.getByRole("button", { name: "Open Ben" }));
    expect(onOpen).toHaveBeenCalledWith("b");
  });
});
