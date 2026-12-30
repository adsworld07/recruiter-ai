import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { RoleSignalsBanner } from "./role-signals-banner";
import { DoneByAssistant } from "./done-by-assistant";
import { RoleOwner } from "./role-owner";
import { ApplicantReplyRow, ForwardResumesRow } from "./inbound-rows";

vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

describe("what a role needs said about it (B-13, B-18)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("says nothing when nothing is wrong", async () => {
    const get = vi.spyOn(api, "getRoleSignals").mockResolvedValue({ g1: { health: null, suggestion: null } });
    const { container } = render(<RoleSignalsBanner hiringGoalId="g1" onEditCriteria={vi.fn()} onShare={vi.fn()} onChanged={vi.fn()} />);
    await waitFor(() => expect(get).toHaveBeenCalledWith("g1"));
    expect(container).toBeEmptyDOMElement();
  });

  it("a health line carries the one action that helps", async () => {
    vi.spyOn(api, "getRoleSignals").mockResolvedValue({ g1: { suggestion: null, health: { kind: "no_strong_match", text: "No strong match in 9 days. 6 of 8 people don't show Kafka.", action: "edit_criteria" } } });
    const edit = vi.fn();
    render(<RoleSignalsBanner hiringGoalId="g1" onEditCriteria={edit} onShare={vi.fn()} onChanged={vi.fn()} />);
    expect(await screen.findByText(/No strong match in 9 days/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Review the requirements" }));
    expect(edit).toHaveBeenCalled();
  });

  it("a suggestion changes nothing until the recruiter says so, and a no is final", async () => {
    vi.spyOn(api, "getRoleSignals").mockResolvedValue({ g1: { health: null, suggestion: { requirement_id: "s1", requirement: "Kafka", people: ["Asha", "Ben", "Chen"], text: "You've shortlisted 3 people whose resume doesn't show Kafka. Make it a nice-to-have?" } } });
    const answer = vi.spyOn(api, "answerSuggestion").mockResolvedValue({ changed: true });
    const changed = vi.fn();
    render(<RoleSignalsBanner hiringGoalId="g1" onEditCriteria={vi.fn()} onShare={vi.fn()} onChanged={changed} />);
    await screen.findByText(/shortlisted 3 people/);
    expect(answer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep it a must-have" }));
    await waitFor(() => expect(answer).toHaveBeenCalledWith("g1", "s1", false));
    await waitFor(() => expect(screen.queryByText(/shortlisted 3 people/)).toBeNull());
    expect(changed).not.toHaveBeenCalled();
  });

  it("accepting a suggestion refreshes the role", async () => {
    vi.spyOn(api, "getRoleSignals").mockResolvedValue({ g1: { health: null, suggestion: { requirement_id: "s1", requirement: "Kafka", people: ["Asha", "Ben", "Chen"], text: "Make it a nice-to-have?" } } });
    vi.spyOn(api, "answerSuggestion").mockResolvedValue({ changed: true });
    const changed = vi.fn();
    render(<RoleSignalsBanner hiringGoalId="g1" onEditCriteria={vi.fn()} onShare={vi.fn()} onChanged={changed} />);
    fireEvent.click(await screen.findByRole("button", { name: "Make it a nice-to-have" }));
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });
});

describe("what the assistant did unasked (B-15)", () => {
  beforeEach(() => vi.restoreAllMocks());
  const row = (i: number): api.DoneByAssistant => ({ id: `d${i}`, title: "Feedback Requested", text: `Asked Harper for feedback ${i}.`, at: new Date().toISOString(), application_id: `a${i}`, candidate_name: "Asha", hiring_goal_id: "g1", role_title: "Backend" });

  it("lists each thing with the person it was about", async () => {
    vi.spyOn(api, "listDoneByAssistant").mockResolvedValue([1, 2, 3, 4, 5, 6].map(row));
    render(<DoneByAssistant />);
    expect(await screen.findByText("Asked Harper for feedback 1.")).toBeInTheDocument();
    expect(screen.getAllByRole("link")[0]).toHaveAttribute("href", "/goals/g1?tab=candidates&candidate=a1");
    expect(screen.queryByText("Asked Harper for feedback 6.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show all 6" }));
    expect(screen.getByText("Asked Harper for feedback 6.")).toBeInTheDocument();
  });

  it("takes no space when there is nothing to say", async () => {
    const get = vi.spyOn(api, "listDoneByAssistant").mockResolvedValue([]);
    const { container } = render(<DoneByAssistant hiringGoalId="g1" />);
    await waitFor(() => expect(get).toHaveBeenCalledWith("g1"));
    expect(container).toBeEmptyDOMElement();
  });
});

describe("who runs a role (B-14)", () => {
  beforeEach(() => vi.restoreAllMocks());
  const goal = { id: "g1", owner: null } as unknown as api.HiringGoalOut;
  const org = (n: number) => ({ members: [{ user_id: "u1", name: "Rina", email: "r@e.example" }, { user_id: "u2", name: "Dev", email: "d@e.example" }].slice(0, n) }) as unknown as api.OrganizationOut;

  it("can be given to a colleague", async () => {
    vi.spyOn(api, "getOrganization").mockResolvedValue(org(2));
    const updated = { ...goal, owner: { user_id: "u2", name: "Dev" } };
    const set = vi.spyOn(api, "setRoleOwner").mockResolvedValue(updated);
    const onChanged = vi.fn();
    render(<RoleOwner goal={goal} onChanged={onChanged} />);
    fireEvent.change(await screen.findByLabelText("Role owner"), { target: { value: "u2" } });
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(updated));
    expect(set).toHaveBeenCalledWith("g1", "u2");
  });

  it("isn't asked about when there is only one person", async () => {
    const get = vi.spyOn(api, "getOrganization").mockResolvedValue(org(1));
    const { container } = render(<RoleOwner goal={goal} onChanged={vi.fn()} />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

describe("resumes that arrive by email (B-16) and the reply people get (B-08)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("gives the address and says what happened to the last emails", async () => {
    vi.spyOn(api, "getRoleInbox").mockResolvedValue({ address: "role-abc@in.example.com", recent: [
      { id: "e1", sender: "agency@example.com", status: "read", detail: null, resumes_added: 2, at: new Date().toISOString() },
      { id: "e2", sender: "stranger@example.com", status: "refused", detail: "This sender isn't allowed.", resumes_added: 0, at: new Date().toISOString() }] });
    render(<ul><ForwardResumesRow hiringGoalId="g1" /></ul>);
    expect(await screen.findByText("role-abc@in.example.com")).toBeInTheDocument();
    expect(screen.getByText(/agency@example.com.*2 resumes added/)).toBeInTheDocument();
    expect(screen.getByText(/This sender isn't allowed/)).toBeInTheDocument();
  });

  it("says whether applicants hear back", async () => {
    vi.spyOn(api, "getAcknowledgement").mockResolvedValue({ enabled: false, subject: "", body: "", approved_by: null, approved_at: null });
    render(<ul><ApplicantReplyRow hiringGoalId="g1" /></ul>);
    expect(await screen.findByText(/don't get a reply/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Write the reply" }));
    expect(screen.getByRole("dialog", { name: "Reply to everyone who applies" })).toBeInTheDocument();
  });
});
