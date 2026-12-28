"use client";

/**
 * Interview feedback, the consolidated assessment, and interview notes (D26).
 *
 * Every piece says whose it is: an interviewer's own words, an uploaded file,
 * or a compilation by Recruiter AI from submitted feedback. A model may read a
 * transcript when asked (B-10), but only checked quotes are shown, and the
 * recruiter's decision stays theirs.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { shortDate } from "@/lib/platform-api";
import { btn, card, inputStyle, when } from "./message-card";
import { InterviewOptions, OutsideFeedbackRequests } from "./outside-feedback-requests";
import { TranscriptBrief } from "./transcript-brief";

const RECS: { value: api.Recommendation; label: string }[] = [
  { value: "strongly_recommend", label: "Strongly recommend" },
  { value: "recommend", label: "Recommend" },
  { value: "neutral", label: "Neutral" },
  { value: "do_not_recommend", label: "Do not recommend" },
];
const REC_LABEL = Object.fromEntries(RECS.map((r) => [r.value, r.label])) as Record<api.Recommendation, string>;
const RATINGS = [
  { value: 1, label: "Weak" },
  { value: 2, label: "Mixed" },
  { value: 3, label: "Good" },
  { value: 4, label: "Strong" },
];
const RESUME_STATE: Record<string, string> = {
  supported: "shown on the resume",
  partially_supported: "partly shown on the resume",
  adjacent: "related experience on the resume",
  unknown: "not shown on the resume",
  absent: "not shown on the resume",
  contradicted: "contradicted by the resume",
  not_assessable: "not assessable from the resume",
};

const lbl: React.CSSProperties = { display: "block", fontSize: "12px", color: "var(--color-text-secondary)", margin: "8px 0 3px" };
const sourceTag: React.CSSProperties = {
  display: "inline-block",
  fontSize: "12px",
  fontWeight: 400,
  color: "var(--color-text-tertiary)",
};

type Draft = api.FeedbackIn & { id?: string };

/** Decisions in the words the rest of the page uses. */
const DECIDED: Record<string, string> = {
  advance: "Shortlisted", hold: "On hold", reject: "Not progressing", offer_made: "Offer made",
  offer_accepted: "Offer accepted", offer_declined: "Offer declined", withdrew: "Withdrew", hired: "Hired",
};

/** "Offer made." once, not "Offer made: Offer made.": some decisions need no reason of their own. */
function decided(action: string, reason: string): string {
  const label = DECIDED[action] ?? "Decided";
  return !reason.trim() || reason.trim().replace(/\.$/, "") === label ? `${label}.` : `${label}: ${reason}`;
}

const day = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
const today = () => day(new Date());
/** The day an interview was held, for feedback about it: never a day still to come. */
const heldOn = (start: string | null | undefined) => (start && new Date(start) < new Date() ? day(new Date(start)) : today());

function emptyDraft(criteria: api.AssessmentCriterion[], interviews: api.InterviewOut[]): Draft {
  const last = interviews.find((i) => i.status === "completed" || i.status === "confirmed");
  return {
    interview_id: last?.id ?? null,
    interviewer_name: last?.interviewer_name ?? "",
    interview_type: last?.interview_type ?? "Technical",
    interview_date: heldOn(last?.confirmed_start),
    ratings: criteria.filter((c) => c.requirement_id).map((c) => ({ requirement_id: c.requirement_id, name: c.name, rating: null, note: "" })),
    strengths: "",
    concerns: "",
    observations: "",
    recommendation: null,
    comments: "",
    submit: false,
  };
}

/** A note's title: the one typed, or else its first words (a quick note needs no title). */
export function noteTitle(title: string, body: string): string {
  if (title.trim()) return title.trim();
  const line = body.trim().split("\n")[0].trim();
  if (line.length <= 60) return line;
  const cut = line.slice(0, 60);
  return `${cut.slice(0, cut.lastIndexOf(" ") > 30 ? cut.lastIndexOf(" ") : 60).replace(/[,.;:]$/, "")}…`;
}

