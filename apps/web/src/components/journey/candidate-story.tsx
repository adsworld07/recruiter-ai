"use client";

/**
 * One candidate, one story (B-09): each requirement with what the resume shows,
 * what they answered, what interviewers rated and what they said in a transcript,
 * side by side. Every line names its source ("From the resume", "From the interview",
 * "Interviewer's note"). When the resume and the interview disagree the row says
 * "Sources disagree" and shows both; it never picks one. It never says who to hire.
 */

import { useState } from "react";
import * as api from "@/lib/api";
import { TwinGlyph } from "@/components/twin-glyph";

export const VERDICT: Record<api.Verdict, { label: string; tone: string }> = {
  shown: { label: "Shown", tone: "var(--color-success)" },
  partly: { label: "Partly shown", tone: "var(--color-warning)" },
  claimed: { label: "Claimed, no detail", tone: "var(--color-warning)" },
  against: { label: "Not met", tone: "var(--color-danger)" },
  mixed: { label: "Sources disagree", tone: "var(--color-warning)" },
  open: { label: "Not settled yet", tone: "var(--color-text-tertiary)" },
};
const RESUME: Record<string, string> = {
  supported: "Shown on the resume.",
  partially_supported: "Partly shown on the resume.",
  adjacent: "The resume shows something close to it.",
  contradicted: "Going by the resume, they don't meet it.",
  absent: "The resume says they haven't done it.",
};
export const STANCE: Record<api.Stance, string> = { shows: "Has done it", denies: "Hasn't done it", mentioned: "Mentioned it" };

const quote: React.CSSProperties = { margin: "0 0 6px", paddingLeft: "10px", borderLeft: "2px solid var(--color-border)", fontSize: "13px", overflowWrap: "anywhere" };
const source: React.CSSProperties = { fontSize: "12px", fontWeight: 500, color: "var(--color-text-tertiary)", marginBottom: "4px" };

type Row = api.CandidateStory["requirements"][0];

function Sources({ r, unread }: { r: Row; unread: boolean }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: "12px", marginTop: "10px" }}>
      <div>
        <div style={source}>From the resume</div>
        {r.resume.map((q) => <blockquote key={q} style={quote}>{q}</blockquote>)}
        {r.resume.length === 0 && (
          <div style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>{unread ? "I haven't read their resume." : (r.answers.length === 0 && !r.after_interview && RESUME[r.state ?? ""]) || "Nothing on the resume settles this."}</div>
        )}
      </div>
      {r.answers.length > 0 && (
        <div>
          <div style={source}>From their answer</div>
          {r.answers.map((q) => <blockquote key={q} style={quote}>{q}</blockquote>)}
        </div>
      )}
      {r.ratings.length > 0 && (
        <div>
          <div style={source}>Interviewer's note</div>
          {r.ratings.map((x, i) => (
            <div key={i} style={{ fontSize: "13px", marginBottom: "6px" }}>
              <div>{x.interviewer}: {x.label}</div>
              {x.note && <div style={{ color: "var(--color-text-secondary)" }}>{x.note}</div>}
              {x.counts === false && x.note && (
                <div style={{ color: "var(--color-text-tertiary)" }}>Their view; the note doesn&apos;t say what they did.</div>
              )}
            </div>
          ))}
        </div>
      )}
      {r.said.length > 0 && (
        <div>
          <div style={source}>From the interview</div>
          {r.said.map((x, i) => (
            <div key={i} style={{ marginBottom: "6px" }}>
              <blockquote style={{ ...quote, marginBottom: "2px" }}>“{x.quote}”</blockquote>
              {x.difference && <div style={{ fontSize: "13px", color: "var(--color-warning)" }}>{x.difference}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function RequirementRow({ r, openEvidence, unread }: { r: Row; openEvidence: boolean; unread: boolean }) {
  const [open, setOpen] = useState(openEvidence);
  return (
    <div role="group" className="cw-req-row" aria-label={`${r.name}: ${VERDICT[r.verdict].label}`} style={{ borderTop: "1px solid var(--color-border-subtle)", padding: "12px 0" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "10px", alignItems: "baseline", flexWrap: "wrap" }}>
        <span style={{ fontSize: "14px", fontWeight: 500 }}>{r.name}</span>
        <span style={{ display: "flex", gap: "12px", alignItems: "baseline" }}>
          <span style={{ fontSize: "13px", fontWeight: 500, color: VERDICT[r.verdict].tone }}>{VERDICT[r.verdict].label}</span>
          <button
            type="button" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} evidence for ${r.name}`} onClick={() => setOpen((v) => !v)}
            // "Hide" waits for hover or focus; "Evidence" stays visible (it is how to open it).
            className={`cw-req-toggle${open ? " cw-req-toggle--open" : ""}`}
            style={{ background: "none", border: "none", padding: "4px 0", cursor: "pointer", fontSize: "13px", color: "var(--color-link)", textDecoration: "underline" }}
          >
            {open ? "Hide" : "Evidence"}
          </button>
        </span>
      </div>
      {r.note && <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "4px", overflowWrap: "anywhere" }}>{r.note}</div>}
      {/* D75: a rating with no note is the interviewer's view, beside the Twin's read; it settles nothing. */}
      {r.ratings.filter((x) => x.counts === false && !x.note).map((x, i) => (
        <div key={`unnoted-${i}`} style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "4px" }}>
          {x.interviewer} rated this {x.rating} of 4, no note.
        </div>
      ))}
      {r.discussed_not_shown && (
        // D77: the interview covered it without showing it. The Twin says so; nothing moves.
        <div className="cw-req-discussed" style={{ display: "flex", gap: "6px", alignItems: "baseline", fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "4px" }}>
          <TwinGlyph />
          <span>Discussed in the interview, not shown. I don&apos;t count that against them.</span>
        </div>
      )}
      {open && <Sources r={r} unread={unread} />}
    </div>
  );
}

/** `unread`: the file couldn't be read, which is not the same as the resume not showing something (F2). */
export function CandidateStoryView({ story, openEvidence, unread = false }: { story: api.CandidateStory; openEvidence: boolean; unread?: boolean }) {
  const beyondResume = story.recommendations.length > 0 || story.requirements.some((r) => r.answers.length + r.ratings.length + r.said.length > 0);
  const must = story.requirements.filter((r) => r.importance === "must_have");
  const rest = story.requirements.filter((r) => r.importance !== "must_have");
  return (
    <section aria-label="What is known per requirement">
      {beyondResume && (
        <div className="cw-read" style={{ marginBottom: "16px" }}>
          <div className="cw-read-label">Where things stand</div>
          <p className="cw-read-text" style={{ marginBottom: 0 }}>{story.read}</p>
          {story.recommendations.length > 0 && (
            <p className="cw-read-foot">{story.recommendations.map((x) => `${x.interviewer}: ${x.recommendation.toLowerCase()}`).join(" · ")}</p>
          )}
        </div>
      )}
      {[["Must-haves", must], ["Nice-to-haves", rest]].map(([title, rows]) => (rows as Row[]).length > 0 && (
        <div key={title as string} style={{ marginBottom: "20px" }}>
          <h4 style={{ fontSize: "13px", fontWeight: 500, color: "var(--color-text-tertiary)", margin: "0 0 6px" }}>{title as string}</h4>
          {(rows as Row[]).map((r) => <RequirementRow key={r.requirement_id} r={r} openEvidence={openEvidence} unread={unread} />)}
        </div>
      ))}
    </section>
  );
}
