/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import CalendarSection from "./calendar-section";
import * as api from "@/lib/api";
import { ToastProvider } from "@/components/ui/toast";

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));

vi.mock("@/lib/api", () => ({
  getCalendarStatus: vi.fn(),
  startCalendarConnect: vi.fn(),
  updateCalendarConnection: vi.fn(),
  disconnectCalendar: vi.fn(),
}));

const base: api.CalendarStatusOut = {
  providers: [{ id: "google", label: "Google Calendar" }, { id: "microsoft", label: "Microsoft Outlook" }],
  setup_needed: false,
  connection: null,
  members: [{ user_id: "u1", name: "Rina", email: "rina@example.com", calendar: null }],
};

const connection: api.CalendarConnectionOut = {
  provider: "google", provider_label: "Google Calendar", account_email: "rina@example.com", status: "active",
  status_detail: null, timezone: "Asia/Kolkata", working_hours: { days: [0, 1, 2, 3, 4], start: "09:00", end: "18:00" },
  connected_at: null,
};

const renderIt = () => render(<ToastProvider><CalendarSection /></ToastProvider>);

describe("Settings → Calendar", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    search = new URLSearchParams();
  });

  it("explains plainly when no provider is set up, with no connect button", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue({ ...base, providers: [], setup_needed: true });
    renderIt();
    expect(await screen.findByText(/isn't set up for this workspace yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Connect/ })).not.toBeInTheDocument();
  });

  it("starts connecting with the browser's time zone and goes to the provider", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue(base);
    vi.mocked(api.startCalendarConnect).mockResolvedValue({ authorize_url: "https://accounts.example.com/auth" });
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign }, writable: true });
    renderIt();
    fireEvent.click(await screen.findByRole("button", { name: "Connect Google Calendar" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://accounts.example.com/auth"));
    expect(api.startCalendarConnect).toHaveBeenCalledWith("google", expect.any(String));
    expect(screen.getByRole("button", { name: "Connect Microsoft Outlook" })).toBeInTheDocument();
  });

  it("shows the connected account, and saves working hours", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue({ ...base, connection });
    vi.mocked(api.updateCalendarConnection).mockResolvedValue({ ...connection, working_hours: { days: [0, 1, 2, 3], start: "09:00", end: "18:00" } });
    renderIt();
    expect(await screen.findByText("rina@example.com")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fri" }));
    fireEvent.click(screen.getByRole("button", { name: "Save working hours" }));
    await waitFor(() =>
      expect(api.updateCalendarConnection).toHaveBeenCalledWith({
        timezone: "Asia/Kolkata", working_hours: { days: [0, 1, 2, 3], start: "09:00", end: "18:00" },
      }),
    );
  });

  it("a broken connection offers reconnecting", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue({ ...base, connection: { ...connection, status: "needs_reconnect" } });
    renderIt();
    expect(await screen.findByText("Needs reconnecting")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reconnect Google Calendar" })).toBeInTheDocument();
  });

  it("reports the outcome the provider sent back", async () => {
    search = new URLSearchParams("tab=calendar&calendar=error&detail=The+connection+request+expired.");
    vi.mocked(api.getCalendarStatus).mockResolvedValue(base);
    renderIt();
    expect(await screen.findByRole("alert")).toHaveTextContent("The connection request expired.");
  });
});
