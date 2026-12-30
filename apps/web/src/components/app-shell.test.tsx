import { act, render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { readFileSync } from "fs";
import path from "path";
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

const topNav = () => screen.getByRole("navigation", { name: "Main" });
const phoneNav = () => screen.getByRole("navigation", { name: "Main, phone" });
const lit = (nav: HTMLElement) => [...nav.querySelectorAll('[aria-current="page"]')].map((e) => e.textContent);
const css = () => readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

describe("the top bar", () => {
  beforeEach(() => {
    pathname = "/";
  });

  test("the account menu shows the whole email address: it may wrap after the @, never cut off", () => {
    render(<AppShell>x</AppShell>);
    fireEvent.click(screen.getByRole("button", { name: "Account: Asha Recruiter" }));
    const email = document.querySelector(".account-email")!;
    expect(email.textContent).toBe("asha@example.com");
    expect(email.querySelector("wbr")).not.toBeNull();
    expect(css().match(/\.account-email \{[^}]*\}/)![0]).not.toMatch(/ellipsis|nowrap/);
  });

  test("the account button says whose account it is, and whether its menu is open", () => {
    render(<AppShell>x</AppShell>);
    const button = screen.getByRole("button", { name: "Account: Asha Recruiter" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("group", { name: "Account" });
    expect(within(menu).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(within(menu).getByRole("button", { name: "Log out" })).toBeInTheDocument();
  });

  test("the account menu closes on Escape, on a press outside it, and when focus leaves", () => {
    render(<AppShell><button type="button">On the page</button></AppShell>);
    const button = screen.getByRole("button", { name: "Account: Asha Recruiter" });
    const page = screen.getByRole("button", { name: "On the page" });
    for (const leave of [() => fireEvent.keyDown(document, { key: "Escape" }), () => fireEvent.mouseDown(page), () => fireEvent.focusIn(page)]) {
      fireEvent.click(button);
      expect(screen.getByRole("group", { name: "Account" })).toBeInTheDocument();
      leave();
      expect(screen.queryByRole("group", { name: "Account" })).toBeNull();
    }
  });

  test("the brand says Recruiter AI and goes home", () => {
    render(<AppShell>x</AppShell>);
    const home = screen.getByRole("link", { name: "Recruiter AI home" });
    expect(home).toHaveAttribute("href", "/");
    expect(home.textContent).toBe("Recruiter AI");
  });

  test("the place you are in is lit, and only that one, on a computer and on a phone", () => {
    for (const [at, place] of [["/", "Overview"], ["/hiring", "Roles"], ["/goals/123", "Roles"], ["/candidates", "People"], ["/applications/a1", "People"]]) {
      pathname = at;
      const { unmount } = render(<AppShell>x</AppShell>);
      expect(lit(topNav())).toEqual([place]);
      expect(lit(phoneNav())).toEqual([place]);
      unmount();
    }
  });

  test("New role is one press away on every page, and describing one lights no other place", () => {
    pathname = "/goals/new";
    render(<AppShell>x</AppShell>);
    expect(screen.getByRole("link", { name: "New role" })).toHaveAttribute("href", "/goals/new");
    expect(lit(topNav())).toEqual([]);
  });

  test("a phone gets the same places and Settings, each with its name written out", () => {
    render(<AppShell>x</AppShell>);
    expect(within(phoneNav()).getAllByRole("link").map((l) => l.textContent)).toEqual(["Overview", "Roles", "People", "Settings"]);
    expect(css()).toMatch(/@media \(max-width: 900px\) \{\s*\.topnav \{ display: none; \}/);
  });

  test("a keyboard user can skip to the page", () => {
    render(<AppShell>x</AppShell>);
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });
});

describe("recent roles, beside Roles in the top bar", () => {
  const goal = (id: string, title: string, status: string, updated_at: string) => ({ id, title, status, updated_at }) as unknown as api.HiringGoalOut;
  const GOALS = [
    goal("g1", "Product Designer", "published", "2026-12-20T10:00:00Z"),
    goal("g2", "Data Engineer", "job_drafted", "2026-12-22T10:00:00Z"),
    goal("g3", "Old role", "closed", "2026-12-23T10:00:00Z"),
  ];
  beforeEach(() => {
    vi.spyOn(api, "listHiringGoals").mockResolvedValue(GOALS);
  });
  afterEach(() => vi.restoreAllMocks());

  test("lists open roles, last changed first, and says which are drafts", async () => {
    pathname = "/";
    render(<AppShell>x</AppShell>);
    fireEvent.click(await screen.findByRole("button", { name: "Recent roles" }));
    const nav = screen.getByRole("navigation", { name: "Recent roles" });
    await waitFor(() => expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Data EngineerDraft", "Product Designer"]));
    expect(within(nav).getByRole("link", { name: /Data Engineer/ })).toHaveAttribute("href", "/goals/new?id=g2");
  });

  test("a role that has just gone live is not left as a draft", async () => {
    pathname = "/goals/new";
    render(<AppShell>x</AppShell>);
    fireEvent.click(await screen.findByRole("button", { name: "Recent roles" }));
    const nav = screen.getByRole("navigation", { name: "Recent roles" });
    await waitFor(() => expect(within(nav).getByText("Draft")).toBeInTheDocument());
    const goals = await api.listHiringGoals();
    vi.mocked(api.listHiringGoals).mockResolvedValue(goals.map((g) => ({ ...g, status: "published" as const })));
    act(() => announceRolesChanged());
    await waitFor(() => expect(within(nav).queryByText("Draft")).toBeNull());
  });

  test("on a listed role, Roles is lit, and that role in the menu", async () => {
    pathname = "/goals/g1";
    render(<AppShell>x</AppShell>);
    expect(lit(topNav())).toEqual(["Roles"]);
    fireEvent.click(await screen.findByRole("button", { name: "Recent roles" }));
    expect(lit(screen.getByRole("navigation", { name: "Recent roles" }))).toEqual(["Product Designer"]);
  });

  test("choosing a role closes the menu", async () => {
    pathname = "/";
    render(<AppShell>x</AppShell>);
    fireEvent.click(await screen.findByRole("button", { name: "Recent roles" }));
    fireEvent.click(screen.getByRole("link", { name: "Product Designer" }));
    expect(screen.queryByRole("navigation", { name: "Recent roles" })).toBeNull();
  });

  test("the bar still works when the list can't load, with no empty menu", async () => {
    pathname = "/";
    vi.resetModules(); // the last list is kept between pages; start without one
    const freshApi = await import("@/lib/api");
    vi.spyOn(freshApi, "listHiringGoals").mockRejectedValue(new Error("down"));
    const { default: FreshShell } = await import("./app-shell");
    render(<FreshShell>x</FreshShell>);
    await waitFor(() => expect(freshApi.listHiringGoals).toHaveBeenCalled());
    expect(within(topNav()).getByRole("link", { name: "People" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Recent roles" })).toBeNull();
  });
});
