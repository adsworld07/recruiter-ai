"use client";

/**
 * S4 (D21): add candidates from a spreadsheet. Choose a CSV or Excel file (D31:
 * also Naukri Resdex, LinkedIn Recruiter, Greenhouse and Indeed exports), check which column
 * holds what (the Twin suggests a mapping from the header names), import. Each
 * row stands alone: bad rows come back with their row number and the reason.
 * Nobody is contacted; each person is read from what their row says.
 */

import { useEffect, useId, useRef, useState } from "react";
import { FileSpreadsheet } from "lucide-react";
import * as api from "@/lib/api";
import { BrandLogo } from "@/components/ui/brand-logo";
import { brandForSource } from "@/lib/brands";

const NOT_IN_FILE = "";

export function CsvImportPanel({
  hiringGoalId,
  onImported,
  onDone,
  initialFile = null,
}: {
  hiringGoalId: string;
  onImported: () => Promise<void> | void;
  onDone: () => void;
  /** A spreadsheet already chosen (with the resumes): its columns are read straight away. */
  initialFile?: File | null;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<api.CsvPreviewOut | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<api.CsvImportOut | null>(null);
  const inputId = useId();

  const choose = async (picked: File | null) => {
    setFile(picked);
    setPreview(null);
    setResult(null);
    setError(null);
    if (!picked) return;
    setBusy(true);
    try {
      const p = await api.previewCandidateCsv(hiringGoalId, picked);
      setPreview(p);
      setMapping(p.suggested_mapping);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read the file.");
    } finally {
      setBusy(false);
    }
  };

  const started = useRef(false);
  useEffect(() => {
    if (started.current || !initialFile) return;
    started.current = true;
    void choose(initialFile);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialFile]);

  const hasIdentity = ["name", "first_name", "last_name", "email"].some((k) => mapping[k]);

  const runImport = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.importCandidateCsv(hiringGoalId, file, mapping);
      setResult(res);
      await onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The import failed. Nothing was added.");
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    return (
      <div role="status" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
        <p style={{ margin: 0, fontWeight: 500 }}>
          Added {result.imported} {result.imported === 1 ? "person" : "people"}.{" "}
          {result.reading > 0 && `I'm reading ${result.reading === 1 ? "their profile" : "their profiles"} now.`}
        </p>
        {result.already_on_role > 0 && (
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
            {result.already_on_role} {result.already_on_role === 1 ? "was" : "were"} already on this role. Nobody was added twice.
          </p>
        )}
        {(result.notes ?? []).length > 0 && (
          <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", maxHeight: "160px", overflowY: "auto" }}>
            {result.notes!.map((n) => <li key={n.row}>Row {n.row}: {n.reason}</li>)}
          </ul>
        )}
        {result.truncated && (
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-warning)" }}>
            Only the first {preview?.max_rows ?? 1000} rows were read. Import the rest as a separate file.
          </p>
        )}
        {result.errors.length > 0 && (
          <div>
            <p style={{ margin: "0 0 6px", fontSize: "13px", fontWeight: 500 }}>
              {result.errors.length} {result.errors.length === 1 ? "row was" : "rows were"} not added:
            </p>
            <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", maxHeight: "160px", overflowY: "auto" }}>
              {result.errors.map((e) => (
                <li key={e.row}>
                  Row {e.row}: {e.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="hw-modal-footer" style={{ padding: 0, border: "none", background: "none" }}>
          <button type="button" className="hw-btn-primary" onClick={onDone}>
            Done
          </button>
        </div>
      </div>
    );
  }

  const renderField = (f: api.CsvPreviewOut["fields"][number]) => (
    <label key={f.key} style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" }}>
      <span style={{ fontWeight: 500, color: "var(--color-text-secondary)" }}>{f.label}</span>
      <select
        className="form-input"
        value={mapping[f.key] ?? NOT_IN_FILE}
        onChange={(e) =>
          setMapping((m) => {
            const next = { ...m };
            if (e.target.value === NOT_IN_FILE) delete next[f.key];
            else next[f.key] = e.target.value;
            return next;
          })
        }
      >
        <option value={NOT_IN_FILE}>Not in this file</option>
        {preview?.headers.map((h) => (
          <option key={h} value={h}>
            {h}
          </option>
        ))}
      </select>
    </label>
  );

  // Fields the file already answers come first; the rest wait behind one toggle. The split is taken
  // from the suggestion, so a field does not jump between groups while it is being changed.
  const matchedKeys = new Set(Object.keys(preview?.suggested_mapping ?? {}));
  if (preview && !["name", "first_name", "last_name", "email"].some((k) => matchedKeys.has(k))) {
    matchedKeys.add("name");
    matchedKeys.add("email");
  }
  const primaryFields = preview?.fields.filter((f) => matchedKeys.has(f.key)) ?? [];
  const otherFields = preview?.fields.filter((f) => !matchedKeys.has(f.key)) ?? [];
  const unread = preview?.headers.filter((h) => !Object.values(mapping).includes(h)) ?? [];
  const fieldGrid = { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: "10px" } as const;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "14px" }}>
      {preview && file ? (
        <div className="hw-file-row">
          <FileSpreadsheet size={16} aria-hidden style={{ color: "var(--color-text-tertiary)", flexShrink: 0 }} />
          <span className="hw-file-row-name">{file.name}</span>
          <span className="hw-file-row-meta">
            {preview.row_count} {preview.row_count === 1 ? "row" : "rows"}
          </span>
          <label htmlFor={inputId} className="hw-file-row-change">
            Choose another file
          </label>
        </div>
      ) : (
        <label htmlFor={inputId} className="hw-dropzone" style={{ display: "block", cursor: "pointer" }}>
          <FileSpreadsheet size={28} style={{ margin: "0 auto 10px", color: "var(--color-text-tertiary)" }} aria-hidden />
          <div style={{ fontWeight: 500, fontSize: "14px", color: "var(--color-text-primary)" }}>
            {file ? file.name : "Choose a spreadsheet"}
          </div>
          <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "4px" }}>
            CSV or Excel, one person per row. Exports from Naukri, LinkedIn Recruiter, Greenhouse and Indeed work as
            they are. No one is contacted.
          </div>
        </label>
      )}
      <input
        id={inputId}
        type="file"
        accept=".csv,.xlsx,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel"
        // Hidden from sight, not from the keyboard: Tab reaches it and Enter opens the file chooser.
        className="sr-only"
        onChange={(e) => {
          void choose(e.target.files?.[0] ?? null);
          e.target.value = "";
        }}
      />

      {busy && !preview && <p style={{ margin: 0, fontSize: "13px" }}>Reading the file…</p>}
      {error && (
        <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-danger)" }}>
          {error}
        </p>
      )}

      {preview && (
        <>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
            {preview.detected_source_label ? (
              <>
                {brandForSource(preview.detected_source) && (
                  <BrandLogo brand={brandForSource(preview.detected_source)!} className="hw-detected-brand" />
                )}
                {`Looks like ${preview.detected_source_label}. `}
              </>
            ) : (
              ""
            )}
            Check which column holds what. Columns you leave out are not read.
          </p>
          {unread.length > 0 && (
            <p role="status" style={{ margin: 0, fontSize: "13px" }}>
              Not read: {unread.join(", ")}. Match {unread.length === 1 ? "it" : "them"} to a field if you need {unread.length === 1 ? "it" : "them"}.
            </p>
          )}
          <div style={fieldGrid}>{primaryFields.map(renderField)}</div>
          {otherFields.length > 0 && (
            <details className="hw-more-fields" open={preview.headers.some((h) => !Object.values(preview.suggested_mapping).includes(h))}>
              <summary>Match more columns ({otherFields.length})</summary>
              <div style={{ ...fieldGrid, marginTop: "10px" }}>{otherFields.map(renderField)}</div>
            </details>
          )}
          {preview.sample.length > 0 && (
            <div style={{ overflowX: "auto", border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-md)" }}>
              <table style={{ borderCollapse: "collapse", fontSize: "12px", width: "100%" }}>
                <caption style={{ textAlign: "left", padding: "6px 8px", fontWeight: 500 }}>First rows</caption>
                <thead>
                  <tr>
                    {preview.headers.map((h) => (
                      <th key={h} scope="col" style={{ textAlign: "left", padding: "4px 8px", whiteSpace: "nowrap" }}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.sample.map((row, i) => (
                    <tr key={i}>
                      {preview.headers.map((h) => (
                        <td key={h} style={{ padding: "4px 8px", borderTop: "1px solid var(--color-border-subtle)", whiteSpace: "nowrap" }}>
                          {row[h]}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!hasIdentity && (
            <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-warning)" }}>
              Choose the column with each person&apos;s name or email.
            </p>
          )}
          <div className="hw-modal-footer" style={{ padding: 0, border: "none", background: "none" }}>
            <button type="button" className="hw-btn-primary" onClick={runImport} disabled={busy || !hasIdentity}>
              {busy ? "Importing…" : `Import ${preview.row_count} ${preview.row_count === 1 ? "row" : "rows"}`}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
