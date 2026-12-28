"use client";

/** Place, work mode, employment type and pay, as candidates will see them (F-08, F-15). */

import { jobLabel } from "@/lib/job-labels";

export interface JobFacts { location: string; workMode: string; employmentType: string; pay: string }

const WORK_MODES = ["onsite", "hybrid", "remote"];
const EMPLOYMENT = ["full_time", "part_time", "contract", "internship", "temporary"];

function Choice({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  // A value saved before this list existed is kept, not silently blanked.
  const all = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <label className="job-fact">
      {label}
      <select className="form-control" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not stated</option>
        {all.map((v) => <option key={v} value={v}>{jobLabel(v)}</option>)}
      </select>
    </label>
  );
}

export function JobFactsFields({ value, onChange }: { value: JobFacts; onChange: (patch: Partial<JobFacts>) => void }) {
  return (
    <div className="job-facts">
      <label className="job-fact">
        Location
        <input className="form-control" value={value.location} maxLength={200} placeholder="City or region" onChange={(e) => onChange({ location: e.target.value })} />
      </label>
      <Choice label="Work mode" value={value.workMode} options={WORK_MODES} onChange={(workMode) => onChange({ workMode })} />
      <Choice label="Employment type" value={value.employmentType} options={EMPLOYMENT} onChange={(employmentType) => onChange({ employmentType })} />
      <label className="job-fact">
        Pay
        <input className="form-control" value={value.pay} maxLength={120} placeholder="e.g. £85,000–105,000 a year" onChange={(e) => onChange({ pay: e.target.value })} />
      </label>
    </div>
  );
}
