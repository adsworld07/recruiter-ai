/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { JobFeedPanel } from "./job-feed-panel";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ getJobFeed: vi.fn(), updateJobFeed: vi.fn() }));
vi.mock("@/components/ui/toast", () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn(async () => true) }));

describe("JobFeedPanel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lets an admin turn the feed on and shows the URL to send to LinkedIn", async () => {
    vi.mocked(api.getJobFeed).mockResolvedValue({ enabled: false, feed_url: null, linkedin_company_id: null, published_jobs: 2 });
    vi.mocked(api.updateJobFeed).mockResolvedValue({
      enabled: true, feed_url: "https://app.example/v1/public/job-feeds/tok.xml", linkedin_company_id: "123", published_jobs: 2,
    });
    render(<JobFeedPanel isAdmin />);
    expect(await screen.findByText(/2 open roles would be listed/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/LinkedIn company page ID/), { target: { value: "12a3" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    await waitFor(() => expect(api.updateJobFeed).toHaveBeenCalledWith({ enabled: true, linkedin_company_id: "123" }));
    expect(await screen.findByText("https://app.example/v1/public/job-feeds/tok.xml")).toBeInTheDocument();
  });

  it("is read-only for recruiters", async () => {
    vi.mocked(api.getJobFeed).mockResolvedValue({ enabled: true, feed_url: "https://x/feed.xml", linkedin_company_id: null, published_jobs: 1 });
    render(<JobFeedPanel isAdmin={false} />);
    expect(await screen.findByText("Only a workspace admin can change this.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
  });
});
