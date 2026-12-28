/// <reference types="@testing-library/jest-dom" />
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EmailPreview, LiveEmailPreview } from "./email-preview";
import { MessageCard } from "./journey/message-card";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ renderMessage: vi.fn() }));

const html = "<!DOCTYPE html><html><head><title>x</title></head><body><p>Northwind Talent</p><p>Hi Asha,</p><p>Powered by Recruiter AI</p></body></html>";
const email = { subject: "Your application", preview_line: "Thank you for applying.", html, text: "Hi Asha," };
const draft = { kind: "rejection" as const, subject: "Your application", body: "Hi Asha,", message_id: "m1" };

describe("the email preview on approval screens", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows the server's own email in a frame that can't run scripts, send forms or open windows", () => {
    render(<EmailPreview html={html} subject="Your application" previewLine="Thank you for applying." />);
    const frame = screen.getByTitle("The email they'll get");
    expect(frame.getAttribute("sandbox")).toBe("allow-same-origin");
    // Only the inert-links tag is added; everything the candidate reads is untouched.
    expect(frame.getAttribute("srcdoc")!.replace('<base target="_blank">', "")).toBe(html);
    expect(screen.getByText("Your application")).toBeInTheDocument();
    expect(screen.getByText("Thank you for applying.")).toBeInTheDocument();
  });

  it("asks for exactly the words shown, and follows an edit", async () => {
    vi.mocked(api.renderMessage).mockResolvedValue(email);
    const { rerender } = render(<LiveEmailPreview draft={draft} />);
    await waitFor(() => expect(api.renderMessage).toHaveBeenCalledWith(draft));
    rerender(<LiveEmailPreview draft={{ ...draft, body: "Hi Asha, thank you." }} />);
    await waitFor(() => expect(api.renderMessage).toHaveBeenLastCalledWith({ ...draft, body: "Hi Asha, thank you." }));
    expect(await screen.findByTitle("The email they'll get")).toBeInTheDocument();
  });

  it("never lets an earlier answer replace a later one", async () => {
    let answerFirst!: (e: api.RenderedEmail) => void;
    vi.mocked(api.renderMessage).mockReturnValueOnce(new Promise((r) => { answerFirst = r; })).mockResolvedValue({ ...email, subject: "Second" });
    const { rerender } = render(<LiveEmailPreview draft={draft} />);
    await waitFor(() => expect(api.renderMessage).toHaveBeenCalledTimes(1));
    rerender(<LiveEmailPreview draft={{ ...draft, subject: "Second" }} />);
    expect(await screen.findByText("Second")).toBeInTheDocument();
    await act(async () => answerFirst({ ...email, subject: "First" }));
    expect(screen.queryByText("First")).toBeNull();
  });

  it("falls back to the plain words, and says so, when it can't be drawn", async () => {
    vi.mocked(api.renderMessage).mockRejectedValue(new Error("offline"));
    render(<LiveEmailPreview draft={draft}><p>Hi Asha, in plain words</p></LiveEmailPreview>);
    expect(await screen.findByText(/full preview couldn't load/)).toBeInTheDocument();
    expect(screen.getByText("Hi Asha, in plain words")).toBeInTheDocument();
  });

  it("says nothing about a preview the server doesn't have yet: the plain words are there", async () => {
    vi.mocked(api.renderMessage).mockRejectedValue(Object.assign(new Error("Not Found"), { status: 404 }));
    render(<LiveEmailPreview draft={draft}><p>Hi Asha, in plain words</p></LiveEmailPreview>);
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(api.renderMessage).toHaveBeenCalled();
    expect(screen.queryByText(/couldn't load/)).toBeNull();
    expect(screen.getByText("Hi Asha, in plain words")).toBeInTheDocument();
  });

  it("sits on the approval card and follows what is typed there", async () => {
    vi.mocked(api.renderMessage).mockResolvedValue(email);
    render(<MessageCard onChanged={vi.fn()} message={{
      id: "m1", application_id: "a1", hiring_goal_id: "g1", interview_id: null, kind: "rejection", status: "draft", delivery_state: "draft",
      candidate_name: "Asha", recipient_email: "asha@example.com", reply_to: "rina@example.com", subject: "Your application", body: "Hi Asha,",
      fixed_block: "", content_hash: "h", approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: null,
      can_edit: true, can_approve: true, can_cancel: true, can_retry: false, can_confirm_delivery: false,
    }} />);
    expect(await screen.findByTitle("The email they'll get")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi Asha, new words" } });
    await waitFor(() => expect(api.renderMessage).toHaveBeenLastCalledWith({ ...draft, body: "Hi Asha, new words" }));
  });
});
