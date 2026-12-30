import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { _resetLastVisits } from "@/lib/assistant-since";
import { AssistantSinceLine } from "./assistant-since-line";

vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { user_id: "u1" } }) }));

const zero = { read: 0, questions: 0, answers: 0, feedback: 0, rejection_drafts: 0, meets_all: 0, client_replies: 0 };

describe("Since you were last here", () => {
  beforeEach(() => { window.localStorage.clear(); _resetLastVisits(); vi.restoreAllMocks(); });

  it("shows nothing on a first visit, and asks nothing of the server", () => {
    const spy = vi.spyOn(api, "getAssistantSince");
    const { container } = render(<AssistantSinceLine hiringGoalId="g1" />);
    expect(container).toBeEmptyDOMElement();
    expect(spy).not.toHaveBeenCalled();
    expect(window.localStorage.getItem("recruiter-ai.lastVisit.u1.role.g1")).not.toBeNull();
  });

  it("on Home: up to three counts, each with one plain line, counted from the record", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.home", "2026-12-17T09:00:00.000Z");
    const spy = vi.spyOn(api, "getAssistantSince").mockResolvedValue({
      since: "2026-12-17T09:00:00Z", clamped: false, total: 10,
      counts: { ...zero, read: 6, meets_all: 2, client_replies: 1, questions: 2, answers: 1 },
      client_replies: [{ verdict: "yes", application_id: "a1", reviewer: "Kavya Rao", candidate_name: "Arjun Mehta" }],
    });
    render(<AssistantSinceLine roles={[{ id: "g1", title: "Backend Engineer" }]} />);
    const card = await screen.findByRole("region", { name: "Since you were last here" });
    expect(spy).toHaveBeenCalledWith("2026-12-17T09:00:00.000Z", undefined);
    const rows = card.querySelectorAll("li");
    expect(Array.from(rows).map((r) => r.textContent)).toEqual([
      "6resumes read. 2 meet every must-have.",
      "1client reply: Kavya said yes to Arjun.",
      "2screening questions drafted. Nothing is sent until you approve.",
    ]);
    // The counts are the assistant's: set apart in the mono face; the AI tag says whose.
    expect(rows[0].querySelector(".assistant-count")?.textContent).toBe("6");
    expect(card.querySelector("h2 > .assistant-glyph")).toHaveAttribute("aria-hidden", "true");
    // Not working: no working line.
    expect(card.querySelector(".assistant-working-line")).toBeNull();
    // Everything else is one press away, with each role's full record.
    fireEvent.click(screen.getByRole("button", { name: "See everything I did" }));
    expect(card.querySelectorAll("li")).toHaveLength(4);
    expect(screen.getByRole("link", { name: "Backend Engineer" })).toHaveAttribute("href", "/goals/g1?tab=assistant");
  });

  it("on a role: the same words on one line, scoped to the role, with its Assistant tab one click away", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.role.g1", "2026-12-17T09:00:00.000Z");
    const spy = vi.spyOn(api, "getAssistantSince").mockResolvedValue({ since: "2026-12-17T09:00:00Z", clamped: false, counts: { ...zero, read: 3 }, total: 3 });
    const { container } = render(<AssistantSinceLine hiringGoalId="g1" />);
    expect(await screen.findByText("resumes read.", { exact: false })).toBeInTheDocument();
    expect(container.textContent).toBe("Since you were last here: 3 resumes read. See everything I did");
    expect(spy).toHaveBeenCalledWith("2026-12-17T09:00:00.000Z", "g1");
    expect(screen.getByRole("link", { name: "See everything I did" })).toHaveAttribute("href", "/goals/g1?tab=assistant");
  });

  it("when nothing happened: one quiet line, not an empty card; when the count can't be fetched: nothing", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.home", "2026-12-17T09:00:00.000Z");
    const spy = vi.spyOn(api, "getAssistantSince").mockResolvedValue({ since: "x", clamped: false, counts: zero, total: 0 });
    const { container, unmount } = render(<AssistantSinceLine />);
    expect(await screen.findByText("Nothing new since you were last here.")).toBeInTheDocument();
    expect(container.querySelector("section")).toBeNull();
    unmount();
    _resetLastVisits();
    const before = spy.mock.calls.length;
    spy.mockRejectedValue(new Error("down"));
    const again = render(<AssistantSinceLine />);
    await waitFor(() => expect(spy.mock.calls.length).toBeGreaterThan(before));
    expect(again.container).toBeEmptyDOMElement();
  });

  it("while the assistant is really working, the working line runs across the top of the card", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.home", "2026-12-17T09:00:00.000Z");
    vi.spyOn(api, "getAssistantSince").mockResolvedValue({ since: "x", clamped: false, counts: { ...zero, read: 2 }, total: 2 });
    const { rerender } = render(<AssistantSinceLine working />);
    const card = await screen.findByRole("region", { name: "Since you were last here" });
    expect(card.firstElementChild).toHaveClass("assistant-working-line", "assistant-since-working");
    expect(card.firstElementChild).toHaveAttribute("aria-hidden", "true");
    // The work ends: the line goes at once.
    rerender(<AssistantSinceLine working={false} />);
    expect(card.querySelector(".assistant-working-line")).toBeNull();
  });

  it("on a role, the working line sits on the since line, and alone when there is nothing to count yet", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.role.g1", "2026-12-17T09:00:00.000Z");
    vi.spyOn(api, "getAssistantSince").mockResolvedValue({ since: "x", clamped: false, counts: { ...zero, read: 3 }, total: 3 });
    const { container } = render(<AssistantSinceLine hiringGoalId="g1" working />);
    await screen.findByText("resumes read.", { exact: false });
    expect(container.querySelector(".assistant-working-line.assistant-since-line-working + .assistant-since-line")).not.toBeNull();
    expect(container.querySelector(".assistant-since-line > .assistant-glyph")).not.toBeNull();
    // A first visit on another role: no count, but the work is real, so the line shows.
    _resetLastVisits();
    const first = render(<AssistantSinceLine hiringGoalId="g2" working />);
    expect(first.container.querySelector(".assistant-working-line")).not.toBeNull();
    expect(first.container.textContent).toBe("");
  });

  it("an old visit says it counts the last 90 days", async () => {
    window.localStorage.setItem("recruiter-ai.lastVisit.u1.home", "2025-01-01T09:00:00.000Z");
    vi.spyOn(api, "getAssistantSince").mockResolvedValue({ since: "x", clamped: true, counts: { ...zero, read: 2 }, total: 2 });
    render(<AssistantSinceLine />);
    expect(await screen.findByRole("region", { name: "In the last 90 days" })).toBeInTheDocument();
  });
});
