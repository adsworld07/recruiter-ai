"use client";

import { PoweredBy } from "@/components/brand-mark";
import { FormEvent, Fragment, useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { Texture } from "@/components/texture";

import { deserializeJD } from "@/lib/jd-serializer";
import { jobLabel } from "@/lib/job-labels";
import { CandidatePrivacyNotice } from "@/components/candidate-privacy-notice";
import { BrandLabel } from "@/components/ui/brand-logo";

export interface PublicJobViewProps {
  job: {
    public_title: string;
    public_description: string;
    location?: string | null;
    work_mode?: string | null;
    employment_type?: string | null;
    pay?: string | null;
    is_closed?: boolean;
    slug?: string;
    application_form?: any[] | null;
    organization_name?: string | null;
    company_name?: string | null;
    hiring_through?: string | null;
  };
  previewMode?: boolean;
}

/** " (cv.pdf, Mar 2026)" for the resume already on file, or "" when nothing is known about it. */
function onFileLabel(v: api.PublicInvitationView | null): string {
  if (!v?.resume_file_name) return "";
  const when = v.resume_added_at
    ? `, ${new Date(v.resume_added_at).toLocaleDateString(undefined, { month: "short", year: "numeric" })}`
    : "";
  return ` (${v.resume_file_name}${when})`;
}

export function PublicJobView({ job, previewMode = false }: PublicJobViewProps) {
  const company = job.company_name || job.organization_name;
  // Application form state
  const [name, setName] = useState("");
  // G-13 honeypot: never shown to people; bots that fill every field reveal themselves.
  const [website, setWebsite] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [phoneLeft, setPhoneLeft] = useState(false);
  const digits = phone.replace(/\D/g, "").length;
  // A question, never a block: a phone number is optional.
  const shortPhone = phoneLeft && phone.trim() !== "" && digits < 8;
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [file, setFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  
  // D35: invited from "People you know": the resume they sent before is on file,
  // so uploading one is optional. Asked once; any failure just means "attach one".
  const [onFile, setOnFile] = useState<api.PublicInvitationView | null>(null);
  useEffect(() => {
    if (previewMode || !job.slug || typeof window === "undefined") return;
    const invite = new URLSearchParams(window.location.search).get("invite");
    if (!invite) return;
    let cancelled = false;
    api
      .getPublicInvitation(job.slug, invite)
      .then((v) => !cancelled && setOnFile(v.resume_on_file ? v : null))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [job.slug, previewMode]);
  const resumeOptional = !!onFile?.resume_on_file;
  const missingResume = !file && !resumeOptional;

  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (previewMode) return;
    
    if (!name.trim()) {
      setSubmitError("Please provide your full name.");
      return;
    }
    if (!email.trim()) {
      setSubmitError("Please provide your email address.");
      return;
    }
    if (missingResume) {
      setSubmitError("Add your resume (PDF or DOCX).");
      return;
    }

    // Validate required custom fields
    if (job.application_form && Array.isArray(job.application_form)) {
      for (const field of job.application_form) {
        if (field.required) {
          const val = answers[field.id];
          if (val === undefined || val === null || String(val).trim() === "") {
            setSubmitError(`Please answer required question: "${field.label || 'Question'}"`);
            return;
          }
        }
      }
    }

    const targetSlug =
      job.slug ||
      (typeof window !== "undefined"
        ? window.location.pathname.split("/").filter(Boolean).pop()
        : undefined);

    if (!targetSlug) {
      setSubmitError("Unable to submit application: missing job identifier. Please refresh the page and try again.");
      return;
    }

    setSubmitError(null);
    setSubmitting(true);

    try {
      await api.applyToPublicJob(
        targetSlug,
        {
          name: name.trim(),
          email: email.trim(),
          phone: phone.trim() || undefined,
          linkedin_url: linkedinUrl.trim() || undefined,
          answers: Object.keys(answers).length > 0 ? answers : undefined,
          website: website || undefined,
          // D31: which site sent this applicant (LinkedIn, Indeed, Naukri ...).
          src:
            typeof window !== "undefined"
              ? new URLSearchParams(window.location.search).get("src") || undefined
              : undefined,
          // D32: the invitation this person was sent, so applying completes the
          // same record rather than creating a second one.
          invite:
            typeof window !== "undefined"
              ? new URLSearchParams(window.location.search).get("invite") || undefined
              : undefined,
        },
        file
      );
      setSuccess(true);
    } catch (err: any) {
      setSubmitError(err.message || "Failed to submit application.");
    } finally {
      setSubmitting(false);
    }
  };

  const jdData = deserializeJD(job.public_description);

  const facts = ([
    ["Location", job.location],
    ["Work style", job.work_mode && jobLabel(job.work_mode)],
    ["Type", job.employment_type && jobLabel(job.employment_type)],
    ["Pay", job.pay],
  ] as const).filter((f): f is [typeof f[0], string] => Boolean(f[1]));

  // Standalone, this is the page's main region; as a preview it sits inside another page's main.
  const Root = previewMode ? "div" : "main";

  return (
    <>
    {!previewMode && <div className="public-art" style={{ height: "120px" }}><Texture tone="stone" /></div>}
    <Root className={`job${previewMode ? " job--preview" : ""}`}>
      <div className="job-head">
        {/* D31: someone arriving from LinkedIn or a forwarded link sees who is hiring first. */}
        {company && (
          <p className="job-company">
            {company.charAt(0).toUpperCase() + company.slice(1)}
            {job.hiring_through && <span>Hiring through {job.hiring_through}</span>}
          </p>
        )}
        <h1>{job.public_title || "Untitled Role"}</h1>
      </div>

      <div className="job-key">
        {facts.length > 0 && (
          <dl>
            {facts.map(([label, value]) => (
              <Fragment key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </Fragment>
            ))}
          </dl>
        )}
        {job.is_closed ? (
          <p role="status" className="notice error">This position is no longer accepting applications.</p>
        ) : !previewMode && !success && (
          <a href="#apply" className="btn btn-primary btn-lg btn-full">Apply now</a>
        )}
      </div>

      <div className="job-body">
        {jdData.intro && <p className="job-text" style={{ marginBottom: "32px" }}>{jdData.intro}</p>}
        {([
          ["About the Company", jdData.companyContext],
          ["About the role", jdData.about],
          ["What you'll do", jdData.responsibilities],
          ["What we're looking for", jdData.expectations],
          ["Nice-to-have", jdData.niceToHave],
        ] as const).map(([title, text]) => text && (
          <section key={title}>
            <h2>{title}</h2>
            <div className="job-text">{text}</div>
          </section>
        ))}
        {jdData.skills && (
          <section>
            <h2>Skills</h2>
            <div className="job-skills">
              {jdData.skills.split(/[\n,]/).map(s => s.trim().replace(/^[-•]\s*/, '')).filter(s => s.length > 0).map((skill, idx) => (
                <span key={idx}>{skill}</span>
              ))}
            </div>
          </section>
        )}

        {/* Fallback if all structured fields are empty (e.g. not serialized through our new format) */}
        {(!jdData.about && !jdData.responsibilities && !jdData.expectations && !jdData.niceToHave && !jdData.skills) && (
          <section className="job-text">{job.public_description || "Description will appear here."}</section>
        )}

        {/* Application Form */}
        {!job.is_closed && (
          <div id="apply" className="job-apply" style={previewMode ? { opacity: 0.6, pointerEvents: "none" } : undefined}>
            <h2>Apply for this role</h2>

            {success ? (
              <div role="status" className="public-panel">
                <div style={{ fontSize: "20px", fontWeight: 500, marginBottom: "4px" }}>Application received</div>
                <p>Thank you for applying. We&apos;ll be in touch soon.</p>
              </div>
            ) : (
              <form onSubmit={handleSubmit}>
                {/* Honeypot (G-13): visually hidden and skipped by assistive tech and keyboard. */}
                <div
                  aria-hidden="true"
                  style={{ position: "absolute", left: "-10000px", top: "auto", width: "1px", height: "1px", overflow: "hidden" }}
                >
                  <label htmlFor="website">Website</label>
                  <input
                    id="website"
                    name="website"
                    type="text"
                    tabIndex={-1}
                    autoComplete="off"
                    value={website}
                    onChange={(e) => setWebsite(e.target.value)}
                  />
                </div>
                {submitError && (
                  <div role="alert" className="notice error" style={{ marginBottom: "24px" }}>
                    {submitError}
                  </div>
                )}

                <div className="job-field">
                  <label htmlFor="fullName">Full name</label>
                  <input
                    id="fullName"
                    type="text"
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="form-input"
                  />
                </div>

                <div className="job-field">
                  <label htmlFor="emailAddr">Email</label>
                  <input
                    id="emailAddr"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="form-input"
                  />
                </div>

                <div className="job-field">
                  <label htmlFor="phoneNumber">
                    Phone
                  </label>
                  <input
                    id="phoneNumber"
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    onBlur={() => setPhoneLeft(true)}
                    aria-describedby={shortPhone ? "phoneHint" : undefined}
                    placeholder="With country code"
                    className="form-input"
                  />
                  {shortPhone && (
                    <span id="phoneHint" role="status" style={{ fontSize: "13px", color: "var(--color-warning)" }}>
                      This looks too short. Please check it.
                    </span>
                  )}
                </div>

                <div className="job-field">
                  <label htmlFor="linkedinProfile">
                    <BrandLabel brand="linkedin">LinkedIn profile</BrandLabel>
                  </label>
                  <input
                    id="linkedinProfile"
                    type="url"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    placeholder="https://linkedin.com/in/username"
                    className="form-input"
                  />
                </div>

                {/* Custom Application Form Questions */}
                {job.application_form && Array.isArray(job.application_form) && job.application_form.length > 0 && (
                  <div>
                    {job.application_form.map((field: any, idx: number) => {
                      const fieldId = `custom-field-${field.id || idx}`;

                      return (
                        <div key={field.id || idx} className="job-field">
                          <label 
                            htmlFor={fieldId}
                          >
                            <span>
                              {field.label || `Question ${idx + 1}`}
                              {field.required && <span style={{ color: "var(--color-danger)", marginLeft: "4px" }}>*</span>}
                            </span>
                            {field.required ? (
                              <small>Required</small>
                            ) : (
                              <small>Optional</small>
                            )}
                          </label>

                          {field.type === "long_text" ? (
                            <textarea
                              id={fieldId}
                              rows={3}
                              required={field.required}
                              value={answers[field.id] || ""}
                              onChange={(e) => setAnswers(prev => ({ ...prev, [field.id]: e.target.value }))}
                              placeholder="Your answer"
                              className="form-input"
                            />
                          ) : field.type === "number" ? (
                            <input
                              id={fieldId}
                              type="number"
                              required={field.required}
                              value={answers[field.id] || ""}
                              onChange={(e) => setAnswers(prev => ({ ...prev, [field.id]: e.target.value }))}
                              placeholder="0"
                              className="form-input"
                            />
                          ) : field.type === "mcq" ? (
                            <select
                              id={fieldId}
                              required={field.required}
                              value={answers[field.id] || ""}
                              onChange={(e) => setAnswers(prev => ({ ...prev, [field.id]: e.target.value }))}
                              className="form-input"
                            >
                              <option value="">Select an option...</option>
                              {(field.options || []).map((opt: string, optIdx: number) => (
                                <option key={optIdx} value={opt}>
                                  {opt}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <input
                              id={fieldId}
                              type="text"
                              required={field.required}
                              value={answers[field.id] || ""}
                              onChange={(e) => setAnswers(prev => ({ ...prev, [field.id]: e.target.value }))}
                              placeholder="Your answer"
                              className="form-input"
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                <div className="job-field">
                  <label htmlFor="resume-upload">
                    Resume{resumeOptional ? " (optional)" : ""}
                  </label>
                  {resumeOptional && (
                    <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "0 0 6px" }}>
                      {file
                        ? "We'll use the resume you're uploading now instead of the one you sent before."
                        : `We'll use the resume you sent us before${onFileLabel(onFile)}. If it has changed, upload a newer one.`}
                    </p>
                  )}
                  <div id="resume-restrictions" style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginBottom: "8px" }}>
                    PDF or DOCX, up to 10 MB
                  </div>
                  <div 
                    role="button"
                    tabIndex={0}
                    // Named by what it shows (WCAG 2.5.3); the file limits are read as its description.
                    aria-describedby="resume-restrictions"
                    className="public-drop"
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => {
                      e.preventDefault();
                      if (e.dataTransfer.files.length > 0) setFile(e.dataTransfer.files[0]);
                    }}
                    onClick={() => fileInputRef.current?.click()}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        fileInputRef.current?.click();
                      }
                    }}
                  >
                    {file ? (
                      <div>
                        <div style={{ fontWeight: 500, color: "var(--color-text-primary)", fontSize: "14px" }}>{file.name}</div>
                        <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "4px" }}>
                          {(file.size / (1024 * 1024)).toFixed(2)} MB • Click or press Enter to change file
                        </div>
                      </div>
                    ) : (
                      <div>
                        <div style={{ color: "var(--color-text-primary)", fontSize: "14px", fontWeight: 500 }}>
                          {resumeOptional ? "Upload a newer resume" : "Choose a resume or drop it here"}
                        </div>
                                              </div>
                    )}
                    <input
                      id="resume-upload"
                      ref={fileInputRef}
                      type="file"
                      accept=".pdf,.docx"
                      aria-describedby="resume-restrictions"
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => {
                        if (e.target.files && e.target.files.length > 0) {
                          setFile(e.target.files[0]);
                        }
                      }}
                      style={{ display: "none" }}
                    />
                  </div>
                </div>

                <CandidatePrivacyNotice employer={job.organization_name} />

                <button
                  type="submit"
                  disabled={submitting || (!previewMode && (!name || !email || missingResume))}
                  className="btn btn-primary btn-lg btn-full"
                >
                  {submitting ? "Submitting…" : "Submit application"}
                </button>
              </form>
            )}
          </div>
        )}
      </div>
    </Root>
    {!previewMode && <div className="public-footer"><PoweredBy /></div>}
    </>
  );
}
