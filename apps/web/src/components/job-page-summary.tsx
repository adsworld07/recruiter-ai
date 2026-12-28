"use client";

/** The job page as candidates will see it, checked before a role goes live.
 *  A copied role starts here, so its old place and pay are in plain sight. */

import { useState } from "react";
import type { HiringGoalOut } from "@/lib/api";
import { jobLabel } from "@/lib/job-labels";
import { RoleClient } from "@/components/hiring-workspace/role-client";
import { JobPageEditor } from "@/components/hiring-workspace/job-page-editor";
import { Button } from "@/components/ui/button";

export function JobPageSummary({ goal, onSaved }: { goal: HiringGoalOut; onSaved: (goal: HiringGoalOut) => void }) {
  const [editing, setEditing] = useState(false);
  const job = goal.public_job;
  if (!job) return null;
  const facts: [string, string][] = [
    ["Location", job.location ?? ""], ["Work mode", jobLabel(job.work_mode)],
    ["Employment type", jobLabel(job.employment_type)], ["Pay", job.pay ?? ""],
  ];
  return (
    <section className="job-page-summary" aria-labelledby="job-page-summary-title">
      <div className="job-page-summary-head">
        <h3 id="job-page-summary-title" className="eyebrow">Job page</h3>
        <Button size="small" variant="ghost" onClick={() => setEditing(true)}>Edit job page</Button>
      </div>
      <strong>{job.public_title}</strong>
      <div style={{ margin: "8px 0" }}><RoleClient goal={goal} onChanged={onSaved} /></div>
      <dl>
        {facts.map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value || "Not stated"}</dd></div>
        ))}
      </dl>
      <details>
        <summary>Read the job description</summary>
        <p>{job.public_description}</p>
      </details>
      {editing && (
        <JobPageEditor goal={goal} onCancel={() => setEditing(false)} onSaved={(g) => { setEditing(false); onSaved(g); }} />
      )}
    </section>
  );
}
