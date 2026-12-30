/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { OriginalResumeViewer } from "./original-resume-viewer";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getApplicationResume: vi.fn(),
  fetchResumeBlob: vi.fn(),
  getResumeDownloadUrl: vi.fn(
    (appId: string) => `/api/v1/applications/${appId}/resume/file?download=true`
  ),
  getResumeFileUrl: vi.fn(
    (appId: string) => `/api/v1/applications/${appId}/resume/file`
  ),
}));

describe("OriginalResumeViewer", () => {
  const originalCreateObjectURL = window.URL.createObjectURL;
  const originalRevokeObjectURL = window.URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    window.URL.createObjectURL = vi.fn(() => "blob:mock-pdf-url");
    window.URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    window.URL.createObjectURL = originalCreateObjectURL;
    window.URL.revokeObjectURL = originalRevokeObjectURL;
  });

  it("renders PDF document preview with toolbar, zoom, and download controls", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true,
      filename: "Asha_Testcase_Resume.pdf",
      mime_type: "application/pdf",
      file_size: 86673,
      content_sha256: "0981b86e...",
      preview_type: "pdf",
    });

    vi.mocked(api.fetchResumeBlob).mockResolvedValue(
      new Blob(["fake pdf"], { type: "application/pdf" })
    );

    render(
      <OriginalResumeViewer
        applicationId="app-1"
        candidateName="Asha Testcase"
        source="manual"
        parsedSummary="Strong candidate evidence"
      />
    );

    // Initial loading indicator
    expect(
      screen.getByText("Loading the resume…")
    ).toBeInTheDocument();

    // After resolution
    await waitFor(() => {
      expect(
        screen.getByText("Asha_Testcase_Resume.pdf")
      ).toBeInTheDocument();
    });

    expect(screen.getByText("PDF")).toBeInTheDocument();
    expect(screen.getByText("84.6 KB")).toBeInTheDocument();
    expect(screen.getByTitle("Candidate's resume")).toBeInTheDocument();
    expect(screen.getByText("Download")).toBeInTheDocument();
    expect(screen.getByTitle("Zoom in")).toBeInTheDocument();
    expect(screen.getByTitle("Zoom out")).toBeInTheDocument();
  });

  it("renders formatted DOCX preview preserving headings and structured HTML", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true,
      filename: "Jane_Dev_Resume.docx",
      mime_type:
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      file_size: 45000,
      preview_type: "docx",
      docx_html: `<div class="docx-rendered-document">
        <h1 class="docx-title">Jane Developer</h1>
        <h1 class="docx-h1">Technical Experience</h1>
        <p class="docx-p"><strong>Principal Systems Architect</strong></p>
      </div>`,
    });

    render(
      <OriginalResumeViewer
        applicationId="app-2"
        candidateName="Jane Developer"
        source="referral"
      />
    );

    await waitFor(() => {
      expect(screen.getByText("Jane_Dev_Resume.docx")).toBeInTheDocument();
    });

    expect(screen.getByText("DOCX")).toBeInTheDocument();
    expect(screen.getByText("Jane Developer")).toBeInTheDocument();
    expect(screen.getByText("Technical Experience")).toBeInTheDocument();
    expect(screen.getByText("Principal Systems Architect")).toBeInTheDocument();
    expect(screen.getByText("Download")).toBeInTheDocument();
  });

  it("renders fallback card for legacy .doc binary files with clear download action", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true,
      filename: "Old_Resume.doc",
      mime_type: "application/msword",
      file_size: 102400,
      preview_type: "unsupported",
    });

    render(
      <OriginalResumeViewer
        applicationId="app-3"
        candidateName="Bob Vance"
        source="upload"
      />
    );

    await waitFor(() => {
      expect(screen.getAllByText("Old_Resume.doc").length).toBeGreaterThanOrEqual(1);
    });

    expect(
      screen.getByText(/Older Word \(\.doc\) files can.t be previewed here/i)
    ).toBeInTheDocument();
    expect(
      screen.getByText("Download original")
    ).toBeInTheDocument();
  });

  it("F2: a .docx that can't be shown is not called an older Word file, and nobody is told to open it in Word", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true, filename: "resume.docx", file_size: 342000, preview_type: "unsupported",
      mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    render(<OriginalResumeViewer applicationId="app-3" candidateName="Bob Vance" source="upload" />);
    expect(await screen.findByText("I couldn't open this file to show it here. Ask for another copy, or upload one.")).toBeInTheDocument();
    expect(screen.queryByText(/Older Word|Legacy|open it in Word/)).toBeNull();
  });

  it("renders clear empty state when candidate has no resume and does NOT substitute parsed summary", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: false,
    });

    render(
      <OriginalResumeViewer
        applicationId="app-4"
        candidateName="No Resume Cand"
        source="direct"
        parsedSummary="This summary should NOT replace the document card"
      />
    );

    await waitFor(() => {
      expect(
        screen.getByText("No resume yet")
      ).toBeInTheDocument();
    });

    // Ensure the parsed summary does NOT replace the document
    expect(
      screen.queryByText("This summary should NOT replace the document card")
    ).not.toBeInTheDocument();
    expect(screen.getByText("Candidate: No Resume Cand")).toBeInTheDocument();
  });

  it("displays error state and allows retry on network failure", async () => {
    vi.mocked(api.getApplicationResume).mockRejectedValueOnce(
      new Error("Network connection error")
    );

    render(
      <OriginalResumeViewer
        applicationId="app-5"
        candidateName="Error Cand"
      />
    );

    await waitFor(() => {
      expect(
        screen.getByText("Couldn't load the resume")
      ).toBeInTheDocument();
    });
    expect(screen.getByText("Network connection error")).toBeInTheDocument();

    const retryBtn = screen.getByRole("button", { name: /retry/i });
    expect(retryBtn).toBeInTheDocument();

    vi.mocked(api.getApplicationResume).mockResolvedValueOnce({
      has_resume: false,
    });
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(
        screen.getByText("No resume yet")
      ).toBeInTheDocument();
    });
  });

  it("allows toggling the assistant summary drawer for cross-referencing without replacing document", async () => {
    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true,
      filename: "Resume.pdf",
      mime_type: "application/pdf",
      file_size: 50000,
      preview_type: "pdf",
    });
    vi.mocked(api.fetchResumeBlob).mockResolvedValue(new Blob(["pdf"]));

    render(
      <OriginalResumeViewer
        applicationId="app-6"
        candidateName="Sam"
        parsedSummary="Verified 4 key competencies."
      />
    );

    await waitFor(() => {
      expect(screen.getByText("Resume.pdf")).toBeInTheDocument();
    });

    const toggleBtn = screen.getByTitle("Show my summary alongside");
    expect(toggleBtn).toBeInTheDocument();
    expect(
      screen.queryByText("My summary of this resume")
    ).not.toBeInTheDocument();

    fireEvent.click(toggleBtn);
    expect(
      screen.getByText("My summary of this resume")
    ).toBeInTheDocument();
    expect(screen.getByText("Verified 4 key competencies.")).toBeInTheDocument();
  });
});
