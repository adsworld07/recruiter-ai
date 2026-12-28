/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import * as sapi from "@/lib/sourcing-api";
import OutsideFeedbackPage from "./f/[token]/page";
import { PostingPanel } from "@/components/hiring-workspace/posting-panel";
import { PublicJobView } from "@/components/public-job-view";

vi.mock("@/lib/sourcing-api", () => ({
  getPublicFeedback: vi.fn(),
  submitPublicFeedback: vi.fn(),
  getDistribution: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ token: "tok-1" }), useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock("@/components/brand-mark", () => ({ BrandMark: () => null, PoweredBy: () => null, Wordmark: () => null, PRODUCT_NAME: "Recruiter AI" }));

const view: sapi.PublicFeedbackView = {
  status: "open",
  message: null,
  organization_name: "Acme",
  role_title: "Data Engineer",
  candidate_name: "Priya Shah",
  reviewer_name: "Ravi",
  interview_type: "Technical",
  interview_date: "2026-12-10",
  requirements: [{ id: "r1", name: "Spark", importance: "must_have" }],
  rating_labels: { "1": "Not shown", "2": "Partly", "3": "Shown" },
};

describe("outside interviewer feedback page (/f/[token])", () => {
  beforeEach(() => vi.clearAllMocks());

  it("162: greets them by first name, before and after the interview, as the emails do", async () => {
    for (const stage of ["before", "after"]) {
      vi.mocked(sapi.getPublicFeedback).mockResolvedValue({ ...view, reviewer_name: "Karan Shah", stage } as sapi.PublicFeedbackView);
      const { unmount } = render(<OutsideFeedbackPage />);
      expect(await screen.findByText(/Hi Karan[.:]/)).toBeInTheDocument();
      unmount();
    }
  });

  it("needs a recommendation and some content before it sends, then thanks them", async () => {
    vi.mocked(sapi.getPublicFeedback).mockResolvedValue(view);
    vi.mocked(sapi.submitPublicFeedback).mockResolvedValue({ message: "Sent to the hiring team." });
    render(<OutsideFeedbackPage />);
    expect(await screen.findByText(/Your feedback on Priya Shah/)).toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Send feedback" });
    expect(send).toBeDisabled();

    fireEvent.click(screen.getByRole("radio", { name: "Recommend" }));
    expect(send).toBeDisabled(); // a recommendation alone is not feedback
    fireEvent.click(screen.getByRole("radio", { name: "Shown" }));
    expect(send).toBeEnabled();
    fireEvent.click(send);

    await waitFor(() => expect(sapi.submitPublicFeedback).toHaveBeenCalledTimes(1));
    const [token, body] = vi.mocked(sapi.submitPublicFeedback).mock.calls[0];
    expect(token).toBe("tok-1");
    expect(body.recommendation).toBe("recommend");
    expect(body.ratings).toEqual([{ requirement_id: "r1", name: "Spark", rating: 3, note: "" }]);
    expect(await screen.findByText("Thank you")).toBeInTheDocument();
  });

  it("a used or cancelled link says so and offers no form", async () => {
    vi.mocked(sapi.getPublicFeedback).mockResolvedValue({
      ...view,
      status: "submitted",
      candidate_name: null,
      message: "This feedback has already been sent.",
    });
    render(<OutsideFeedbackPage />);
    expect(await screen.findByText("This feedback has already been sent.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send feedback" })).not.toBeInTheDocument();
  });

  it("an unknown link explains itself", async () => {
    vi.mocked(sapi.getPublicFeedback).mockRejectedValue(new Error("This link is not valid."));
    render(<OutsideFeedbackPage />);
    expect(await screen.findByText(/feedback link isn.t available/)).toBeInTheDocument();
  });
});

