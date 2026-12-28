import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { ToastProvider } from "@/components/ui/toast";
import { formatUsd, relativeDays } from "@/lib/platform-api";

let role: "owner" | "operator" | null = "owner";
let tab: string | null = null;
const replace = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin",
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => ({ get: (k: string) => (k === "tab" ? tab : null) }),
}));
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { user_id: "u1", name: "Founder", email: "f@recruiter-ai.example", platform_role: role }, loading: false }),
}));

const overview = {
  as_of: "2026-12-14T10:00:00Z",
  workspaces: { total: 7, active_7d: 4, active_30d: 6, new_30d: 2, suspended: 0 },
  people: { total: 19, new_30d: 5 },
  hiring: { candidates_7d: 120, roles_live: 9 },
  issues: { open: 2, processing_failures_24h: 0 },
  ai: { calls_today: 400, daily_ceiling: 20000, cost_month_usd: 3.21, unpriced_calls_month: 0 },
};
const weeks = Array.from({ length: 12 }, (_, i) => ({
  week_start: `2026-${String(9 + Math.floor(i / 4)).padStart(2, "0")}-0${1 + (i % 4)}`,
  new_workspaces: i % 2, new_people: i, roles_created: 1, candidates_added: 10 * i,
  interviews_scheduled: 0, active_workspaces: i % 5, total_workspaces: 7, total_people: 19,
}));

const fetchMock = vi.fn(async (url: string) => {
  const body = url.includes("/overview") ? overview
    : url.includes("/growth") ? { weeks }
    : url.includes("/issues") ? { counts: { open: 2, in_progress: 0, resolved: 3 }, issues: [] }
    : url.includes("/workspaces") ? [
        { id: "w1", name: "Acme", created_at: "2026-11-01T00:00:00Z", suspended_at: null, suspended_reason: null,
          account_status: "active", account_note: null, members: 3,
          roles: 4, roles_live: 2, candidates: 300, candidates_30d: 80, ai_calls_30d: 900, open_issues: 1,
          last_active_at: new Date().toISOString() },
      ]
    : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
});

async function renderAdmin() {
  const { default: AdminView } = await import("./admin-view");
  return render(<ToastProvider><AdminView /></ToastProvider>);
}

describe("admin dashboard", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockClear();
    replace.mockClear();
    role = "owner";
    tab = null;
  });

  test("owner overview shows the service, including AI cost and open reports", async () => {
    await renderAdmin();
    expect(await screen.findByText("AI cost this month")).toBeInTheDocument();
    expect(screen.getByText("Open reports")).toBeInTheDocument();
    // The reports tab carries the unresolved count.
    await waitFor(() => expect(screen.getByRole("button", { name: /Reports/ })).toHaveTextContent("2"));
  });

  test("operators never see cost", async () => {
    role = "operator";
    const { cost_month_usd: _c, ...ai } = overview.ai;
    fetchMock.mockImplementationOnce(async () => new Response(JSON.stringify({ ...overview, ai }), { status: 200 }));
    await renderAdmin();
    expect(await screen.findByText("Workspaces")).toBeInTheDocument();
    expect(screen.queryByText("AI cost this month")).toBeNull();
  });

  test("tabs are addressable and the workspaces table links to each workspace", async () => {
    tab = "workspaces";
    await renderAdmin();
    const link = await screen.findByRole("link", { name: "Acme" });
    expect(link).toHaveAttribute("href", "/admin/workspaces/w1");
    fireEvent.click(screen.getByRole("button", { name: /Growth/ }));
    expect(replace).toHaveBeenCalledWith("/admin?tab=growth");
  });

  test("charts offer the same numbers as a table", async () => {
    tab = "growth";
    await renderAdmin();
    const toggles = await screen.findAllByRole("button", { name: "Show table" });
    fireEvent.click(toggles[0]);
    expect(screen.getByRole("table", { name: "New workspaces" })).toBeInTheDocument();
  });

  test("customers get a plain not-found page", async () => {
    role = null;
    const { AdminGate } = await import("@/app/admin/admin-gate");
    render(<AdminGate><p>secret</p></AdminGate>);
    expect(screen.getByText("Page not found")).toBeInTheDocument();
    expect(screen.queryByText("secret")).toBeNull();
  });
});

describe("formatting", () => {
  test("small AI costs keep their digits, and nothing recorded is not a zero", () => {
    expect(formatUsd(0.0123)).toBe("$0.0123");
    expect(formatUsd(3.21)).toBe("$3.21");
    expect(formatUsd(null)).toBe("—");
    expect(relativeDays(null)).toBe("never");
  });
});
