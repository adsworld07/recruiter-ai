import { act, render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import * as api from "@/lib/api";
import { announceRolesChanged } from "@/lib/messages-events";
import AppShell from "./app-shell";

let pathname = "/";
vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { name: "Asha Recruiter", email: "asha@example.com" }, loading: false, logout: vi.fn() }),
}));

const sidebar = () => screen.getByRole("complementary", { name: "Primary" });

describe("sidebar", () => {
  test("shows the whole email address: it may wrap after the @, never cut off", () => {
    render(<AppShell>x</AppShell>);
    const email = document.querySelector(".sidebar-account .sidebar-account-email")!;
    expect(email.textContent).toBe("asha@example.com");
    expect(email.querySelector("wbr")).not.toBeNull();
    const css = require("fs").readFileSync(require("path").resolve(__dirname, "../app/globals.css"), "utf8") as string;
    const rule = css.match(/\.sidebar-account-email \{[^}]*\}/)![0];
    expect(rule).toContain("white-space: normal");
    expect(rule).not.toContain("ellipsis");
  });

  beforeEach(() => {
    window.localStorage.clear();
    pathname = "/";
  });

  test("the account button's name is what it shows: the name and the email (WCAG 2.5.3, axe)", () => {
    render(<AppShell>x</AppShell>);
    const button = document.querySelector(".sidebar-account")!;
    expect(button.getAttribute("aria-label")).toBeNull();
    expect(screen.getByRole("button", { name: /^Asha Recruiter\s*asha@/ })).toBe(button);
  });

  test("collapsed, the account button is still named, with no label differing from what shows", () => {
    pathname = "/goals/g1"; // a role page starts collapsed
    render(<AppShell>x</AppShell>);
    const button = document.querySelector(".sidebar-account")!;
    expect(button.getAttribute("aria-label")).toBeNull();
    expect(screen.getByRole("button", { name: "Account: Asha Recruiter" })).toBe(button);
  });

  test("the sidebar and the phone header say Recruiter AI (D49)", () => {
    render(<AppShell>x</AppShell>);
    const homes = screen.getAllByRole("link", { name: "Recruiter AI home" });
    expect(homes).toHaveLength(2); // the sidebar and the phone header
    for (const home of homes) expect(home.textContent).toBe("Recruiter AI");
  });

  test("expanded by default; a role page starts collapsed", () => {
    const { unmount } = render(<AppShell>x</AppShell>);
    expect(sidebar()).not.toHaveClass("collapsed");
    unmount();
    pathname = "/goals/123";
    render(<AppShell>x</AppShell>);
    expect(sidebar()).toHaveClass("collapsed");
  });

  test("the recruiter's choice is remembered across pages", () => {
    pathname = "/goals/123";
    const { unmount } = render(<AppShell>x</AppShell>);
    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(sidebar()).not.toHaveClass("collapsed");
    expect(window.localStorage.getItem("recruiter_ai.sidebar")).toBe("expanded");
    unmount();
    render(<AppShell>x</AppShell>); // another Search Room visit
    expect(sidebar()).not.toHaveClass("collapsed");
  });

  test("collapsed items keep an accessible name and a visible label", () => {
    window.localStorage.setItem("recruiter_ai.sidebar", "collapsed");
    render(<AppShell>x</AppShell>);
    const link = within(sidebar()).getByRole("link", { name: "People" });
    expect(link).toHaveAttribute("data-tip", "People");
  });

  test("works when storage is unavailable", () => {
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    render(<AppShell>x</AppShell>);
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(sidebar()).toHaveClass("collapsed");
    get.mockRestore();
    set.mockRestore();
  });
});

describe("recent roles in the sidebar", () => {
  const goal = (id: string, title: string, status: string, updated_at: string) => ({ id, title, status, updated_at }) as unknown as api.HiringGoalOut;
  const GOALS = [
    goal("g1", "Product Designer", "published", "2026-12-20T10:00:00Z"),
    goal("g2", "Data Engineer", "job_drafted", "2026-12-22T10:00:00Z"),
    goal("g3", "Old role", "closed", "2026-12-23T10:00:00Z"),
  ];
  beforeEach(() => {
    window.localStorage.clear();
    vi.spyOn(api, "listHiringGoals").mockResolvedValue(GOALS);
  });
  afterEach(() => vi.restoreAllMocks());

  test("lists open roles, last changed first, and says which are drafts", async () => {
    pathname = "/";
    render(<AppShell>x</AppShell>);
    const nav = await screen.findByRole("navigation", { name: "Recent roles" });
    await waitFor(() => expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Data EngineerDraft", "Product Designer"]));
    expect(within(nav).getByRole("link", { name: /Data Engineer/ })).toHaveAttribute("href", "/goals/new?id=g2");
  });

  test("a role that has just gone live is not left as a draft", async () => {
    pathname = "/goals/new";
    render(<AppShell>x</AppShell>);
    const nav = await screen.findByRole("navigation", { name: "Recent roles" });
    await waitFor(() => expect(within(nav).getByText("Draft")).toBeInTheDocument());
    const goals = await api.listHiringGoals();
    vi.mocked(api.listHiringGoals).mockResolvedValue(goals.map((g) => ({ ...g, status: "published" as const })));
    act(() => announceRolesChanged());
    await waitFor(() => expect(within(nav).queryByText("Draft")).toBeNull());
  });

  test("on a listed role, only that row is lit; collapsed, Roles is", async () => {
    pathname = "/goals/g1";
    window.localStorage.setItem("recruiter_ai.sidebar", "expanded");
    const { unmount } = render(<AppShell>x</AppShell>);
    const lit = () => [...sidebar().querySelectorAll('[aria-current="page"]')].map((e) => e.getAttribute("aria-label") || e.textContent);
    await waitFor(() => expect(lit()).toEqual(["Product Designer"]));
    unmount();
    window.localStorage.setItem("recruiter_ai.sidebar", "collapsed");
    render(<AppShell>x</AppShell>);
    expect(lit()).toEqual(["Roles"]);
    await waitFor(() => expect(api.listHiringGoals).toHaveBeenCalledTimes(2));
  });

  test("the rail still works when the list can't load", async () => {
    pathname = "/";
    vi.mocked(api.listHiringGoals).mockRejectedValue(new Error("down"));
    render(<AppShell>x</AppShell>);
    await waitFor(() => expect(api.listHiringGoals).toHaveBeenCalled());
    expect(within(sidebar()).getByRole("link", { name: "People" })).toBeInTheDocument();
  });
});
