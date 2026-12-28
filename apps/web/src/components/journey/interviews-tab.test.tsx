import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";
import { InterviewsTab } from "./interviews-tab";

// The full panels are tested on their own; here, which one opens and how.
vi.mock("./interviews-panel", () => ({
  InterviewsPanel: (p: { startCreating?: boolean; openForm?: number }) => (
    <div data-testid="interviews-panel">
      {p.startCreating || p.openForm ? "form open" : "list"}
      {/* Like the real form: an earlier field, and the meeting link it focuses itself. */}
      {p.startCreating && <><input aria-label="Interview type" /><input aria-label="Meeting link" autoFocus /></>}
    </div>
  ),
}));
vi.mock("./feedback-panel", () => ({
  FeedbackPanel: (p: { start?: string }) => <div data-testid="feedback-panel">{p.start ?? "none"}</div>,
}));

const nothing = () => {
  vi.spyOn(api, "listInterviews").mockResolvedValue([]);
  vi.spyOn(api, "listFeedback").mockResolvedValue([]);
  vi.spyOn(api, "listNotes").mockResolvedValue([]);
  vi.spyOn(sapi, "listFeedbackRequests").mockResolvedValue([]);
};

describe("InterviewsTab (problem 6)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("with nothing yet, is one next step, with the others one click away", async () => {
    nothing();
    render(<InterviewsTab applicationId="a1" />);
    const go = await screen.findByRole("button", { name: "Schedule an interview" });
    expect(go).toHaveClass("btn-primary");
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Schedule an interview", "Add feedback", "Ask for feedback by link", "Add a note or transcript"]);
    expect(screen.queryByTestId("interviews-panel")).toBeNull();
    fireEvent.click(go);
    expect(screen.getByTestId("interviews-panel")).toHaveTextContent("form open");
    expect(screen.getByTestId("feedback-panel")).toHaveTextContent("none");
  });

  it("keeps the cursor where the form put it (the meeting link)", async () => {
    nothing();
    render(<InterviewsTab applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Schedule an interview" }));
    await new Promise((r) => setTimeout(r, 120));
    expect(screen.getByLabelText("Meeting link")).toHaveFocus();
  });

  it.each([
    ["Add feedback", "feedback"],
    ["Ask for feedback by link", "ask"],
    ["Add a note or transcript", "note"],
  ])("%s opens the full tab with that form showing", async (label, start) => {
    nothing();
    render(<InterviewsTab applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: label }));
    expect(screen.getByTestId("interviews-panel")).toHaveTextContent("list");
    expect(screen.getByTestId("feedback-panel")).toHaveTextContent(start);
  });

  it("57: asked for from the bar, the form is already open, with or without earlier interviews", async () => {
    nothing();
    const { rerender, unmount } = render(<InterviewsTab applicationId="a1" openForm={0} />);
    await screen.findByRole("button", { name: "Schedule an interview" });
    rerender(<InterviewsTab applicationId="a1" openForm={1} />);
    expect(await screen.findByText("form open")).toBeInTheDocument();
    unmount();
    nothing();
    vi.spyOn(api, "listInterviews").mockResolvedValue([{ id: "i" }] as never);
    const again = render(<InterviewsTab applicationId="a1" openForm={0} />);
    expect(await screen.findByText("list")).toBeInTheDocument();
    again.rerender(<InterviewsTab applicationId="a1" openForm={1} />);
    expect(await screen.findByText("form open")).toBeInTheDocument();
  });

  it("once anything exists, or if it cannot tell, shows the full tab", async () => {
    nothing();
    vi.spyOn(api, "listNotes").mockResolvedValue([{ id: "n" }] as never);
    const { unmount } = render(<InterviewsTab applicationId="a1" />);
    expect(await screen.findByTestId("interviews-panel")).toBeInTheDocument();
    unmount();
    nothing();
    vi.spyOn(api, "listInterviews").mockRejectedValue(new Error("down"));
    render(<InterviewsTab applicationId="a1" />);
    expect(await screen.findByTestId("feedback-panel")).toBeInTheDocument();
  });
});