function FeedbackForm({
  applicationId,
  initial,
  interviews,
  onDone,
}: {
  applicationId: string;
  initial: Draft;
  interviews: api.InterviewOut[];
  onDone: () => Promise<void>;
}) {
  const [d, setD] = useState<Draft>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));

  const booked = interviews.find((i) => i.id === d.interview_id)?.confirmed_start;
  const early = Boolean((booked && new Date(booked) > new Date()) || (d.interview_date && d.interview_date > today()));

  const save = async (submit: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const body: api.FeedbackIn = { ...d, submit };
      delete (body as Draft).id;
      if (d.id) await api.updateFeedback(d.id, body);
      else await api.createFeedback(applicationId, body);
      await onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the feedback.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form aria-label="Interview feedback" onSubmit={(e) => e.preventDefault()} style={{ ...card, borderColor: "var(--color-border-strong)" }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "0 12px" }}>
        <div>
          <label style={lbl} htmlFor="fb-interview">Interview</label>
          <select
            id="fb-interview"
            value={d.interview_id ?? ""}
            onChange={(e) => {
              const iv = interviews.find((i) => i.id === e.target.value);
              setD((x) => ({ ...x, interview_id: iv?.id ?? null, interviewer_name: iv?.interviewer_name ?? x.interviewer_name, interview_type: iv?.interview_type ?? x.interview_type }));
            }}
            style={inputStyle}
          >
            <option value="">Not scheduled in Recruiter AI</option>
            {interviews.filter((i) => ["confirmed", "completed"].includes(i.status)).map((i) => (
              <option key={i.id} value={i.id}>{i.interview_type} with {i.with_whom ?? i.interviewer_name}</option>
            ))}
          </select>
        </div>
        <div>
          <label style={lbl} htmlFor="fb-name">Interviewer</label>
          <input id="fb-name" value={d.interviewer_name ?? ""} onChange={(e) => set("interviewer_name", e.target.value)} style={inputStyle} maxLength={120} placeholder="Leave blank if it was you" />
        </div>
        <div>
          <label style={lbl} htmlFor="fb-type">Interview type</label>
          <input id="fb-type" value={d.interview_type} onChange={(e) => set("interview_type", e.target.value)} style={inputStyle} maxLength={80} />
        </div>
        <div>
          <label style={lbl} htmlFor="fb-date">Date</label>
          <input id="fb-date" type="date" value={d.interview_date ?? ""} onChange={(e) => set("interview_date", e.target.value || null)} style={inputStyle} />
        </div>
      </div>

      {early && (
        <p role="status" style={{ fontSize: "13px", color: "var(--color-warning)", margin: "8px 0 0" }}>
          {booked && new Date(booked) > new Date() ? `This interview is booked for ${when(booked)}, so it hasn't happened yet.` : "That date hasn't happened yet."}{" "}
          Submit only if you have already spoken.
        </p>
      )}

      {d.ratings.length > 0 && (
        <fieldset style={{ border: "none", padding: 0, margin: "12px 0 0" }}>
          <legend style={{ fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>Rate what this interview covered (skip what it didn&apos;t)</legend>
          {d.ratings.map((r, i) => (
            <div key={r.requirement_id ?? r.name} style={{ padding: "6px 0", borderBottom: "1px solid var(--color-border-subtle)" }}>
              <div style={{ fontSize: "13px", marginBottom: "4px" }}>{r.name}</div>
              <div role="radiogroup" aria-label={`Rating for ${r.name}`} style={{ display: "flex", gap: "4px", flexWrap: "wrap" }}>
                {[{ value: null, label: "Not assessed" }, ...RATINGS].map((opt) => (
                  <button
                    key={String(opt.value)}
                    type="button"
                    role="radio"
                    aria-checked={r.rating === opt.value}
                    onClick={() => set("ratings", d.ratings.map((x, j) => (j === i ? { ...x, rating: opt.value } : x)))}
                    style={{ ...btn(false), padding: "4px 9px", fontWeight: 500, ...(r.rating === opt.value ? { background: "var(--color-ink)", color: "var(--white)", borderColor: "var(--color-ink)" } : {}) }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              {r.rating !== null && (
                <input
                  aria-label={`Note on ${r.name}`}
                  value={r.note}
                  onChange={(e) => set("ratings", d.ratings.map((x, j) => (j === i ? { ...x, note: e.target.value } : x)))}
                  style={{ ...inputStyle, marginTop: "4px", fontSize: "13px" }}
                  placeholder="What you saw (optional)"
                  maxLength={1000}
                />
              )}
            </div>
          ))}
        </fieldset>
      )}

      {(["strengths", "concerns", "observations", "comments"] as const).map((k) => (
        <div key={k}>
          <label style={lbl} htmlFor={`fb-${k}`}>{{ strengths: "Strengths", concerns: "Concerns", observations: "Observations", comments: "Additional comments" }[k]}</label>
          <textarea id={`fb-${k}`} value={d[k]} onChange={(e) => set(k, e.target.value)} rows={k === "observations" ? 4 : 2} style={inputStyle} />
        </div>
      ))}

      <div role="radiogroup" aria-label="Overall recommendation" style={{ marginTop: "10px" }}>
        <div style={{ fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>Overall recommendation</div>
        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
          {RECS.map((r) => (
            <button
              key={r.value}
              type="button"
              role="radio"
              aria-checked={d.recommendation === r.value}
              onClick={() => set("recommendation", r.value)}
              style={{ ...btn(false), ...(d.recommendation === r.value ? { background: "var(--color-ink)", color: "var(--white)", borderColor: "var(--color-ink)" } : {}) }}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {error && <div role="alert" style={{ color: "var(--color-danger)", fontSize: "13px", marginTop: "8px" }}>{error}</div>}
      <div style={{ display: "flex", gap: "8px", marginTop: "12px", flexWrap: "wrap" }}>
        <button type="button" style={btn(true)} disabled={busy} onClick={() => save(true)}>Submit feedback</button>
        <button type="button" style={btn(false)} disabled={busy} onClick={() => save(false)}>Save draft</button>
        {d.id && (
          <button type="button" style={btn(false, true)} disabled={busy} onClick={async () => { await api.discardFeedback(d.id!); await onDone(); }}>
            Discard draft
          </button>
        )}
      </div>
      <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>
        Drafts are visible only to you. Submitted feedback is shared with your team and can&apos;t be changed.
      </div>
    </form>
  );
}

function FeedbackItem({ f, onEdit }: { f: api.FeedbackOut; onEdit: () => void }) {
  return (
    <article aria-label={`Feedback from ${f.interviewer_name}`} style={card}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
        <div style={{ fontSize: "14px", fontWeight: 500 }}>
          {f.interviewer_name} · {f.interview_type}{f.interview_date ? ` · ${shortDate(f.interview_date)}` : ""}
        </div>
        <span style={sourceTag}>
          {f.status === "draft"
            ? "Your draft (not shared)"
            : f.source === "external_link"
              ? `Interviewer's own feedback, sent by link${f.reviewer_email ? ` from ${f.reviewer_email}` : ""}`
              : f.entered_on_behalf
                ? `Interviewer's feedback, entered by ${f.entered_by}`
                : "Interviewer's own feedback"}
        </span>
      </div>
      {f.recommendation && <div style={{ fontSize: "13px", margin: "6px 0" }}><strong>{REC_LABEL[f.recommendation]}</strong></div>}
      {f.ratings.filter((r) => r.rating).length > 0 && (
        <ul style={{ margin: "4px 0", paddingLeft: "18px", fontSize: "13px" }}>
          {f.ratings.filter((r) => r.rating).map((r) => (
            <li key={r.name}>{r.name}: {RATINGS.find((x) => x.value === r.rating)?.label}{r.note ? `: ${r.note}` : ""}</li>
          ))}
        </ul>
      )}
      {(["strengths", "concerns", "observations", "comments"] as const).map((k) => f[k] ? (
        <div key={k} style={{ fontSize: "13px", marginTop: "4px", whiteSpace: "pre-wrap" }}>
          <span style={{ color: "var(--color-text-tertiary)" }}>{{ strengths: "Strengths", concerns: "Concerns", observations: "Observations", comments: "Comments" }[k]}: </span>{f[k]}
        </div>
      ) : null)}
      {f.status === "draft" && f.is_mine && (
        <button type="button" style={{ ...btn(false), marginTop: "8px" }} onClick={onEdit}>Continue draft</button>
      )}
    </article>
  );
}

function Assessment({ a }: { a: api.InterviewAssessment }) {
  if (a.feedback_count === 0) return null;
  return (
    <section aria-label="Interview assessment" style={card}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
        <div style={{ fontSize: "15px", fontWeight: 500 }}>Interview assessment</div>
        <span style={sourceTag}>{a.source_label}</span>
      </div>
      <ul style={{ margin: "8px 0", paddingLeft: "18px", fontSize: "13px" }}>
        {a.summary_lines.map((line) => <li key={line}>{line}</li>)}
      </ul>
      <div style={{ overflowX: "auto", maxWidth: "100%" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px", marginTop: "6px", wordBreak: "normal", overflowWrap: "normal" }}>
        <caption style={{ textAlign: "left", fontSize: "12px", color: "var(--color-text-tertiary)", marginBottom: "4px" }}>
          Each requirement: what the resume showed, and what each interviewer rated
        </caption>
        <thead>
          <tr style={{ textAlign: "left", color: "var(--color-text-tertiary)" }}>
            <th scope="col" style={{ padding: "8px 8px 8px 0", fontWeight: 500 }}>Requirement</th>
            <th scope="col" style={{ padding: "8px 8px 8px 0", fontWeight: 500 }}>Resume evidence</th>
            <th scope="col" style={{ padding: "8px 8px 8px 0", fontWeight: 500 }}>Interviewers</th>
          </tr>
        </thead>
        <tbody>
          {a.criteria.map((c) => (
            <tr key={c.requirement_id ?? c.name} style={{ borderTop: "1px solid var(--color-border-subtle)" }}>
              <th scope="row" style={{ padding: "8px 8px 8px 0", fontWeight: 500, textAlign: "left" }}>{c.name}</th>
              <td style={{ padding: "8px 8px 8px 0", color: "var(--color-text-secondary)" }}>{c.resume_state ? RESUME_STATE[c.resume_state] ?? c.resume_state : "—"}</td>
              <td style={{ padding: "8px 8px 8px 0", color: "var(--color-text-secondary)" }}>
                {c.ratings.length ? c.ratings.map((r) => `${r.interviewer}: ${r.label}`).join("; ") : <span style={{ color: "var(--color-text-tertiary)" }}>Not assessed</span>}
                {(c.conflict || c.resume_disagrees) && <span style={{ color: "var(--color-warning)", fontWeight: 500 }}> · {c.conflict ? "interviewers differ" : "differs from resume"}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {a.recruiter_decision && (
        <div style={{ fontSize: "13px", marginTop: "10px" }}>
          <span style={sourceTag}>{a.recruiter_decision.source_label}</span>{" "}
          <span>{decided(a.recruiter_decision.action, a.recruiter_decision.reason)}</span>
        </div>
      )}
    </section>
  );
}

export function Notes({ applicationId, interviews, onUseDraft, startAdding = false }: {
  applicationId: string;
  interviews: api.InterviewOut[];
  /** Open with the note form showing. */
  startAdding?: boolean;
  onUseDraft?: (note: api.InterviewNoteOut, draft: Pick<Draft, "strengths" | "concerns" | "observations">) => void;
}) {
  const [notes, setNotes] = useState<api.InterviewNoteOut[]>([]);
  const [adding, setAdding] = useState(startAdding);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [interviewId, setInterviewId] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setNotes(await api.listNotes(applicationId)); } catch { setNotes([]); }
  }, [applicationId]);
  useEffect(() => { void load(); }, [load]);
  const reading = notes.some((n) => n.brief?.status === "queued" || n.brief?.status === "running");
  useEffect(() => {
    if (!reading) return;
    const t = setInterval(() => void load(), 4000);
    return () => clearInterval(t);
  }, [reading, load]);

  const run = async (fn: () => Promise<unknown>) => {
    setNote(null);
    try { await fn(); setAdding(false); setEditing(null); setTitle(""); setBody(""); await load(); }
    catch (err) { setNote(err instanceof Error ? err.message : "That didn't work."); }
  };

  return (
    <section aria-label="Interview notes and transcripts" style={{ marginTop: "20px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
        <h3 style={{ fontSize: "16px", fontWeight: 500, margin: 0 }}>Notes and transcripts</h3>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button type="button" style={btn(false)} onClick={() => { setAdding(true); setEditing(null); setTitle(""); setBody(""); }}>Add a note</button>
          <label style={{ ...btn(false), position: "relative" }}>
            Upload transcript
            <input
              type="file"
              accept=".txt,.vtt,.srt,.md,text/plain"
              style={{ position: "absolute", width: 1, height: 1, opacity: 0 }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void run(() => api.uploadTranscript(applicationId, file, "", interviewId));
              }}
            />
          </label>
        </div>
      </div>
      {interviews.length > 0 && (
        <div style={{ marginBottom: "8px" }}>
          <label style={lbl} htmlFor="note-interview">Attach new notes to</label>
          <select id="note-interview" value={interviewId} onChange={(e) => setInterviewId(e.target.value)} style={{ ...inputStyle, maxWidth: "360px" }}>
            <option value="">This candidate (no specific interview)</option>
            <InterviewOptions interviews={interviews} />
          </select>
        </div>
      )}
      <p style={{ fontSize: "12px", color: "var(--color-text-tertiary)", margin: "0 0 8px" }}>
        Text files up to 1 MB (.txt, .vtt, .srt, .md). Recruiter AI never records interviews; your Twin reads a transcript only when you ask.
      </p>
      {(adding || editing) && (
        <div style={{ ...card, borderColor: "var(--color-border-strong)" }}>
          <label style={lbl} htmlFor="note-title">Title (optional)</label>
          <input id="note-title" value={title} onChange={(e) => setTitle(e.target.value)} style={inputStyle} maxLength={200} placeholder="Left blank, the note's first words are used" />
          <label style={lbl} htmlFor="note-body">Notes</label>
          <textarea id="note-body" value={body} onChange={(e) => setBody(e.target.value)} rows={6} style={inputStyle} />
          <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
            <button type="button" style={btn(true)} disabled={!body.trim()}
              onClick={() => { const t = noteTitle(title, body); return run(() => editing ? api.editNote(editing, { title: t, body }) : api.createNote(applicationId, { title: t, body, interview_id: interviewId || null })); }}>
              Save
            </button>
            <button type="button" style={btn(false)} onClick={() => { setAdding(false); setEditing(null); }}>Cancel</button>
          </div>
        </div>
      )}
      {notes.length === 0 && !adding && <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}>No notes yet.</div>}
      {notes.map((n) => (
        <article key={n.id} aria-label={n.title} style={card}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
            <div style={{ fontSize: "14px", fontWeight: 500 }}>{n.title}</div>
            <span style={sourceTag}>{n.kind === "transcript" ? "Transcript · " : ""}{n.source_label}{n.created_by ? ` · ${n.created_by}` : ""}</span>
          </div>
          {n.kind === "note" && n.body.length <= 300 ? (
            <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", marginTop: "6px", maxHeight: "360px", overflow: "auto" }}>{n.body}</div>
          ) : (
            <details style={{ marginTop: "6px" }}>
              <summary style={{ cursor: "pointer", fontSize: "13px", color: "var(--color-text-secondary)" }}>Show {n.kind}</summary>
              <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", marginTop: "6px", maxHeight: "360px", overflow: "auto" }}>{n.body}</div>
            </details>
          )}
          <div style={{ display: "flex", gap: "8px", alignItems: "center", marginTop: "6px" }}>
            <button type="button" style={btn(false)} onClick={() => { setEditing(n.id); setAdding(false); setTitle(n.title); setBody(n.body); }}>Edit</button>
            {n.updated_by && <span style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>Edited by {n.updated_by}</span>}
          </div>
          {n.kind === "transcript" && <TranscriptBrief note={n} onChanged={load} onUseDraft={onUseDraft && ((d) => onUseDraft(n, d))} />}
        </article>
      ))}
      {note && <div role="status" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{note}</div>}
    </section>
  );
}

export function FeedbackPanel({ applicationId, refreshKey = 0, start }: {
  applicationId: string; refreshKey?: number;
  /** Open with one form showing: new feedback, a request by link, or a note. */
  start?: "feedback" | "ask" | "note";
}) {
  const [feedback, setFeedback] = useState<api.FeedbackOut[]>([]);
  const [assessment, setAssessment] = useState<api.InterviewAssessment | null>(null);
  const [interviews, setInterviews] = useState<api.InterviewOut[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);

  const load = useCallback(async () => {
    const [f, a, i] = await Promise.allSettled([
      api.listFeedback(applicationId),
      api.getInterviewAssessment(applicationId),
      api.listInterviews(applicationId),
    ]);
    setFeedback(f.status === "fulfilled" ? f.value : []);
    setAssessment(a.status === "fulfilled" ? a.value : null);
    setInterviews(i.status === "fulfilled" ? i.value : []);
  }, [applicationId]);
  // "Add feedback" from the empty tab: open the form once the criteria are known.
  const started = useRef(false);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { void load().then(() => setLoaded(true)); }, [load, refreshKey]);
  useEffect(() => {
    if (start !== "feedback" || started.current || !loaded) return;
    started.current = true;
    setDraft(emptyDraft(assessment?.criteria ?? [], interviews));
  }, [start, loaded, assessment, interviews]);

  const submitted = feedback.filter((f) => f.status === "submitted");
  const mine = feedback.filter((f) => f.status === "draft" && f.is_mine);

  return (
    <section aria-label="Interview feedback" style={{ marginBottom: "28px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "10px" }}>
        <h3 style={{ fontSize: "16px", fontWeight: 500, margin: 0 }}>Interview feedback</h3>
        {!draft && (
          <button type="button" style={btn(false)} onClick={() => setDraft(emptyDraft(assessment?.criteria ?? [], interviews))}>
            Add feedback
          </button>
        )}
      </div>
      {draft && (
        <FeedbackForm
          key={draft.id ?? "new"}
          applicationId={applicationId}
          initial={draft}
          interviews={interviews}
          onDone={async () => { setDraft(null); await load(); }}
        />
      )}
      {!draft && <OutsideFeedbackRequests applicationId={applicationId} interviews={interviews} onChanged={load} startOpen={start === "ask"} refreshKey={refreshKey} />}
      {assessment && <Assessment a={assessment} />}
      {mine.map((f) => (
        <FeedbackItem key={f.id} f={f} onEdit={() => setDraft({ ...f, submit: false, id: f.id })} />
      ))}
      {submitted.length === 0 && mine.length === 0 && !draft && (
        <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}>No feedback yet.</div>
      )}
      {submitted.map((f) => <FeedbackItem key={f.id} f={f} onEdit={() => undefined} />)}
      <Notes
        applicationId={applicationId}
        interviews={interviews}
        startAdding={start === "note"}
        onUseDraft={draft ? undefined : (n, words) => {
          const blank = emptyDraft(assessment?.criteria ?? [], interviews);
          const iv = interviews.find((i) => i.id === n.interview_id);
          setDraft({
            ...blank, ...words,
            ...(iv ? { interview_id: iv.id, interviewer_name: iv.interviewer_name, interview_type: iv.interview_type, interview_date: heldOn(iv.confirmed_start) } : {}),
          });
          setTimeout(() => document.getElementById("fb-strengths")?.focus(), 0); // the form opens above this section
        }}
      />
    </section>
  );
}
