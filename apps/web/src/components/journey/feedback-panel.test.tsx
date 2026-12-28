/// <reference types="@testing-library/jest-dom" />
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { FeedbackPanel } from "./feedback-panel";

vi.mock("./outside-feedback-requests", async (load) => ({ ...(await load<object>()), OutsideFeedbackRequests: () => null }));

const assessment = (over: Partial<api.InterviewAssessment> = {}) =>
  ({ feedback_count: 0, criteria: [], summary_lines: [], source_label: "Compiled", recruiter_decision: null, ...over }) as unknown as api.InterviewAssessment;
const inDays = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString();
const interview = (over: Partial<api.InterviewOut>) =>
  ({ id: "i1", status: "confirmed", interview_type: "Technical", interviewer_name: "Dev", confirmed_start: inDays(5), ...over }) as api.InterviewOut;

describe("Interview feedback (recruiter run, findings 200 and 204)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "listNotes").mockResolvedValue([]);
    vi.spyOn(api, "listFeedback").mockResolvedValue([]);
    vi.spyOn(api, "listInterviews").mockResolvedValue([]);
  });

  it("asks before feedback on an interview that is still to come, and never dates it ahead", async () => {
    vi.spyOn(api, "getInterviewAssessment").mockResolvedValue(assessment());
    vi.mocked(api.listInterviews).mockResolvedValue([interview({})]);
    render(<FeedbackPanel applicationId="a1" />);
    await waitFor(() => expect(api.listInterviews).toHaveBeenCalled());
    await act(async () => {}); // the lists have arrived
    fireEvent.click(await screen.findByRole("button", { name: /Add feedback/ }));
    expect(screen.getByLabelText("Date")).toHaveValue(new Date().toLocaleDateString("en-CA"));
    expect(screen.getByRole("status")).toHaveTextContent(/hasn't happened yet/);
  });

  it("says nothing about an interview that has been held", async () => {
    vi.spyOn(api, "getInterviewAssessment").mockResolvedValue(assessment());
    vi.mocked(api.listInterviews).mockResolvedValue([interview({ confirmed_start: inDays(-2) })]);
    render(<FeedbackPanel applicationId="a1" />);
    await waitFor(() => expect(api.listInterviews).toHaveBeenCalled());
    await act(async () => {}); // the lists have arrived
    fireEvent.click(await screen.findByRole("button", { name: /Add feedback/ }));
    expect(screen.getByLabelText("Date")).toHaveValue(new Date(inDays(-2)).toLocaleDateString("en-CA"));
    expect(screen.queryByText(/hasn't happened yet/)).toBeNull();
  });

  it("writes the date and the decision in words", async () => {
    vi.mocked(api.listFeedback).mockResolvedValue([
      { id: "f1", status: "submitted", interviewer_name: "Dev", interview_type: "Technical", interview_date: "2026-12-29", ratings: [] } as unknown as api.FeedbackOut]);
    vi.spyOn(api, "getInterviewAssessment").mockResolvedValue(assessment({
      feedback_count: 1,
      recruiter_decision: { action: "offer_made", reason: "Offer made.", at: null, source_label: "Your decision." } as never,
    }));
    render(<FeedbackPanel applicationId="a1" />);
    expect(await screen.findByText(/29 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByText(/^Offer made\.$/)).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("offer_made");
  });
});
