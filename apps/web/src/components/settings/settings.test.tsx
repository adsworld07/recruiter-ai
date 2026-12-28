/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { expect, test, describe, vi, beforeEach } from "vitest";
import SettingsView from "./settings-view";
import * as api from "@/lib/api";
import { ToastProvider } from "@/components/ui/toast";

// Mock next/navigation
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
  }),
  usePathname: () => "/settings",
}));

// Mock auth context
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({
    user: {
      user_id: "u123",
      email: "recruiter@example.com",
      name: "Alice Recruiter",
      role: "recruiter",
      organization_id: "org123",
    },
    loading: false,
    refresh: vi.fn(),
    logout: vi.fn(),
  }),
}));

// Mock api methods
// D31: Settings → Integrations also shows Greenhouse.
vi.mock("@/lib/sourcing-api", () => ({
  getGreenhouse: vi.fn().mockResolvedValue({
    connected: false, client_id_hint: null, connected_at: null, last_used_at: null, last_error: null, can_manage: false,
  }),
  connectGreenhouse: vi.fn(),
  disconnectGreenhouse: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  getProfile: vi.fn(),
  updateProfile: vi.fn(),
  getOrganization: vi.fn(),
  updateOrganization: vi.fn(),
  getNotificationPreferences: vi.fn(),
  updateNotificationPreferences: vi.fn(),
  getUiPreferences: vi.fn(),
  updateUiPreferences: vi.fn(),
  getSessionInfo: vi.fn(),
  changePassword: vi.fn(),
  getIntegrationsCatalog: vi.fn(),
  getJobFeed: vi.fn(async () => ({ enabled: false, feed_url: null, linkedin_company_id: null, published_jobs: 0 })),
  updateJobFeed: vi.fn(),
  listInvitations: vi.fn(),
  createInvitation: vi.fn(),
  revokeInvitation: vi.fn(),
  changeMemberRole: vi.fn(),
  removeMember: vi.fn(),
}));

