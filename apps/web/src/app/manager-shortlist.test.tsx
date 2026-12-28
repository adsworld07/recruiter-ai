import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";
import robots from "./robots";
import ManagerShortlistPage from "./r/[token]/page";
import OutsideFeedbackPage from "./f/[token]/page";

vi.mock("next/navigation", () => ({ useParams: () => ({ token: "tok" }) }));
vi.mock("@/lib/site-origin", () => ({ siteOrigin: async () => "https://app.example.com" }));

const data: api.PublicShortlist = {
  status: "open", role: "Backend Engineer", organization: "Acme", reviewer: "Mina",
  people: [{ application_id: "a1", name: "Asha", read: "Shows 1 of 2 must-haves.", answer: null, requirements: [
    { name: "Kafka", importance: "must_have", verdict: "shown", quotes: ["Ran Kafka in production"], ratings: [{ interviewer: "Harper", label: "Good" }] },
    { name: "Go", importance: "must_have", verdict: "open", quotes: [], ratings: [] }] }],
};

describe("the hiring manager's page (/r/[token], B-14)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows evidence per requirement and takes a yes", async () => {
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue(data);
    const answer = vi.spyOn(api, "answerPublicShortlist").mockResolvedValue({ verdict: "yes" });
    render(<ManagerShortlistPage />);
    expect(await screen.findByText("Ran Kafka in production")).toBeInTheDocument();
    expect(screen.getByText("Not settled yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes to Asha" }));
    await waitFor(() => expect(answer).toHaveBeenCalledWith("tok", { application_id: "a1", verdict: "yes", note: "" }));
    expect(await screen.findByText(/You said yes/)).toBeInTheDocument();
  });

  it("greets them by first name, as the email did", async () => {
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue({ ...data, reviewer: "Mina Rao" });
    render(<ManagerShortlistPage />);
    expect(await screen.findByText(/^Hi Mina\. Say yes/)).toBeInTheDocument();
  });

  it("shows pay only when it was shared, and the recruiter's reply", async () => {
    const [person] = data.people;
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue({ ...data, people: [
      { ...person, pay: { current_ctc: "18 LPA", expected_ctc: null, notice_period: "60 days" }, answer: { verdict: "question", note: "When?", reply: "From 2 March." } }] });
    render(<ManagerShortlistPage />);
    expect(await screen.findByText(/Current pay: 18 LPA · Expected pay: not stated · Notice period: 60 days/)).toBeInTheDocument();
    expect(screen.getByText(/From 2 March\./)).toBeInTheDocument();
  });

  it("says who they are now, how the years add up, and pay as the resume wrote it", async () => {
    const [person] = data.people;
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue({ ...data, people: [{ ...person, now: "Senior Engineer, Tallywise (Mar 2021 - Present)",
      pay: { current_ctc: null, expected_ctc: null, notice_period: "One month", mentioned: "Base £52k, OTE £104k" },
      requirements: [{ ...person.requirements[0], note: "Jobs on the resume add up to 7 years 6 months." }] }] });
    render(<ManagerShortlistPage />);
    expect(await screen.findByText("Senior Engineer, Tallywise (Mar 2021 - Present)")).toBeInTheDocument();
    expect(screen.getByText("Jobs on the resume add up to 7 years 6 months.")).toBeInTheDocument();
    expect(screen.getByText("Pay: Base £52k, OTE £104k · Notice period: One month")).toBeInTheDocument();
  });

  it("a note written after answering is sent only with its own button, and says so until then", async () => {
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue(data);
    const answer = vi.spyOn(api, "answerPublicShortlist").mockResolvedValue({ verdict: "no" });
    render(<ManagerShortlistPage />);
    fireEvent.click(await screen.findByRole("button", { name: "No to Asha" }));
    await screen.findByText(/You said no/);
    expect(screen.queryByText(/isn't sent yet/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Note or question about Asha"), { target: { value: "Above our band." } });
    expect(screen.getByText("Your note isn't sent yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send note about Asha" }));
    await waitFor(() => expect(answer).toHaveBeenLastCalledWith("tok", { application_id: "a1", verdict: "no", note: "Above our band." }));
    await waitFor(() => expect(screen.queryByText(/isn't sent yet/)).toBeNull());
  });

  it("a question needs its words", async () => {
    vi.spyOn(api, "getPublicShortlist").mockResolvedValue(data);
    const answer = vi.spyOn(api, "answerPublicShortlist").mockResolvedValue({ verdict: "question" });
    render(<ManagerShortlistPage />);
    const ask = await screen.findByRole("button", { name: "Ask about Asha" });
    expect(ask).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Note or question about Asha"), { target: { value: "When can she start?" } });
    fireEvent.click(ask);
    await waitFor(() => expect(answer).toHaveBeenCalledWith("tok", { application_id: "a1", verdict: "question", note: "When can she start?" }));
  });

  it("a closed or unknown link explains itself", async () => {
    vi.spyOn(api, "getPublicShortlist").mockResolvedValueOnce({ ...data, status: "closed", people: [] }).mockRejectedValueOnce(new Error("Link not found"));
    const { unmount } = render(<ManagerShortlistPage />);
    expect(await screen.findByText(/shortlist link isn't available/)).toBeInTheDocument();
    unmount();
    render(<ManagerShortlistPage />);
    expect(await screen.findByText(/shortlist link isn't available/)).toBeInTheDocument();
  });

  it("is kept out of search engines", async () => {
    expect((await robots()).rules).toMatchObject({ disallow: expect.arrayContaining(["/r/"]) });
  });
});

const before = {
  status: "open", stage: "before", when: "Mon 21 Dec, 10:30 (IST)", where: "https://meet.example.com/x", message: null,
  organization_name: "Acme", role_title: "Backend Engineer", candidate_name: "Asha", reviewer_name: "Harper", interview_type: "Technical",
  interview_date: "2026-12-21", requirements: [{ id: "r1", name: "Kafka", importance: "must_have" }], rating_labels: { "3": "Good" },
  questions: [{ about: "Kafka", ask: "Can you walk me through a time you ran Kafka?", why: "The resume doesn't settle it." }],
} as sapi.PublicFeedbackView;

describe("an interviewer's link before and after the interview (B-11)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("before: when, where and what to ask; no form", async () => {
    vi.spyOn(sapi, "getPublicFeedback").mockResolvedValue(before);
    render(<OutsideFeedbackPage />);
    expect(await screen.findByText(/Mon 21 Dec, 10:30/)).toBeInTheDocument();
    expect(screen.getByText("Can you walk me through a time you ran Kafka?")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /meet.example.com/ })).toHaveAttribute("href", "https://meet.example.com/x");
    expect(screen.queryByRole("button", { name: "Send feedback" })).toBeNull();
  });

  it("before: says so when there is no gap to ask about", async () => {
    vi.spyOn(sapi, "getPublicFeedback").mockResolvedValue({ ...before, questions: [] });
    render(<OutsideFeedbackPage />);
    expect(await screen.findByText(/What we have so far covers these/)).toBeInTheDocument();
  });

  it("B6: says what the round is there to find out, even with nothing left to ask", async () => {
    vi.spyOn(sapi, "getPublicFeedback").mockResolvedValue({ ...before, questions: [], covers: ["Kafka", "SQL"] });
    render(<OutsideFeedbackPage />);
    expect(await screen.findByRole("heading", { name: "This interview should cover" })).toBeInTheDocument();
    expect(screen.getByText("SQL")).toBeInTheDocument();
    expect(screen.queryByText(/What we have so far covers these/)).toBeNull();
  });

  it("after: the form", async () => {
    vi.spyOn(sapi, "getPublicFeedback").mockResolvedValue({ ...before, stage: "after", when: null, where: null });
    render(<OutsideFeedbackPage />);
    expect(await screen.findByRole("button", { name: "Send feedback" })).toBeInTheDocument();
  });
});
