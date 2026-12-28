/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { CsvImportPanel } from "./csv-import-panel";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ previewCandidateCsv: vi.fn(), importCandidateCsv: vi.fn() }));

const PREVIEW: api.CsvPreviewOut = {
  headers: ["Full Name", "E-mail", "Designation"],
  suggested_mapping: { name: "Full Name", email: "E-mail" },
  fields: [
    { key: "name", label: "Name" },
    { key: "email", label: "Email" },
    { key: "current_title", label: "Current title" },
  ],
  sample: [{ "Full Name": "Asha Synthetic", "E-mail": "asha@example.com", Designation: "Engineer" }],
  row_count: 3,
  truncated: false,
  max_rows: 1000,
};

function pick() {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(["x"], "people.csv", { type: "text/csv" })] } });
}

describe("CsvImportPanel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("suggests a mapping, lets the recruiter change it, and reports every row", async () => {
    vi.mocked(api.previewCandidateCsv).mockResolvedValue(PREVIEW);
    vi.mocked(api.importCandidateCsv).mockResolvedValue({
      imported: 2, already_on_role: 0, reading: 2, truncated: false,
      errors: [{ row: 4, reason: "'x' is not a valid email address." }],
    });
    const onImported = vi.fn();
    render(<CsvImportPanel hiringGoalId="g1" onImported={onImported} onDone={() => {}} />);
    pick();
    expect(await screen.findByText("3 rows")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("Full Name");
    fireEvent.change(screen.getByLabelText("Current title"), { target: { value: "Designation" } });
    fireEvent.click(screen.getByRole("button", { name: "Import 3 rows" }));
    await waitFor(() =>
      expect(api.importCandidateCsv).toHaveBeenCalledWith("g1", expect.any(File), {
        name: "Full Name", email: "E-mail", current_title: "Designation",
      }),
    );
    expect(await screen.findByText(/Added 2 people/)).toBeInTheDocument();
    expect(screen.getByText("Row 4: 'x' is not a valid email address.")).toBeInTheDocument();
    expect(onImported).toHaveBeenCalled();
  });

  it("names the columns it won't read, and says what changed for whom", async () => {
    vi.mocked(api.previewCandidateCsv).mockResolvedValue({ ...PREVIEW, headers: [...PREVIEW.headers, "Remarks"] });
    vi.mocked(api.importCandidateCsv).mockResolvedValue({
      imported: 1, already_on_role: 2, reading: 1, truncated: false, errors: [],
      notes: [{ row: 3, reason: "Asha was already on this role. I added what your file says: expected pay 22 LPA." }],
    });
    render(<CsvImportPanel hiringGoalId="g1" onImported={vi.fn()} onDone={() => {}} />);
    pick();
    expect(await screen.findByText("Not read: Designation, Remarks. Match them to a field if you need them.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Current title"), { target: { value: "Designation" } });
    expect(screen.getByText("Not read: Remarks. Match it to a field if you need it.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import 3 rows" }));
    expect(await screen.findByText("Row 3: Asha was already on this role. I added what your file says: expected pay 22 LPA.")).toBeInTheDocument();
    expect(screen.getByText("2 were already on this role. Nobody was added twice.")).toBeInTheDocument();
  });

  it("reads a spreadsheet chosen with the resumes straight away, and imports only on Import", async () => {
    vi.mocked(api.previewCandidateCsv).mockResolvedValue(PREVIEW);
    const file = new File(["x"], "people.csv", { type: "text/csv" });
    render(<CsvImportPanel hiringGoalId="g1" initialFile={file} onImported={() => {}} onDone={() => {}} />);
    expect(await screen.findByText("3 rows")).toBeInTheDocument();
    expect(api.previewCandidateCsv).toHaveBeenCalledTimes(1);
    expect(api.previewCandidateCsv).toHaveBeenCalledWith("g1", file);
    expect(api.importCandidateCsv).not.toHaveBeenCalled();
  });

  it("will not import without a name or email column", async () => {
    vi.mocked(api.previewCandidateCsv).mockResolvedValue({ ...PREVIEW, suggested_mapping: {} });
    render(<CsvImportPanel hiringGoalId="g1" onImported={() => {}} onDone={() => {}} />);
    pick();
    expect(await screen.findByText(/name or email/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import 3 rows" })).toBeDisabled();
  });

  it("shows why a file could not be read", async () => {
    vi.mocked(api.previewCandidateCsv).mockRejectedValue(new Error("The file has no header row."));
    render(<CsvImportPanel hiringGoalId="g1" onImported={() => {}} onDone={() => {}} />);
    pick();
    expect(await screen.findByRole("alert")).toHaveTextContent("The file has no header row.");
  });

  it("the spreadsheet picker can be reached with Tab and is named by its label", () => {
    render(<CsvImportPanel hiringGoalId="g1" onImported={() => {}} onDone={() => {}} />);
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    expect(input.style.display).not.toBe("none");
    input.focus();
    expect(document.activeElement).toBe(input);
    expect(input).toHaveAccessibleName(/Choose a spreadsheet/);
  });
});
