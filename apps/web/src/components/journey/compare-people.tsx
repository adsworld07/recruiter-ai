"use client";

/** Two to four people side by side (B-09). Facts per requirement; the choice stays with the recruiter. */

import { useEffect, useState } from "react";
import { Cited } from "@/components/cited";
import { Modal } from "@/components/ui/modal";
import * as api from "@/lib/api";
import { VERDICT } from "./candidate-story";
import { PAY_FIELDS } from "./pay-line";

type Row = api.CandidateStory["requirements"][0];
const cell: React.CSSProperties = { padding: "10px 12px 10px 0", verticalAlign: "top", textAlign: "left", fontSize: "13px", minWidth: "170px" };

const shorten = (s: string) => (s.length > 180 ? `${s.slice(0, 179)}…` : s);

function why(r: Row): string | null {
  const said = r.said.find((s) => s.difference) ?? r.said[0];
  if (r.verdict === "mixed" && said?.difference) return `Said “${said.quote}”. ${said.difference}`;
  if (r.ratings.length) return r.ratings.map((x) => `${x.interviewer}: ${x.label}`).join(", ");
  if (said) return `Said “${said.quote}”`;
  if (r.note) return r.note;
  return [...r.resume.slice(0, 1), ...r.answers.slice(0, 1).map((a) => `Answered “${a}”`)].join(" · ") || null;
}

/** The resume's own line, when that is all the verdict rests on. */
const quoted = (r: Row) => !r.said.length && !r.ratings.length && !r.note && !r.answers.length && r.resume.length > 0;

export function ComparePeople({ hiringGoalId, ids, onClose, onOpen }: {
  hiringGoalId: string; ids: string[]; onClose: () => void; onOpen: (applicationId: string) => void;
}) {
  const [people, setPeople] = useState<(api.CandidateStory & api.NamedPerson)[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = ids.join(",");
  useEffect(() => {
    let live = true;
    api.comparePeople(hiringGoalId, key.split(","))
      .then((res) => live && setPeople(res.people))
      .catch((err) => live && setError(err instanceof Error ? err.message : "Couldn't load them. Try again."));
    return () => { live = false; };
  }, [hiringGoalId, key]);

  return (
    <Modal title="Side by side" onClose={onClose} width={1080}>
      {error && <p role="alert" style={{ color: "var(--danger)", fontSize: "14px" }}>{error}</p>}
      {!people && !error && <p role="status" style={{ fontSize: "14px", color: "var(--text-2)" }}>Loading…</p>}
      {people && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th scope="col" style={{ ...cell, color: "var(--text-3)", fontWeight: 500 }}>Requirement</th>
                {people.map((p) => (
                  <th key={p.application_id} scope="col" style={cell}>
                    <div style={{ fontSize: "15px", fontWeight: 500 }}>{p.name}</div>
                    <button
                      type="button" aria-label={`Open ${p.name}`} onClick={() => onOpen(p.application_id)}
                      style={{ background: "none", border: "none", padding: "4px 0", fontSize: "13px", color: "var(--action)", textDecoration: "underline", cursor: "pointer" }}
                    >
                      Open
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {people[0].requirements.map((r) => (
                <tr key={r.requirement_id} style={{ borderTop: "1px solid var(--rule)" }}>
                  <th scope="row" style={{ ...cell, fontWeight: 500 }}>
                    {r.name}
                    {r.importance === "must_have" && <div style={{ fontSize: "12px", fontWeight: 400, color: "var(--text-3)" }}>Must-have</div>}
                  </th>
                  {people.map((p) => {
                    const mine = p.requirements.find((x) => x.requirement_id === r.requirement_id);
                    const because = mine && why(mine);
                    return (
                      <td key={p.application_id} style={cell}>
                        <span className={`verdict verdict--${mine?.verdict ?? "open"}`}>{VERDICT[mine?.verdict ?? "open"].label}</span>
                        {because && (
                          <div style={{ color: "var(--text-2)", marginTop: "2px", overflowWrap: "anywhere" }}>
                            {quoted(mine!) ? <Cited>{shorten(because)}</Cited> : shorten(because)}
                          </div>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {PAY_FIELDS.map((f) => (
                <tr key={f.key} style={{ borderTop: "1px solid var(--rule)" }}>
                  <th scope="row" style={{ ...cell, fontWeight: 500 }}>{f.label}</th>
                  {people.map((p) => (
                    <td key={p.application_id} style={cell} title={p.pay?.[f.key]?.quote ?? undefined}>
                      {(p.pay?.[f.key] ?? (f.key === "notice_period" ? null : p.pay?.mentioned))?.text ?? <span style={{ color: "var(--text-3)" }}>Not stated</span>}
                    </td>
                  ))}
                </tr>
              ))}
              <tr style={{ borderTop: "1px solid var(--rule)" }}>
                <th scope="row" style={{ ...cell, fontWeight: 500 }}>Interviewers recommend</th>
                {people.map((p) => (
                  <td key={p.application_id} style={cell}>
                    {p.recommendations.length ? p.recommendations.map((x, i) => <div key={i}>{x.interviewer}: {x.recommendation}</div>)
                      : <span style={{ color: "var(--text-3)" }}>No feedback yet</span>}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
          <p style={{ fontSize: "13px", color: "var(--text-3)", margin: "12px 0 0" }}>
            From each resume, answer, interview rating and transcript on record. The choice is yours.
          </p>
        </div>
      )}
    </Modal>
  );
}