const distribution: sapi.DistributionOut = {
  status: "published",
  published: true,
  sources: [
    { key: "public_application:linkedin", label: "Applied · LinkedIn", count: 4 },
    { key: "greenhouse_import:", label: "Greenhouse", count: 2 },
  ],
  total: 6,
  feeds: { enabled: false, linkedin_feed_url: null, indeed_feed_url: null, linkedin_company_id: null, can_manage: true },
  links: {
    direct: "https://app.example/jobs/x",
    linkedin: "https://app.example/jobs/x?src=linkedin",
    naukri: "https://app.example/jobs/x?src=naukri",
    referral: "https://app.example/jobs/x?src=referral",
    careers: "https://app.example/jobs/x?src=careers",
    linkedin_share: "https://www.linkedin.com/sharing/share-offsite/?url=x",
    whatsapp_share: "https://wa.me/?text=x",
    email_share: "mailto:?subject=x",
  },
  naukri_text: "Data Engineer at Acme. Apply: https://app.example/jobs/x?src=naukri",
  drafts: {
    linkedin_post: "We're hiring: Data Engineer at Acme\nApply here: https://app.example/jobs/x?src=linkedin",
    whatsapp: "*We're hiring: Data Engineer at Acme*\nApply: https://app.example/jobs/x?src=whatsapp",
    email_subject: "We're hiring: Data Engineer at Acme",
    email_body: "Hi,\n\nWe're hiring a Data Engineer at Acme.\nApply here: https://app.example/jobs/x?src=email",
    linkedin_job_title: "Data Engineer",
    linkedin_job_description: "Build pipelines.\n\nApply here: https://app.example/jobs/x?src=linkedin",
  },
  google: { structured_data: true, valid_through: "2027-02-12", rich_results_test_url: "https://search.google.com/test/rich-results?url=x" },
};

