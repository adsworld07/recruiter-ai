/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import RolePage from "./page";

const goal = {
  id: "g1", title: "Backend Engineer", status: "published", requirements: [{ id: "r1", name: "Java", importance: "must_have" }],
  role: { function_decided: true }, public_job: null,
} as unknown as api.HiringGoalOut;

vi.mock("next/navigation", () => {
  const router = { push: vi.fn(), replace: vi.fn() };
  return { useRouter: () => router, useParams: () => ({ id: "g1" }), useSearchParams: () => new URLSearchParams("tab=candidates"), usePathname: () => "/goals/g1" };
});
vi.mock("@/lib/api", async (real) => ({ ...(await real<typeof api>()), getHiringGoal: vi.fn(), listApplications: vi.fn() }));
vi.mock("@/components/app-shell", () => ({ default: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock("@/components/hiring-workspace/workspace-header", () => ({ WorkspaceHeader: () => null }));
vi.mock("@/components/hiring-workspace/candidates-tab", () => ({ CandidatesTab: () => <p>list</p> }));
vi.mock("@/components/ui/toast", () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock("@/components/search-room-assistant/assistant-panel", () => ({ AssistantPanel: () => null }));
vi.mock("@/components/search-room-assistant/hooks/use-assistant-chat", () => ({ AssistantChatProvider: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("@/components/hiring-workspace/role-signals-banner", () => ({ RoleSignalsBanner: () => null }));
vi.mock("@/components/assistant-since-line", () => ({ AssistantSinceLine: () => null }));
vi.mock("@/lib/use-reading-now", () => ({ useReadingNow: () => null }));
vi.mock("@/hooks/use-candidate-status-polling", () => ({ useCandidateStatusPolling: () => undefined }));
vi.mock("@/components/hiring-workspace/assistant-tab", () => ({ AssistantTab: () => null }));
vi.mock("@/components/hiring-workspace/stale-criteria-banner", () => ({ StaleCriteriaBanner: () => null }));
vi.mock("@/components/hiring-workspace/scorecard-drawer", () => ({
  ScorecardDrawer: ({ onGoalUpdated }: { onGoalUpdated: (g: api.HiringGoalOut) => void }) => <button onClick={() => onGoalUpdated(goal)}>Save what to look for</button>,
}));

// Seen in the last rerun (234): after a must-have was added, "Needs you" went on
// saying "They meet every must-have" of people read before it, until a reload.
it("asks for the people again when what to look for changes", async () => {
  vi.mocked(api.getHiringGoal).mockResolvedValue(goal);
  vi.mocked(api.listApplications).mockResolvedValue([]);
  render(<RolePage />);
  const save = await screen.findByRole("button", { name: "Save what to look for" });
  const before = vi.mocked(api.listApplications).mock.calls.length;
  fireEvent.click(save);
  await waitFor(() => expect(vi.mocked(api.listApplications).mock.calls.length).toBe(before + 1));
});

it("242: coming back to the role asks for the people again", async () => {
  vi.mocked(api.getHiringGoal).mockResolvedValue(goal);
  vi.mocked(api.listApplications).mockResolvedValue([]);
  render(<RolePage />);
  await screen.findByRole("button", { name: "Save what to look for" });
  const before = vi.mocked(api.listApplications).mock.calls.length;
  document.dispatchEvent(new Event("visibilitychange"));
  await waitFor(() => expect(vi.mocked(api.listApplications).mock.calls.length).toBe(before + 1));
});
