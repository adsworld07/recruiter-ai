import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { WorkspaceHeader } from "./workspace-header";

vi.mock("@/components/ui/toast", () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock("./role-owner", () => ({ RoleOwner: () => <span>owner</span> }));

const goal = (status: string) => ({ id: "g1", title: "Backend", status, public_job: { status: "published", slug: "x", public_title: "Backend" } }) as unknown as api.HiringGoalOut;
const props = {
  assistantStatus: "Working", candidateCount: 3, activeTab: "twin" as const, onTabChange: vi.fn(), scorecardOpen: false, onToggleScorecard: vi.fn(),
  onRequestCloseRole: vi.fn(), onRequestShareRole: vi.fn(), onRequestEditJob: vi.fn(), onRequestCopyRole: vi.fn(), onOwnerChanged: vi.fn(),
};

describe("the role's More menu (B-07, B-08, B-14)", () => {
  it("opens the interview plan, the applicant reply and the shared shortlist", () => {
    const onRequest = vi.fn();
    render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={onRequest} />);
    for (const [name, key] of [["Interview plan", "plan"], ["Share shortlist", "share"], ["Reply to applicants", "reply"]]) {
      fireEvent.click(screen.getByRole("button", { name: "More" }));
      fireEvent.click(screen.getByRole("menuitem", { name }));
      expect(onRequest).toHaveBeenLastCalledWith(key);
    }
  });

  it("simulation 4c: once someone is shortlisted, sharing has its own button", () => {
    const onRequest = vi.fn();
    render(<WorkspaceHeader {...props} shortlistedCount={2} goal={goal("published")} onRequest={onRequest} />);
    fireEvent.click(screen.getByRole("button", { name: "Share shortlist" }));
    expect(onRequest).toHaveBeenCalledWith("share");
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.queryByRole("menuitem", { name: "Share shortlist" })).toBeNull();
  });

  it("218: a role with no client says so where others have one", () => {
    const { rerender } = render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Add client" })).toBeNull();
    rerender(<WorkspaceHeader {...props} goal={{ ...goal("published"), client_missing: true }} onRequest={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Add client" }));
    expect(screen.getByRole("dialog", { name: "Who is this role for?" })).toBeInTheDocument();
  });

  it("a closed role only offers what still makes sense", () => {
    render(<WorkspaceHeader {...props} goal={goal("closed")} onRequest={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["What to look for", "Copy this role"]);
    expect(screen.queryByRole("menuitem", { name: "Close role" })).toBeNull();
  });
});

describe("a calm header (UX polish, problem 1)", () => {
  const buttonsOutsideMenu = () =>
    screen.getAllByRole("button").filter((b) => !b.closest("[role=menu]") && b.getAttribute("role") !== "tab").map((b) => b.textContent?.trim());

  it("shows one primary action, Add candidates and More; nothing else", () => {
    render(<WorkspaceHeader {...props} shortlistedCount={2} goal={goal("published")} onRequest={vi.fn()} onRequestAddCandidates={vi.fn()} />);
    expect(buttonsOutsideMenu()).toEqual(["Share shortlist", "Add candidates", "More"]);
    expect(document.querySelectorAll(".hw-header-actions .hw-btn-primary")).toHaveLength(1);
    for (const gone of ["Close role", "Copy job link", "What to look for", "Add client"]) {
      expect(screen.queryByRole("button", { name: gone })).toBeNull();
    }
  });

  it("before anyone is shortlisted, Add candidates is the one primary action", () => {
    const add = vi.fn();
    render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={vi.fn()} onRequestAddCandidates={add} />);
    const primary = document.querySelectorAll<HTMLButtonElement>(".hw-header-actions .hw-btn-primary");
    expect([...primary].map((b) => b.textContent)).toEqual(["Add candidates"]);
    fireEvent.click(primary[0]);
    expect(add).toHaveBeenCalled();
  });

  it("Close role is the last item under More, below a divider, never beside everyday actions", () => {
    const close = vi.fn();
    render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={vi.fn()} onRequestCloseRole={close} onRequestAddCandidates={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const menu = screen.getByRole("menu", { name: "Role actions" });
    const kids = [...menu.children].filter((k) => k.getAttribute("aria-hidden") !== "true");
    expect(kids.at(-1)?.textContent).toBe("Close role");
    expect(kids.at(-2)?.getAttribute("role")).toBe("separator");
    fireEvent.click(screen.getByRole("menuitem", { name: "Close role" }));
    expect(close).toHaveBeenCalled();
  });

  it("everything that left the header is one press away under More", () => {
    const toggle = vi.fn();
    render(<WorkspaceHeader {...props} goal={goal("published")} onToggleScorecard={toggle} onRequest={vi.fn()} onRequestAddCandidates={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const names = screen.getAllByRole("menuitem").map((m) => m.textContent);
    for (const n of ["What to look for", "Copy job link", "Interview plan", "Reply to applicants", "Add client", "Edit job page", "Copy this role", "Close role"]) {
      expect(names).toContain(n);
    }
    fireEvent.click(screen.getByRole("menuitem", { name: "What to look for" }));
    expect(toggle).toHaveBeenCalled();
  });

  it("the menu is keyboard-driven: focus starts on the first item, arrows move, Escape returns to More", () => {
    render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={vi.fn()} onRequestAddCandidates={vi.fn()} />);
    const more = screen.getByRole("button", { name: "More" });
    fireEvent.click(more);
    const items = screen.getAllByRole("menuitem");
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0], { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1], { key: "End" });
    expect(document.activeElement?.textContent).toBe("Close role");
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(more);
  });

  it("a client's name stays in view as words; changing it is under More", () => {
    const named = { ...goal("published"), client_name: "PayNest", client_named: false } as api.HiringGoalOut;
    render(<WorkspaceHeader {...props} goal={named} onRequest={vi.fn()} />);
    expect(screen.getByText("for PayNest")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Client: PayNest, not named to candidates" }));
    expect(screen.getByRole("dialog", { name: "Who is this role for?" })).toBeInTheDocument();
  });
});

describe("the status chip doesn't repeat Needs you (problem 2)", () => {
  it("says Live while people wait on the recruiter", () => {
    render(<WorkspaceHeader {...props} assistantStatus="Waiting on you" goal={goal("published")} onRequest={vi.fn()} />);
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.queryByText(/needs you/i)).toBeNull();
  });
});

describe("the role's tabs", () => {
  it("the Candidates tab is named by what it shows, count included (WCAG 2.5.3, axe)", () => {
    render(<WorkspaceHeader {...props} goal={goal("published")} onRequest={vi.fn()} />);
    const tab = screen.getByRole("tab", { name: /^Candidates,\s*3$/ });
    expect(tab.getAttribute("aria-label")).toBeNull();
  });
});

it("on a closed role, adding people is not the main action (finding 99)", () => {
  render(<WorkspaceHeader {...props} goal={goal("closed")} onRequest={vi.fn()} onRequestAddCandidates={vi.fn()} />);
  expect(document.querySelectorAll(".hw-header-actions .hw-btn-primary")).toHaveLength(0);
  expect(screen.getByRole("button", { name: "Add candidates" })).toHaveClass("hw-btn-secondary");
});
