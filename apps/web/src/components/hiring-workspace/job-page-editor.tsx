"use client";

/** Correcting the public job page of a live role (B-03). Changes show at once. */

import { useRef, useState } from "react";
import * as api from "@/lib/api";
import { deserializeJD, serializeJD, type JDStructuredData } from "@/lib/jd-serializer";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { Button } from "@/components/ui/button";
import { JobFactsFields, type JobFacts } from "@/components/job-facts-fields";

const SECTIONS: [keyof JDStructuredData, string, number][] = [
  ["intro", "Introduction", 3], ["companyContext", "About the company", 4], ["about", "About the role", 5],
  ["responsibilities", "What you'll do", 5], ["expectations", "What we're looking for", 5], ["niceToHave", "Nice-to-have", 3], ["skills", "Skills", 2],
];

const said = (text: string) => text.toLowerCase().replace(/\s+/g, " ");

/** Must-haves just added to a live role that its job page says nothing about: people
 * would be judged on something they were never told. */
export function newOnlyInHere(before: api.HiringGoalOut, after: api.HiringGoalOut): string[] {
  if (after.public_job?.status !== "published") return [];
  const had = new Set(before.requirements.filter((r) => r.importance === "must_have").map((r) => said(r.name)));
  const page = said(after.public_job.public_description ?? "");
  return after.requirements
    .filter((r) => r.importance === "must_have" && !had.has(said(r.name)) && !page.includes(said(r.name)))
    .map((r) => r.name);
}

const GAP_KEY = (goalId: string) => `recruiter-ai:job-page-gap:${goalId}`;

/** Leaving the role, or its job page unsaved, must not lose what the page still doesn't say. */
export function keepGap(goalId: string, names: string[]): void {
  try {
    if (names.length) window.localStorage.setItem(GAP_KEY(goalId), JSON.stringify(names));
    else window.localStorage.removeItem(GAP_KEY(goalId));
  } catch { /* storage is off: the reminder lasts as long as the page */ }
}

/** What was kept, less anything the page now mentions or the role no longer asks for. */
export function keptGap(goal: api.HiringGoalOut): string[] {
  try {
    const kept: unknown = JSON.parse(window.localStorage.getItem(GAP_KEY(goal.id)) ?? "[]");
    return Array.isArray(kept) ? newOnlyInHere({ ...goal, requirements: [] }, goal).filter((n) => kept.includes(n)) : [];
  } catch {
    return [];
  }
}

export function JobPageEditor({ goal, add = [], onSaved, onCancel }: {
  goal: api.HiringGoalOut;
  /** Lines to have ready under "What we're looking for". Nothing is saved until they save. */
  add?: string[];
  onSaved: (goal: api.HiringGoalOut) => void;
  onCancel: () => void;
}) {
  const job = goal.public_job!;
  const ref = useRef<HTMLDivElement>(null);
  useDialogFocus(ref, true, onCancel);
  const [title, setTitle] = useState(job.public_title);
  const [text, setText] = useState<JDStructuredData>(() => {
    const page = deserializeJD(job.public_description);
    return add.length ? { ...page, expectations: [page.expectations, ...add.map((a) => `• ${a}`)].filter(Boolean).join("\n") } : page;
  });
  const [facts, setFacts] = useState<JobFacts>({
    location: job.location ?? "", workMode: job.work_mode ?? "", employmentType: job.employment_type ?? "", pay: job.pay ?? "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const description = serializeJD(text);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.editPublicJob(goal.id, {
        public_title: title.trim(), public_description: description,
        location: facts.location.trim(), work_mode: facts.workMode, employment_type: facts.employmentType, pay: facts.pay.trim(),
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      role="dialog" aria-modal="true" aria-labelledby="job-page-title"
      style={{ position: "fixed", inset: 0, background: "var(--scrim)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000, padding: "16px" }}
    >
      <div ref={ref} style={{ background: "var(--color-surface)", borderRadius: "var(--radius-lg, 8px)", padding: "24px", maxWidth: "720px", width: "100%", maxHeight: "calc(100dvh - 32px)", overflowY: "auto" }}>
        <h2 id="job-page-title" style={{ fontSize: "20px", fontWeight: 500, margin: "0 0 4px" }}>Edit job page</h2>
        <p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 16px" }}>
          {job.status === "published" ? "Candidates see changes straight away; the link stays the same." : "Candidates see this once you publish the role."}
          {" "}This doesn&apos;t change what the Twin looks for.
        </p>
        <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <label className="job-fact">
            Job title
            <input className="form-control" value={title} required maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <JobFactsFields value={facts} onChange={(patch) => setFacts((f) => ({ ...f, ...patch }))} />
          {SECTIONS.map(([key, label, rows]) => (
            <label key={key} className="job-fact">
              {label}
              <textarea className="form-control" rows={rows} value={text[key] ?? ""} onChange={(e) => setText((t) => ({ ...t, [key]: e.target.value }))} />
            </label>
          ))}
          {error && <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{error}</p>}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "12px", marginTop: "16px" }}>
            <Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
            <Button type="submit" disabled={busy || !title.trim() || !description.trim()}>{busy ? "Saving…" : "Save job page"}</Button>
          </div>
        </form>
      </div>
    </div>
  );
}
