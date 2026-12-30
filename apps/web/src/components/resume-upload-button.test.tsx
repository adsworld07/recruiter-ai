/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { ResumeUploadButton } from "./resume-upload-button";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ uploadResume: vi.fn() }));

describe("ResumeUploadButton", () => {
  it("uploads the chosen file and says the assistant is reading it", async () => {
    vi.mocked(api.uploadResume).mockResolvedValue({ application_id: "a1", processing_job_id: "j1", status: "queued" });
    const onUploaded = vi.fn();
    render(<ResumeUploadButton applicationId="a1" onUploaded={onUploaded} />);
    const file = new File(["%PDF"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Upload resume"), { target: { files: [file] } });
    await waitFor(() => expect(api.uploadResume).toHaveBeenCalledWith("a1", file));
    expect(await screen.findByRole("status")).toHaveTextContent("Uploaded. I'm reading it now.");
    expect(onUploaded).toHaveBeenCalled();
  });

  it("says when this is the file they already have", async () => {
    vi.mocked(api.uploadResume).mockResolvedValue({ application_id: "a1", processing_job_id: "j1", status: "completed", already_here: true });
    render(<ResumeUploadButton applicationId="a1" onUploaded={() => {}} />);
    fireEvent.change(screen.getByLabelText("Upload resume"), { target: { files: [new File(["x"], "cv.pdf")] } });
    expect(await screen.findByRole("status")).toHaveTextContent("This is the same file as before, so nothing changed.");
  });

  it("shows why an upload was refused", async () => {
    vi.mocked(api.uploadResume).mockRejectedValue(new Error("Resume must be 10 MB or smaller."));
    render(<ResumeUploadButton applicationId="a1" onUploaded={() => {}} />);
    fireEvent.change(screen.getByLabelText("Upload resume"), { target: { files: [new File(["x"], "big.pdf")] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Resume must be 10 MB or smaller.");
  });
});