describe("Settings Component Suite", () => {
  beforeEach(() => {
    vi.clearAllMocks();

    vi.mocked(api.getProfile).mockResolvedValue({
      id: "u123",
      email: "recruiter@example.com",
      name: "Alice Recruiter",
      role: "recruiter",
      organization_id: "org123",
      created_at: "2026-10-25T10:00:00Z",
    });

    vi.mocked(api.getOrganization).mockResolvedValue({
      id: "org-1234-5678",
      name: "Acme Recruiting Co",
      created_at: "2026-10-20T09:00:00Z",
      current_user_role: "recruiter",
      members: [
        {
          user_id: "u123",
          name: "Alice Recruiter",
          email: "recruiter@example.com",
          role: "recruiter",
          joined_at: "2026-10-25T10:00:00Z",
        },
      ],
    });

    vi.mocked(api.getNotificationPreferences).mockResolvedValue({
      email_candidate_applied: true,
      email_promising_candidate: true,
      email_attention_required: true,
      email_weekly_summary: false,
    });

    vi.mocked(api.getUiPreferences).mockResolvedValue({
      theme: "system",
      default_landing_page: "/hiring",
      candidate_display_mode: "comfortable",
      evidence_auto_expand: true,
    });

    vi.mocked(api.getSessionInfo).mockResolvedValue({
      session_id: "sess-123",
      created_at: "2026-10-28T12:00:00Z",
      expires_at: "2026-11-28T12:00:00Z",
      auth_type: "HttpOnly Secure Session Cookie",
      is_current: true,
    });

    vi.mocked(api.getIntegrationsCatalog).mockResolvedValue({
      active_intake_channels: [
        {
          channel: "Public Application Portal",
          status: "active",
          description: "Live web application link",
        },
      ],
      ats_providers: [
        {
          id: "ashby",
          name: "Ashby",
          status: "planned",
          status_label: "Planned (Phase 2)",
          category: "Applicant Tracking System",
          description: "Sync requisitions and applicants",
          capabilities: ["Job sync", "Candidate import"],
          connected: false,
          last_sync: null,
        },
      ],
    });
  });

  function renderSettings() {
    return render(
      <ToastProvider>
        <SettingsView />
      </ToastProvider>
    );
  }

  test("renders settings navigation tabs and defaults to Profile", async () => {
    renderSettings();

    expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Profile/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Workspace$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Notifications/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Integrations/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Security/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Preferences/i })).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Profile" })).toBeInTheDocument();
      expect(screen.getByDisplayValue("Alice Recruiter")).toBeInTheDocument();
      expect(screen.getByDisplayValue("recruiter@example.com")).toBeInTheDocument();
    });
  });

  test("edits and submits updated profile name", async () => {
    vi.mocked(api.updateProfile).mockResolvedValue({
      id: "u123",
      email: "recruiter@example.com",
      name: "Alice Senior Recruiter",
      role: "recruiter",
      organization_id: "org123",
      created_at: "2026-10-25T10:00:00Z",
    });

    renderSettings();

    await waitFor(() => {
      expect(screen.getByDisplayValue("Alice Recruiter")).toBeInTheDocument();
    });

    const nameInput = screen.getByLabelText(/^Name/i);
    fireEvent.change(nameInput, { target: { value: "Alice Senior Recruiter" } });

    const saveBtn = screen.getByRole("button", { name: /^Save$/i });
    expect(saveBtn).not.toBeDisabled();
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(api.updateProfile).toHaveBeenCalledWith({ name: "Alice Senior Recruiter" });
    });
  });

  test("navigates to Organization tab and displays team members", async () => {
    renderSettings();

    const orgTabBtn = screen.getByRole("button", { name: /^Workspace$/i });
    fireEvent.click(orgTabBtn);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Workspace" })).toBeInTheDocument();
      expect(screen.getByDisplayValue("Acme Recruiting Co")).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Team" })).toBeInTheDocument();
      expect(screen.getByText("Alice Recruiter")).toBeInTheDocument();
    });
  });

  test("recruiters see the team but cannot invite, change roles or rename (G-16)", async () => {
    renderSettings();
    fireEvent.click(screen.getByRole("button", { name: /^Workspace$/i }));
    await waitFor(() => expect(screen.getByText("Alice Recruiter")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /Invite/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Role for/i)).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Acme Recruiting Co")).toBeDisabled();
    expect(api.listInvitations).not.toHaveBeenCalled();
  });

  test("admins invite by link, shown once, and can revoke (G-16)", async () => {
    vi.mocked(api.getOrganization).mockResolvedValue({
      id: "org-1234-5678",
      name: "Acme Recruiting Co",
      created_at: "2026-10-20T09:00:00Z",
      current_user_role: "admin",
      members: [
        { user_id: "u123", name: "Alice Admin", email: "admin@example.com", role: "admin", joined_at: "2026-10-25T10:00:00Z" },
      ],
    });
    vi.mocked(api.listInvitations).mockResolvedValue([]);
    vi.mocked(api.createInvitation).mockResolvedValue({
      id: "inv1",
      email: "mate@example.com",
      role: "recruiter",
      created_at: "2026-12-04T10:00:00Z",
      expires_at: "2026-12-11T10:00:00Z",
      expired: false,
      invite_url: "https://app.example.com/invite/tok123",
    });

    renderSettings();
    fireEvent.click(screen.getByRole("button", { name: /^Workspace$/i }));
    const email = await screen.findByLabelText("Teammate email");
    fireEvent.change(email, { target: { value: "mate@example.com" } });
    vi.mocked(api.listInvitations).mockResolvedValue([
      { id: "inv1", email: "mate@example.com", role: "recruiter", created_at: "2026-12-04T10:00:00Z", expires_at: "2026-12-11T10:00:00Z", expired: false },
    ]);
    fireEvent.click(screen.getByRole("button", { name: /Invite/i }));

    await waitFor(() => expect(screen.getByText("https://app.example.com/invite/tok123")).toBeInTheDocument());
    expect(api.createInvitation).toHaveBeenCalledWith({ email: "mate@example.com", role: "recruiter" });
    expect(screen.getByText(/not shown again/i)).toBeInTheDocument();
    expect(screen.getByText("Pending invitations")).toBeInTheDocument();

    vi.mocked(api.revokeInvitation).mockResolvedValue({ id: "inv1", status: "revoked" });
    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(api.revokeInvitation).toHaveBeenCalledWith("inv1"));
  });

  test("navigates to Notifications tab and toggles preference", async () => {
    vi.mocked(api.updateNotificationPreferences).mockResolvedValue({
      email_candidate_applied: false,
      email_promising_candidate: true,
      email_attention_required: true,
      email_weekly_summary: false,
    });

    renderSettings();

    const notifTabBtn = screen.getByRole("button", { name: /Notifications/i });
    fireEvent.click(notifTabBtn);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Email" })).toBeInTheDocument();
      expect(screen.getByText("New applications")).toBeInTheDocument();
    });

    const switches = screen.getAllByRole("switch");
    expect(switches[0]).toHaveAttribute("aria-checked", "true");

    fireEvent.click(switches[0]);
    expect(switches[0]).toHaveAttribute("aria-checked", "false");

    const saveBtn = screen.getByRole("button", { name: /^Save$/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(api.updateNotificationPreferences).toHaveBeenCalledWith({
        email_candidate_applied: false,
        email_promising_candidate: true,
        email_attention_required: true,
        email_weekly_summary: false,
      });
    });
  });

  test("navigates to Integrations tab and displays active channels and ATS providers", async () => {
    renderSettings();

    const intTabBtn = screen.getByRole("button", { name: /Integrations/i });
    fireEvent.click(intTabBtn);

    await waitFor(() => {
      expect(screen.getByText("Always on")).toBeInTheDocument();
      expect(screen.getByText("Job pages")).toBeInTheDocument();
      expect(screen.getByText("Other applicant tracking systems")).toBeInTheDocument();
      // Not-yet-connected systems are named honestly, with the route that works today.
      expect(screen.getByText(/Ashby .*connected directly yet/)).toBeInTheDocument();
      expect(screen.queryByText("Planned (Phase 2)")).not.toBeInTheDocument();
      // D31: Greenhouse is a real connection now, with its own panel.
      expect(screen.getByRole("heading", { name: /Greenhouse/ })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: /Chrome extension/ })).toBeInTheDocument();
    });
  });

  test("navigates to Security tab and validates password mismatch", async () => {
    renderSettings();

    const secTabBtn = screen.getByRole("button", { name: /Security/i });
    fireEvent.click(secTabBtn);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Password" })).toBeInTheDocument();
      expect(screen.getByText(/signed in until/)).toBeInTheDocument();
    });

    const currentPw = screen.getByLabelText(/Current password/i);
    const newPw = screen.getByLabelText(/^New password/i);
    const confirmPw = screen.getByLabelText(/Confirm new password/i);

    fireEvent.change(currentPw, { target: { value: "oldpassword123" } });
    fireEvent.change(newPw, { target: { value: "short" } });
    fireEvent.change(confirmPw, { target: { value: "different123" } });

    const submitBtn = screen.getByRole("button", { name: /Update password/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/New password must be at least 8 characters long/i)).toBeInTheDocument();
      expect(api.changePassword).not.toHaveBeenCalled();
    });
  });

  test("navigates to Preferences tab and updates landing page", async () => {
    vi.mocked(api.updateUiPreferences).mockResolvedValue({
      theme: "dark",
      default_landing_page: "/candidates",
      candidate_display_mode: "compact",
      evidence_auto_expand: true,
    });

    renderSettings();

    const prefTabBtn = screen.getByRole("button", { name: /Preferences/i });
    fireEvent.click(prefTabBtn);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Preferences" })).toBeInTheDocument();
    });

    const landingSelect = screen.getByLabelText(/Start page/i);
    fireEvent.change(landingSelect, { target: { value: "/candidates" } });

    const saveBtn = screen.getByRole("button", { name: /^Save$/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(api.updateUiPreferences).toHaveBeenCalled();
    });
    // Only controls that change something are offered.
    expect(screen.queryByLabelText(/Color Theme/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Density/i)).not.toBeInTheDocument();
  });
});
