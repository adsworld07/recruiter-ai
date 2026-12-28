"use client";

/**
 * What a transcript shows against this role's requirements (B-10). Every line
 * is the candidate's own words, checked before it is stored. The recruiter says
 * who the candidate is and that everyone agreed to the recording; the draft it
 * offers becomes feedback only when a person submits it.
 */

import { useState } from "react";
import * as api from "@/lib/api";
import { STANCE } from "./candidate-story";
import { btn, inputStyle } from "./message-card";

const small: React.CSSProperties = { fontSize: "12px", color: "var(--color-text-tertiary)" };
const heading: React.CSSProperties = { fontSize: "13px", fontWeight: 500, margin: "14px 0 6px" };
const quote: React.CSSProperties = { margin: "2px 0 6px", paddingLeft: "10px", borderLeft: "2px solid var(--color-border)", fontSize: "13px", overflowWrap: "anywhere" };

type Draft = { strengths: string; concerns: string; observations: string };

function Ask({ note, label, onChanged }: { note: api.InterviewNoteOut; label: string; onChanged: () => void | Promise<void> }) {
  const speakers = note.speakers ?? [];
  const [speaker, setSpeaker] = useState(note.candidate_speaker ?? note.likely_candidate ?? "");
  const [agreed, setAgreed] = useState(Boolean(note.consent_confirmed));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (speakers.length === 0) {
    return (
      <p style={{ ...small, margin: "8px 0 0" }}>
        This transcript doesn&apos;t say who is speaking, so I can&apos;t tell the candidate&apos;s words from yours. Put a name at the start of each turn, like “Asha: …”, and I can read it.
      </p>
    );
  }
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.askForBrief(note.id, { candidate_speaker: speaker, consent_confirmed: agreed });
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ marginTop: "10px", display: "grid", gap: "8px" }}>
      <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
        Who is the candidate?
        <select value={speaker} onChange={(e) => setSpeaker(e.target.value)} style={{ ...inputStyle, maxWidth: "280px", display: "block", marginTop: "3px" }}>
          <option value="">Choose a speaker</option>
          {speakers.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
        </select>
      </label>
      {!note.consent_confirmed && (
        <label style={{ fontSize: "13px", display: "flex", gap: "8px", alignItems: "flex-start", cursor: "pointer" }}>
          <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} style={{ marginTop: "3px" }} />
          Everyone in this conversation agreed to it being recorded
        </label>
      )}
      <div>
        <button type="button" style={btn(false)} disabled={busy || !speaker || !agreed} onClick={() => void go()}>{busy ? "Starting…" : label}</button>
      </div>
      {error && <div role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</div>}
    </div>
  );
}

function Content({ c }: { c: NonNullable<api.InterviewBrief["content"]> }) {
  const said = c.requirements.filter((r) => r.said.length > 0);
  return (
    <>
      {said.length === 0 && <p style={{ fontSize: "13px", margin: "8px 0" }}>Nothing {c.candidate_speaker} said can be quoted against this role&apos;s requirements.</p>}
      {said.map((r) => (
        <div key={r.requirement_id} style={{ marginTop: "10px" }}>
          <div style={{ fontSize: "13px", fontWeight: 500 }}>{r.name}</div>
          {r.said.map((s, i) => (
            <div key={i}>
              {s.asked && <div style={small}>Asked: {s.asked}</div>}
              <blockquote style={quote}>“{s.quote}”</blockquote>
              <div style={small}>{STANCE[s.stance]}</div>
            </div>
          ))}
          {r.difference && <div style={{ fontSize: "13px", color: "var(--color-warning)" }}>{r.difference}</div>}
        </div>
      ))}
      {c.not_discussed.length > 0 && <p style={{ fontSize: "13px", margin: "12px 0 0" }}>Didn&apos;t come up: {c.not_discussed.join(", ")}.</p>}
      {c.also_discussed.length > 0 && (
        <>
          <div style={heading}>They also talked about</div>
          {c.also_discussed.map((t, i) => (
            <div key={i}>
              <div style={small}>{t.topic}</div>
              <blockquote style={quote}>“{t.quote}”</blockquote>
            </div>
          ))}
        </>
      )}
      {c.next_questions.length > 0 && (
        <>
          <div style={heading}>Worth asking next</div>
          <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px" }}>
            {c.next_questions.map((q) => (
              <li key={q.ask} style={{ marginBottom: "6px" }}>
                <div>{q.ask}</div>
                <div style={small}>{q.why}</div>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

export function TranscriptBrief({ note, onChanged, onUseDraft }: {
  note: api.InterviewNoteOut;
  onChanged: () => void | Promise<void>;
  /** Missing while a feedback form is already open, so nothing typed is lost. */
  onUseDraft?: (draft: Draft) => void;
}) {
  const brief = note.brief;
  if (!brief) return <Ask note={note} label="Read this transcript" onChanged={onChanged} />;
  if (brief.status === "queued" || brief.status === "running") {
    return <p role="status" style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "8px 0 0" }}>I'm reading this transcript. You can leave this page.</p>;
  }
  if (brief.status === "failed" || !brief.content) {
    return (
      <>
        <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", margin: "8px 0 0" }}>{brief.error ?? "I couldn't read this transcript."}</p>
        <Ask note={note} label="Try again" onChanged={onChanged} />
      </>
    );
  }
  const c = brief.content;
  return (
    <section aria-label={`What ${c.candidate_speaker} said`} style={{ marginTop: "10px", borderTop: "1px solid var(--color-border-subtle)", paddingTop: "10px" }}>
      <div style={{ fontSize: "13px", fontWeight: 500 }}>What {c.candidate_speaker} said, in their own words</div>
      {brief.outdated && <p style={{ fontSize: "13px", color: "var(--color-warning)", margin: "6px 0 0" }}>This transcript was edited after I read it, so these quotes may be out of date.</p>}
      {!c.complete && <p style={{ fontSize: "13px", color: "var(--color-warning)", margin: "6px 0 0" }}>This transcript was too long to read to the end. Check the last part yourself.</p>}
      <Content c={c} />
      {!brief.outdated && (
        <div style={{ marginTop: "12px" }}>
          <button type="button" style={btn(false)} disabled={!onUseDraft} onClick={() => onUseDraft?.(c.draft)}>Start feedback from this</button>
          <div style={{ ...small, marginTop: "4px" }}>{onUseDraft ? "Opens a feedback draft you can change. Ratings and the recommendation stay yours." : "Submit or save the feedback you have open first."}</div>
        </div>
      )}
      {brief.outdated && <Ask note={note} label="Read it again" onChanged={onChanged} />}
    </section>
  );
}
