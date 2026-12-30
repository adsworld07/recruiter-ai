"use client";

/** "Done by the assistant" (B-15): what it did this week without being asked, on one
 * role or across all of them. Nothing on this list reached a candidate unapproved. */

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import * as api from "@/lib/api";
import { when } from "@/components/journey/message-card";
import { AssistantGlyph } from "@/components/assistant-glyph";

const FEW = 5;

export function DoneByAssistant({ hiringGoalId }: { hiringGoalId?: string }) {
  const [rows, setRows] = useState<api.DoneByAssistant[]>([]);
  const [all, setAll] = useState(false);
  const id = useId();
  useEffect(() => {
    let live = true;
    (hiringGoalId ? api.listDoneByAssistant(hiringGoalId) : api.listDoneByAssistant()).then((r) => live && setRows(r), () => undefined);
    return () => { live = false; };
  }, [hiringGoalId]);
  if (rows.length === 0) return null;
  return (
    <section aria-labelledby={id}>
      <div className="section-head">
        <div className="section-head-left">
          <h2 id={id} className="block-title">Done by the assistant this week</h2>
          <span className="section-count">{rows.length}</span>
        </div>
      </div>
      <div className="list-card">
        {(all ? rows : rows.slice(0, FEW)).map((r) => (
          <Link key={r.id} href={`/goals/${r.hiring_goal_id}?tab=candidates&candidate=${r.application_id}`} className="list-row">
            <div className="list-row-main">
              {/* What the assistant did leads with its glyph; a row the record can't attribute to it has none. */}
              {r.actor === "twin" ? (
                <span className="list-row-title done-by-assistant-text assistant-did"><AssistantGlyph /><span>{r.text}</span></span>
              ) : (
                <span className="list-row-title">{r.text}</span>
              )}
              <span className="list-row-meta">
                <span>{r.candidate_name ?? "Unnamed candidate"}</span>
                {!hiringGoalId && <span className="dot">{r.role_title}</span>}
                <span className="dot">{when(r.at)}</span>
              </span>
            </div>
          </Link>
        ))}
      </div>
      {rows.length > FEW && (
        <div style={{ marginTop: 12, textAlign: "right" }}>
          <button type="button" className="text-link" style={{ background: "none", border: "none", cursor: "pointer", padding: 0 }} aria-expanded={all} onClick={() => setAll((v) => !v)}>
            {all ? "Show fewer" : `Show all ${rows.length}`}
          </button>
        </div>
      )}
    </section>
  );
}
