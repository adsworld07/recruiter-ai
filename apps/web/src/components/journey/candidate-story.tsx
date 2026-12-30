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
import { AssistantGlyph } from "@/components/assistant-glyph";
import { Cited } from "@/components/cited";

export const VERDICT: Record<api.Verdict, { label: string; tone: string }> = {
  shown: { label: "Shown", tone: "var(--shown)" },
  partly: { label: "Partly shown", tone: "var(--caution)" },
  claimed: { label: "Claimed, no detail", tone: "var(--caution)" },
  against: { label: "Not met", tone: "var(--danger)" },
  mixed: { label: "Sources disagree", tone: "var(--caution)" },
  open: { label: "Not settled yet", tone: "var(--text-3)" },
};
const RESUME: Record<string, string> = {
  supported: "Shown on the resume.",
  partially_supported: "Partly shown on the resume.",
  adjacent: "The resume shows something close to it.",
  contradicted: "Going by the resume, they don't meet it.",
  absent: "The resume says they haven't done it.",
};
export const STANCE: Record<api.Stance, string> = { shows: "Has done it", denies: "Hasn't done it", mentioned: "Mentioned it" };

type Row = api.CandidateStory["requirements"][0];

function Sources({ r, unread }: { r: Row; unread: boolean }) {
  return (
    <div className="evidence-sources">
      <div>
        <div className="evidence-source">From the resume</div>
        {r.resume.map((q) => <Cited key={q}>{q}</Cited>)}
        {r.resume.length === 0 && (
          <div className="evidence-none">{unread ? "I haven't read their resume." : (r.answers.length === 0 && !r.after_interview && RESUME[r.state ?? ""]) || "Nothing on the resume settles this."}</div>
        )}
      </div>
      {r.answers.length > 0 && (
        <div>
          <div className="evidence-source">From their answer</div>
          {r.answers.map((q) => <Cited key={q}>{q}</Cited>)}
        </div>
      )}
      {r.ratings.length > 0 && (
        <div>
          <div className="evidence-source">Interviewer's note</div>
          {r.ratings.map((x, i) => (
            <div key={i} style={{ marginBottom: "6px" }}>
              <div>{x.interviewer}: {x.label}</div>
              {x.note && <div style={{ color: "var(--text-2)" }}>{x.note}</div>}
              {x.counts === false && x.note && (
                <div className="evidence-none">Their view; the note doesn&apos;t say what they did.</div>
              )}
            </div>
          ))}
        </div>
      )}
      {r.said.length > 0 && (
        <div>
          <div className="evidence-source">From the interview</div>
          {r.said.map((x, i) => (
            <div key={i} style={{ marginBottom: "6px" }}>
              <Cited>“{x.quote}”</Cited>
              {x.difference && <div style={{ fontSize: "13px", color: "var(--caution)" }}>{x.difference}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** The claim and where it stands on the left; what it rests on, on the right. */
function RequirementRow({ r, openEvidence, unread }: { r: Row; openEvidence: boolean; unread: boolean }) {
  const [open, setOpen] = useState(openEvidence);
  return (
    <div role="group" className="cw-req-row" aria-label={`${r.name}: ${VERDICT[r.verdict].label}`}>
      <div className="cw-req-claim">
        <span className="cw-req-name">{r.name}</span>
        <span className={`verdict verdict--${r.verdict}`}>{VERDICT[r.verdict].label}</span>
        <button
          type="button" aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} evidence for ${r.name}`} onClick={() => setOpen((v) => !v)}
          className="cw-req-toggle"
        >
          {open ? "Hide evidence" : "Show evidence"}
        </button>
      </div>
      <div>
      {r.note && <div style={{ color: "var(--text-2)", marginBottom: "8px", overflowWrap: "anywhere" }}>{r.note}</div>}
      {/* a rating with no note is the interviewer's view, beside the assistant's read; it settles nothing. */}
      {r.ratings.filter((x) => x.counts === false && !x.note).map((x, i) => (
        <div key={`unnoted-${i}`} style={{ fontSize: "13px", color: "var(--text-2)", marginBottom: "8px" }}>
          {x.interviewer} rated this {x.rating} of 4, no note.
        </div>
      ))}
      {r.discussed_not_shown && (
        // The interview covered it without showing it. The assistant says so; nothing moves.
        <div className="cw-req-discussed" style={{ display: "flex", gap: "6px", alignItems: "baseline", fontSize: "13px", color: "var(--text-2)", marginBottom: "8px" }}>
          <AssistantGlyph />
          <span>Discussed in the interview, not shown. I don&apos;t count that against them.</span>
        </div>
      )}
      {open && <Sources r={r} unread={unread} />}
      </div>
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
        <div key={title as string} className="evidence-group">
          <h4>{title as string}</h4>
          {(rows as Row[]).map((r) => <RequirementRow key={r.requirement_id} r={r} openEvidence={openEvidence} unread={unread} />)}
        </div>
      ))}
    </section>
  );
}
