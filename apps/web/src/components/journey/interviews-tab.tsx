"use client";

/**
 * The candidate's Interviews tab. While nothing exists yet (no interview, no
 * feedback, no request for feedback, no note) it is one next step, Schedule an
 * interview, with the other ways in one click away. Each opens the full tab
 * with that form already showing. Once anything exists, the full tab shows.
 */

import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";
import { InterviewsPanel } from "./interviews-panel";
import { FeedbackPanel } from "./feedback-panel";

type Start = "schedule" | "feedback" | "ask" | "note";

export function InterviewsTab({ applicationId, hiringGoalId, onChanged, refreshKey = 0, openForm = 0 }: {
  applicationId: string; hiringGoalId?: string; onChanged?: () => void; refreshKey?: number;
  /** Goes up each time the bar's "Schedule interview" is pressed: the form opens at once. */
  openForm?: number;
}) {
  // null while finding out; any failure shows the full tab.
  const [empty, setEmpty] = useState<boolean | null>(null);
  const [start, setStart] = useState<Start | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let live = true;
    Promise.allSettled([
      api.listInterviews(applicationId), api.listFeedback(applicationId),
      api.listNotes(applicationId), sapi.listFeedbackRequests(applicationId),
    ]).then((r) => {
      if (!live) return;
      setEmpty(r.every((x) => x.status === "fulfilled" && Array.isArray(x.value) && x.value.length === 0));
    });
    return () => { live = false; };
  }, [applicationId, refreshKey]);

  const asked = useRef(openForm);
  useEffect(() => {
    if (openForm === asked.current) return;
    asked.current = openForm;
    setStart("schedule");
  }, [openForm]);

  // The button pressed is gone: move focus into the form it opened.
  useEffect(() => {
    if (!start) return;
    const t = setTimeout(() => {
      // A form that already put the cursor where it belongs (the meeting link) keeps it.
      if (box.current?.contains(document.activeElement)) return;
      box.current?.querySelector<HTMLElement>("input:not([type=file]):not([type=checkbox]):not([type=hidden]), textarea, select")?.focus();
    }, 50);
    return () => clearTimeout(t);
  }, [start]);

  if (empty === null) return null;

  if (empty && !start) {
    return (
      <section aria-labelledby="cw-iv-empty-title" className="cw-iv-empty">
        <h3 id="cw-iv-empty-title" className="cw-iv-empty-title">Interviews</h3>
        <p className="cw-iv-empty-text">Nothing yet. I draft each invitation for you to approve.</p>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setStart("schedule")}>
          Schedule an interview
        </button>
        <p className="cw-iv-empty-more">
          <span>Or</span>
          <button type="button" className="cw-iv-link" onClick={() => setStart("feedback")}>Add feedback</button>
          <button type="button" className="cw-iv-link" onClick={() => setStart("ask")}>Ask for feedback by link</button>
          <button type="button" className="cw-iv-link" onClick={() => setStart("note")}>Add a note or transcript</button>
        </p>
      </section>
    );
  }

  return (
    <div ref={box}>
      <InterviewsPanel applicationId={applicationId} hiringGoalId={hiringGoalId} onChanged={onChanged} startCreating={start === "schedule"} openForm={openForm} refreshKey={refreshKey} />
      <FeedbackPanel
        applicationId={applicationId} refreshKey={refreshKey}
        start={start === "feedback" || start === "ask" || start === "note" ? start : undefined}
      />
    </div>
  );
}