describe("Where this job is posted", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows where candidates came from and one action per channel", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue(distribution);
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    expect(await screen.findByText(/6 candidates so far: 4 applied via LinkedIn, 2 from Greenhouse/)).toBeInTheDocument();
    // LinkedIn's composer opens with the drafted post, not empty.
    const li = new URL(screen.getByRole("link", { name: "Post on LinkedIn" }).getAttribute("href")!);
    expect(li.origin + li.pathname).toBe("https://www.linkedin.com/feed/");
    expect(li.searchParams.get("text")).toBe(distribution.drafts!.linkedin_post);
    expect(screen.getByRole("link", { name: "Check with Google" })).toBeInTheDocument();
    // The recruiter can see the page candidates see, without copying the link first.
    expect(screen.getByRole("link", { name: "Open the page" })).toHaveAttribute("href", "https://app.example/jobs/x");
    // The feed is off: the admin is sent to turn it on, not shown a dead URL.
    expect(screen.getByRole("link", { name: "Turn on feed" })).toHaveAttribute("href", "/settings?tab=integrations");
    fireEvent.click(screen.getByRole("button", { name: "Show text" }));
    expect(screen.getByText(/Apply: https:\/\/app.example\/jobs\/x\?src=naukri/)).toBeInTheDocument();
  });

  it("WhatsApp and email open with the drafted message, and edits are what gets sent", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue(distribution);
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    const wa = new URL((await screen.findByRole("link", { name: "WhatsApp" })).getAttribute("href")!);
    expect(wa.host).toBe("api.whatsapp.com");
    expect(wa.searchParams.get("text")).toBe(distribution.drafts!.whatsapp);
    const mail = screen.getByRole("link", { name: "Email" }).getAttribute("href")!;
    expect(decodeURIComponent(mail)).toContain("subject=We're hiring: Data Engineer at Acme");
    expect(decodeURIComponent(mail)).toContain("We're hiring a Data Engineer at Acme.");

    fireEvent.click(screen.getByRole("button", { name: "Edit messages" }));
    fireEvent.change(screen.getByLabelText(/WhatsApp message/), { target: { value: "Edited by me https://app.example/jobs/x?src=whatsapp" } });
    expect(new URL(screen.getByRole("link", { name: "WhatsApp" }).getAttribute("href")!).searchParams.get("text")).toBe(
      "Edited by me https://app.example/jobs/x?src=whatsapp",
    );
    fireEvent.click(screen.getByRole("button", { name: "Undo my edits" }));
    expect(new URL(screen.getByRole("link", { name: "WhatsApp" }).getAttribute("href")!).searchParams.get("text")).toBe(distribution.drafts!.whatsapp);

    fireEvent.click(screen.getByRole("button", { name: "Edit post" }));
    fireEvent.change(screen.getByLabelText(/Your LinkedIn post/), { target: { value: "My own words" } });
    expect(new URL(screen.getByRole("link", { name: "Post on LinkedIn" }).getAttribute("href")!).searchParams.get("text")).toBe("My own words");
  });

  it("LinkedIn Jobs: a free job post with paste-ready text ending in the apply link", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue(distribution);
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    expect(await screen.findByRole("link", { name: "Post a free job" })).toHaveAttribute("href", "https://www.linkedin.com/talent/post-a-job");
    fireEvent.click(screen.getByRole("button", { name: "Show job text" }));
    expect(screen.getByLabelText("Job description for LinkedIn")).toHaveValue(distribution.drafts!.linkedin_job_description);
  });

  it("an unpublished job asks to be published first and lists no channels", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue({ ...distribution, status: "draft", published: false, links: null, total: 0, sources: [] });
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    expect(await screen.findByText(/Publish the job to share it/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Post on LinkedIn" })).not.toBeInTheDocument();
  });

  it("a closed job says so, offers nothing to share, and still counts where candidates came from", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue({ ...distribution, status: "closed", published: false, links: null, naukri_text: null, google: null });
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    expect(await screen.findByText(/Closed\. The job page, feeds and Google listing no longer take applicants/)).toBeInTheDocument();
    expect(screen.queryByText(/Publish the job/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Post on LinkedIn" })).not.toBeInTheDocument();
    expect(screen.getByText("Where candidates came from")).toBeInTheDocument();
  });

  it("Share this role opens the panel and drops the flag from the address", async () => {
    vi.mocked(sapi.getDistribution).mockResolvedValue(distribution);
    window.history.pushState({}, "", "/goals/g1?tab=candidates&share=1");
    render(<PostingPanel hiringGoalId="g1" />);
    expect(await screen.findByRole("link", { name: "Post on LinkedIn" })).toBeInTheDocument();
    await waitFor(() => expect(window.location.search).toBe("?tab=candidates"));
    window.history.pushState({}, "", "/");
  });

  it("keeps its place while it loads, so the list below doesn't jump", async () => {
    vi.mocked(sapi.getDistribution).mockReturnValue(new Promise(() => {}));
    render(<PostingPanel hiringGoalId="g1" />);
    const panel = screen.getByRole("region", { name: "Where this job is posted" });
    expect(panel).toHaveAttribute("aria-busy", "true");
    expect(panel).toHaveTextContent("Checking…");
  });

  it("a panel that fails to load says so and can try again", async () => {
    vi.mocked(sapi.getDistribution).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(distribution);
    render(<PostingPanel hiringGoalId="g1" defaultOpen />);
    expect(await screen.findByText(/couldn.t load/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Post on LinkedIn" })).toBeInTheDocument();
  });
});

describe("the job page a shared link opens", () => {
  it("names who is hiring above the role", () => {
    render(
      <PublicJobView
        job={{ public_title: "Data Engineer", public_description: "Build pipelines.", location: null, work_mode: null, employment_type: null, organization_name: "Acme" }}
      />,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Data Engineer" })).toBeInTheDocument();
    expect(screen.getAllByText("Acme")[0]).toBeInTheDocument();
  });
});

it("where candidates came from follows the list (findings 21 and 120)", async () => {
  vi.mocked(sapi.getDistribution).mockReset().mockResolvedValueOnce(distribution).mockResolvedValue({ ...distribution, total: 7 });
  const { rerender } = render(<PostingPanel hiringGoalId="g1" people={6} />);
  expect(await screen.findByText(/6 candidates so far/)).toBeInTheDocument();
  rerender(<PostingPanel hiringGoalId="g1" people={7} />);
  expect(await screen.findByText(/7 candidates so far/)).toBeInTheDocument();
});
