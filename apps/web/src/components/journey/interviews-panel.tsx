"use client";

/**
 * Interviews for one candidate (D26, D28).
 *
 * The recruiter offers times; the candidate picks one from a link in an
 * invitation the recruiter approved, or the recruiter records a time agreed
 * another way. Offered times are never shown as a confirmed interview.
 *
 * When the interviewer has connected a calendar (Settings → Calendar), "Find
 * free times" suggests open times from it, and a confirmed interview is added
 * to it. The candidate is never invited by the calendar: they already have
 * the time from Recruiter AI.
 */

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { interviewName } from "@/lib/interview-type";
import { joinNames } from "@/lib/join-names";
import { placeZone, zoneCity } from "@/lib/place-zone";
import { MessageCard, TRANSIENT, btn, card, inputStyle, when } from "./message-card";
import { useCandidateMessages } from "./candidate-messages-panel";
import { InterviewEmails } from "./interview-emails";

const STATUS_COPY: Record<api.InterviewStatus, { label: string; tone: string; help: string }> = {
  draft: { label: "Draft", tone: "var(--color-warning)", help: "Times offered, invitation not sent. Approve the invitation below to send it." },
  proposed: { label: "Proposed", tone: "var(--color-text-primary)", help: "Invitation approved. Waiting for the candidate to choose a time." },
  confirmed: { label: "Confirmed", tone: "var(--color-success)", help: "" },
  completed: { label: "Completed", tone: "var(--color-text-secondary)", help: "" },
  cancelled: { label: "Cancelled", tone: "var(--color-text-tertiary)", help: "" },
  rescheduled: { label: "Rescheduled", tone: "var(--color-text-tertiary)", help: "Replaced by newer times." },
};

const TYPES = ["First interview", "Phone screen", "Technical", "Hiring manager", "Culture and values", "Final"];

// Browsers still report some zones by their legacy names (Chromium: "Asia/Calcutta").
const LEGACY_ZONES: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Asia/Rangoon": "Asia/Yangon",
  "Europe/Kiev": "Europe/Kyiv",
};
const COMMON_ZONES = ["Asia/Kolkata", "UTC", "Asia/Dubai", "Asia/Singapore", "Europe/London", "America/New_York", "America/Los_Angeles"];
const canonicalZone = (z: string) => LEGACY_ZONES[z] ?? z;

export function zones(): string[] {
  let all: string[] = [];
  try {
    all = (Intl as unknown as { supportedValuesOf(k: string): string[] }).supportedValuesOf("timeZone");
  } catch {
    all = [];
  }
  return [...new Set([...COMMON_ZONES, ...all.map(canonicalZone)])];
}

export function browserZone(): string {
  try {
    return canonicalZone(Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata");
  } catch {
    return "Asia/Kolkata";
  }
}

const label: React.CSSProperties = { display: "block", fontSize: "12px", color: "var(--color-text-secondary)", margin: "8px 0 3px" };

const OTHER = "other";

/** Workspace members and their calendars: undefined while loading, null if unavailable. */
export function useCalendarStatus(): api.CalendarStatusOut | null | undefined {
  const [status, setStatus] = useState<api.CalendarStatusOut | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    api.getCalendarStatus().then((s) => live && setStatus(s)).catch(() => live && setStatus(null));
    return () => {
      live = false;
    };
  }, []);
  return status;
}

/** "Tue 5 Jan", from a date-and-time field's own value. */
function dayOf(local: string): string {
  return new Date(`${local.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).replace(",", "");
}

function FreeTimes({
  applicationId,
  interviewerIds,
  duration,
  tz,
  offered,
  onPick,
}: {
  applicationId: string;
  interviewerIds: string[];
  duration: number;
  tz: string;
  offered: string[];
  /** Pressed once it is offered; pressed again it is taken back. */
  onPick: (slot: api.FreeTimeSlot) => void;
}) {
  const [result, setResult] = useState<{ tz: string; found: api.FreeTimesOut } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  const ids = interviewerIds.join(",");

  const find = useCallback(async () => {
    const mine = ++latest.current;
    setBusy(true);
    setError(null);
    try {
      const found = await api.findFreeTimes(applicationId, { interviewer_user_ids: ids.split(","), duration_minutes: duration, timezone: tz, days: 7 });
      if (mine === latest.current) setResult({ tz, found });
    } catch (err) {
      if (mine === latest.current) setError(err instanceof Error ? err.message : "Could not read the calendar.");
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  }, [applicationId, ids, duration, tz]);
  // Reading busy times changes nothing, so the free times are there when the form
  // opens, and are read again when the length or the time zone changes: what is
  // on view always matches the fields above it.
  useEffect(() => { void find(); }, [find]);

  // Times read for another zone would be picked as the wrong moment.
  const shown = result?.tz === tz ? result.found : null;
  const days = [...new Set(shown?.slots.map((s) => s.local.slice(0, 10)))];
  const mine = browserZone();
  return (
    <div style={{ margin: "4px 0 10px" }}>
      <button type="button" style={btn(false)} disabled={busy} onClick={() => void find()}>
        {busy ? "Reading the calendar…" : shown ? "Find free times again" : "Find free times"}
      </button>
      {error && <div role="alert" style={{ color: "var(--color-danger)", fontSize: "13px", marginTop: "6px" }}>{error}</div>}
      {shown && (
        <div style={{ marginTop: "8px" }}>
          <div style={{ fontSize: "12px", color: "var(--color-text-secondary)", marginBottom: "6px" }}>{shown.message}</div>
          {days.map((day) => (
            <div key={day} role="group" aria-label={dayOf(day)} style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center", marginBottom: "6px" }}>
              <span aria-hidden="true" style={{ fontSize: "13px", minWidth: "84px" }}>{dayOf(day)}</span>
              {shown.slots.filter((s) => s.local.startsWith(day)).map((s) => {
                const added = offered.includes(s.local);
                return (
                  <button
                    key={s.start}
                    type="button"
                    aria-pressed={added}
                    aria-label={s.label}
                    onClick={() => onPick(s)}
                    style={{ ...btn(false), fontWeight: 500, fontVariantNumeric: "tabular-nums", borderColor: added ? "var(--color-success)" : "var(--color-border)" }}
                  >
                    {added ? "✓ " : ""}{s.local.slice(11)}
                    {tz !== mine && <span style={{ fontWeight: 400, color: "var(--color-text-secondary)" }}> · {localTime(s.start, mine).slice(11)} for you</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Someone already on this role, by the name the recruiter gave them. */
export interface Contact { name: string; email: string }
const FIRST_NAMES = ["First interview", "Second interview", "Third interview"];

interface Extra { who: string; name: string; email: string }
const MAX_EXTRA = 4;

/** The round after the last one this person has had. */
function nextRound(rounds: api.PlanStep[], done: string[]): string {
  return rounds.find((r) => r.id && !done.includes(r.id))?.id ?? "";
}

/** A UTC instant as the date-and-time field writes it, in the interview's own time zone. */
function localTime(iso: string, timeZone: string): string {
  return new Date(iso).toLocaleString("sv-SE", { timeZone }).slice(0, 16).replace(" ", "T");
}

export function InterviewForm({
  applicationId,
  initial,
  keepTimes = false,
  rounds = [],
  doneRounds = [],
  earlier = 0,
  rolePlace = null,
  contacts = [],
  submitLabel,
  onSubmit,
  onCancel,
}: {
  applicationId: string;
  initial?: api.InterviewOut;
  /** Start from the offered times too: correcting a draft rather than replacing an interview. */
  keepTimes?: boolean;
  /** B-07: the role's interview plan, and the rounds this person already has. */
  rounds?: api.PlanStep[];
  doneRounds?: string[];
  /** How many interviews this person has already had or been offered. */
  earlier?: number;
  /** Where the role is: its time zone is where the times start. */
  rolePlace?: string | null;
  /** The clients this role was shared with, so a name already known isn't typed twice. */
  contacts?: Contact[];
  submitLabel: string;
  onSubmit: (data: api.InterviewIn) => Promise<void>;
  onCancel: () => void;
}) {
  const { user } = useAuth();
  const calendar = useCalendarStatus();
  const members = calendar?.members ?? [];
  const [round, setRound] = useState(initial ? (initial.plan_step ?? "") : nextRound(rounds, doneRounds));
  const step = rounds.find((r) => r.id === round) ?? null;
  const start = initial ?? (step && {
    interview_type: step.name, duration_minutes: step.duration_minutes, interviewer_user_id: step.interviewer_user_id,
    interviewer_name: step.interviewer_name ?? "", interviewer_email: step.interviewer_email,
  });
  const [details, setDetails] = useState(false);
  const [extras, setExtras] = useState<Extra[]>(
    (initial?.panel ?? []).map((p) => ({ who: p.user_id ?? OTHER, name: p.user_id ? "" : p.name ?? "", email: p.user_id ? "" : p.email ?? "" })));
  const [who, setWho] = useState<string | null>(start ? (start.interviewer_user_id ?? (start.interviewer_name ? OTHER : null)) : null);
  // Default to the signed-in person once the member list is known.
  const chosen = who ?? (members.some((m) => m.user_id === user?.user_id) ? user!.user_id : members.length ? OTHER : null);
  const member = members.find((m) => m.user_id === chosen) ?? null;
  const [type, setType] = useState(start?.interview_type ?? FIRST_NAMES[earlier] ?? "Further interview");
  const [name, setName] = useState(start && !start.interviewer_user_id ? start.interviewer_name : "");
  const [email, setEmail] = useState(start && !start.interviewer_user_id ? (start.interviewer_email ?? "") : "");
  const [duration, setDuration] = useState(start?.duration_minutes ?? 45);
  const roleZone = useMemo(() => placeZone(rolePlace), [rolePlace]);
  const [tz, setTz] = useState(initial?.timezone ?? roleZone ?? browserZone());
  // A new interview: the meeting link is the one thing to type, so the cursor starts there.
  const linkRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!initial) linkRef.current?.focus();
  }, [initial]);
  const [slots, setSlots] = useState<string[]>(initial && keepTimes ? initial.slots.map((s) => localTime(s.start, initial.timezone)) : [""]);
  // The moments picked from the calendar, by what the field shows for them.
  const [picked, setPicked] = useState<Record<string, string>>({});
  const changeZone = (zone: string) => {
    setTz(zone);
    // A picked time is a moment on the calendar: it stays that moment, read in the
    // new zone. A typed one is what the recruiter meant to say, so it stays as typed.
    const next = Object.fromEntries(Object.values(picked).map((at) => [localTime(at, zone), at]));
    setSlots((all) => all.map((v) => (picked[v] ? localTime(picked[v], zone) : v)));
    setPicked(next);
  };
  const pick = ({ local, start: at }: api.FreeTimeSlot) => {
    if (slots.includes(local)) {
      const rest = slots.filter((v) => v !== local);
      setSlots(rest.length ? rest : [""]);
      return;
    }
    const empty = slots.indexOf("");
    if (empty < 0 && slots.length >= 10) return;
    setSlots(empty >= 0 ? slots.map((v, j) => (j === empty ? local : v)) : [...slots, local]);
    setPicked((p) => ({ ...p, [local]: at }));
  };
  /** The address of someone already on this role, once their name is chosen. */
  const known = (who_: string) => contacts.find((c) => c.name.toLowerCase() === who_.trim().toLowerCase())?.email;
  const [link, setLink] = useState(initial?.meeting_url ?? "");
  const [place, setPlace] = useState(initial?.location ?? "");
  const [askAfter, setAskAfter] = useState(initial?.auto_feedback_request ?? true);
  const [nowhere, setNowhere] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const allZones = useMemo(zones, []);

  const pickRound = (id: string) => {
    setRound(id);
    const r = rounds.find((x) => x.id === id);
    if (!r) return;
    setType(r.name);
    setDuration(r.duration_minutes);
    setWho(r.interviewer_user_id ?? (r.interviewer_name ? OTHER : null));
    setName(r.interviewer_user_id ? "" : r.interviewer_name ?? "");
    setEmail(r.interviewer_user_id ? "" : r.interviewer_email ?? "");
  };
  const setExtra = (i: number, change: Partial<Extra>) => setExtras((xs) => xs.map((x, j) => (j === i ? { ...x, ...change } : x)));
  const others: api.Panelist[] = extras
    .map((x) => {
      const m = members.find((y) => y.user_id === x.who);
      return m ? { user_id: m.user_id, name: m.name, email: null } : { user_id: null, name: x.name.trim(), email: x.email.trim() || null };
    })
    .filter((p) => p.name);
  const readable = [member, ...extras.map((x) => members.find((m) => m.user_id === x.who))].filter((m) => m?.calendar?.status === "active").map((m) => m!.user_id);
  // A planned round is ready to go: only the times are missing.
  const brief = !!step && !details && !!(member || name.trim());

  const submit = async (withoutPlace = false) => {
    const filled = slots.filter(Boolean);
    if (!member && !name.trim()) return setError("Name the interviewer.");
    if (filled.length === 0) return setError("Offer at least one time.");
    if (!withoutPlace && !link.trim() && !place.trim()) {
      setError(null);
      return setNowhere(true);
    }
    setNowhere(false);
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        interview_type: type.trim(),
        ...(member
          ? { interviewer_user_id: member.user_id }
          : { interviewer_name: name.trim(), interviewer_email: email.trim() || null }),
        duration_minutes: duration,
        timezone: tz,
        slots: filled,
        meeting_url: link.trim() || null,
        location: place.trim() || null,
        auto_feedback_request: askAfter,
        panel: others,
        plan_step: round || null,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the interview.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      aria-label="Schedule an interview"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
      style={{ ...card, borderColor: "var(--color-border-strong)" }}
    >
      {contacts.length > 0 && <datalist id="iv-contacts">{contacts.map((c) => <option key={c.email} value={c.name}>{c.email}</option>)}</datalist>}
      {rounds.length > 0 && (
        <div style={{ marginBottom: "6px" }}>
          <label style={label} htmlFor="iv-round">Round</label>
          <select id="iv-round" value={round} onChange={(e) => pickRound(e.target.value)} style={{ ...inputStyle, maxWidth: "360px" }}>
            {rounds.map((r) => <option key={r.id} value={r.id ?? ""}>{r.name}{r.id && doneRounds.includes(r.id) ? " (already had)" : ""}</option>)}
            <option value="">Something else…</option>
          </select>
        </div>
      )}
      {brief && (
        <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "6px 0 10px" }}>
          <div>{duration} minutes with {[member?.name ?? name, ...others.map((p) => p.name)].join(", ")} · times in {tz}</div>
          {!!step?.covers_names?.length && <div>Covers {step.covers_names.join(", ")}</div>}
          <button
            type="button" onClick={() => setDetails(true)}
            style={{ background: "none", border: "none", padding: "4px 0", fontSize: "13px", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer" }}
          >
            Change details
          </button>
        </div>
      )}
      {!brief && (<>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "0 12px" }}>
        <div>
          <label style={label} htmlFor="iv-type">Interview type</label>
          <input id="iv-type" list="iv-types" value={type} onChange={(e) => setType(e.target.value)} style={inputStyle} required minLength={2} maxLength={80} />
          <datalist id="iv-types">{TYPES.map((t) => <option key={t} value={t} />)}</datalist>
        </div>
        <div>
          <label style={label} htmlFor="iv-duration">Duration</label>
          <select id="iv-duration" value={duration} onChange={(e) => setDuration(Number(e.target.value))} style={inputStyle}>
            {[...new Set([15, 30, 45, 60, 90, 120, duration])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} minutes</option>)}
          </select>
        </div>
        {members.length > 0 && (
          <div>
            <label style={label} htmlFor="iv-who">Interviewer</label>
            <select id="iv-who" value={chosen ?? OTHER} onChange={(e) => setWho(e.target.value)} style={inputStyle}>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.name}
                  {m.calendar?.status === "active" ? ` (${m.calendar.provider_label} connected)` : ""}
                </option>
              ))}
              <option value={OTHER}>Someone not in Recruiter AI…</option>
            </select>
          </div>
        )}
        {!member && calendar !== undefined && (
          <>
            <div>
              <label style={label} htmlFor="iv-name">{members.length > 0 ? "Interviewer's name" : "Interviewer"}</label>
              <input id="iv-name" list={contacts.length ? "iv-contacts" : undefined} value={name} onChange={(e) => { setName(e.target.value); setEmail((was) => known(e.target.value) ?? was); }} style={inputStyle} maxLength={120} placeholder="Name" />
            </div>
            <div>
              <label style={label} htmlFor="iv-email">Interviewer email (optional; told when a time is confirmed, and asked for feedback after)</label>
              <input id="iv-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} style={inputStyle} maxLength={320} />
            </div>
          </>
        )}
        <div>
          <label style={label} htmlFor="iv-tz">Time zone of the times below</label>
          <select id="iv-tz" value={tz} onChange={(e) => changeZone(e.target.value)} style={inputStyle}>
            {(allZones.includes(tz) ? allZones : [tz, ...allZones]).map((z) => <option key={z} value={z}>{z}</option>)}
          </select>
        </div>
      </div>

      {extras.map((x, i) => (
        <div key={i} role="group" aria-label={`Another interviewer, ${i + 2}`} style={{ display: "flex", gap: "8px", alignItems: "flex-end", flexWrap: "wrap" }}>
          {members.length > 0 && (
            <div style={{ flex: "1 1 180px" }}>
              <label style={label} htmlFor={`iv-x-${i}`}>Interviewer {i + 2}</label>
              <select id={`iv-x-${i}`} value={x.who} onChange={(e) => setExtra(i, { who: e.target.value })} style={inputStyle}>
                <option value="">Choose…</option>
                {members.filter((m) => m.user_id !== chosen).map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}
                <option value={OTHER}>Someone not in Recruiter AI…</option>
              </select>
            </div>
          )}
          {(x.who === OTHER || members.length === 0) && (
            <>
              <div style={{ flex: "1 1 150px" }}>
                <label style={label} htmlFor={`iv-xn-${i}`}>Interviewer {i + 2}&apos;s name</label>
                <input id={`iv-xn-${i}`} list={contacts.length ? "iv-contacts" : undefined} value={x.name} onChange={(e) => setExtra(i, { name: e.target.value, email: known(e.target.value) ?? x.email })} style={inputStyle} maxLength={120} />
              </div>
              <div style={{ flex: "1 1 180px" }}>
                <label style={label} htmlFor={`iv-xe-${i}`}>Interviewer {i + 2}&apos;s email</label>
                <input id={`iv-xe-${i}`} type="email" value={x.email} onChange={(e) => setExtra(i, { email: e.target.value })} style={inputStyle} maxLength={320} />
              </div>
            </>
          )}
          <button type="button" style={btn(false)} aria-label={`Remove interviewer ${i + 2}`} onClick={() => setExtras((xs) => xs.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      {extras.length < MAX_EXTRA && calendar !== undefined && (
        <button type="button" style={{ ...btn(false), marginTop: "8px" }} onClick={() => setExtras((xs) => [...xs, { who: members.length ? "" : OTHER, name: "", email: "" }])}>
          Add another interviewer
        </button>
      )}
      </>)}

      {/* Always on view: without one, nobody on the interview is told where it is. */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "0 12px" }}>
        <div>
          <label style={label} htmlFor="iv-link">Meeting link</label>
          <input id="iv-link" ref={linkRef} type="url" value={link} onChange={(e) => { setLink(e.target.value); setNowhere(false); }} style={inputStyle} maxLength={500} placeholder="https://" />
        </div>
        <div>
          <label style={label} htmlFor="iv-place">Or a place, or a phone number</label>
          <input id="iv-place" value={place} onChange={(e) => { setPlace(e.target.value); setNowhere(false); }} style={inputStyle} maxLength={300} />
        </div>
      </div>

      <fieldset style={{ border: "none", padding: 0, margin: "10px 0 0" }}>
        <legend style={{ ...label, margin: "0 0 4px" }}>
          Times you can offer (the candidate picks one).{" "}
          {member?.calendar?.status === "active" ? (
            <>Pick from {member.name}&apos;s free times, or type your own.</>
          ) : member?.calendar?.status === "needs_reconnect" ? (
            <>
              {member.name}&apos;s calendar connection stopped working, so check it first.{" "}
              <Link href="/settings?tab=calendar">Reconnect in Settings</Link>.
            </>
          ) : member ? (
            <>
              {member.name} hasn&apos;t connected a calendar, so check theirs first.
              {member.user_id === user?.user_id && (
                <>
                  {" "}
                  <Link href="/settings?tab=calendar">Connect yours</Link> to see free times here.
                </>
              )}
            </>
          ) : (
            <>Recruiter AI can&apos;t see this interviewer&apos;s calendar, so check it first.</>
          )}
        </legend>
        {tz !== browserZone() && (
          <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "0 0 8px" }}>
            Times are in {zoneCity(tz)} time{tz === roleZone ? ", where the role is" : ""}. You are on {zoneCity(browserZone())} time.
          </div>
        )}
        {readable.length > 0 && (
          <FreeTimes
            key={readable.join(",")}
            applicationId={applicationId}
            interviewerIds={readable}
            duration={duration}
            tz={tz}
            offered={slots}
            onPick={pick}
          />
        )}
        {slots.map((value, i) => (
          <div key={i} style={{ display: "flex", gap: "6px", marginBottom: "6px" }}>
            <input
              aria-label={`Offered time ${i + 1}`}
              type="datetime-local"
              value={value}
              onChange={(e) => setSlots((s) => s.map((v, j) => (j === i ? e.target.value : v)))}
              style={{ ...inputStyle, maxWidth: "260px" }}
            />
            {slots.length > 1 && (
              <button type="button" style={btn(false)} aria-label={`Remove time ${i + 1}`} onClick={() => setSlots((s) => s.filter((_, j) => j !== i))}>
                Remove
              </button>
            )}
          </div>
        ))}
        {slots.length < 10 && (
          <button type="button" style={btn(false)} onClick={() => setSlots((s) => [...s, ""])}>
            Add another time
          </button>
        )}
      </fieldset>

      <label style={{ display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "13px", marginTop: "10px" }}>
        <input type="checkbox" checked={askAfter} onChange={(e) => setAskAfter(e.target.checked)} />
        <span>
          Email {others.length ? "each interviewer" : "the interviewer"} for feedback when the interview ends, and remind them once.
          {!member && !email.trim() && <span style={{ color: "var(--color-text-tertiary)" }}> Needs their email address.</span>}
        </span>
      </label>

      {error && <div role="alert" style={{ color: "var(--color-danger)", fontSize: "13px", marginTop: "8px" }}>{error}</div>}
      {nowhere && (
        <div role="alert" style={{ color: "var(--color-warning)", fontSize: "13px", marginTop: "8px" }}>
          There&apos;s no meeting link or place, so neither the candidate nor the interviewer will be told where to go. Add one above, or{" "}
          <button
            type="button" disabled={busy} onClick={() => void submit(true)}
            style={{ background: "none", border: "none", padding: 0, font: "inherit", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer" }}
          >
            continue without one
          </button>.
        </div>
      )}
      <div style={{ display: "flex", gap: "8px", marginTop: "12px", flexWrap: "wrap" }}>
        <button type="submit" style={btn(true)} disabled={busy}>{submitLabel}</button>
        <button type="button" style={btn(false)} disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
      <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>
        This only drafts the emails. You review and approve them before anything is sent.
      </div>
    </form>
  );
}

const CALENDAR_COPY: Partial<Record<api.CalendarSyncState, { text: (i: api.InterviewOut) => string; tone: string }>> = {
  pending: { text: () => "Adding to the interviewer's calendar…", tone: "var(--color-text-secondary)" },
  created: { text: (i) => `On the interviewer's ${i.calendar_provider_label ?? "calendar"}.`, tone: "var(--color-success)" },
  failed: { text: () => "Not on the calendar yet. I'll keep trying.", tone: "var(--color-warning)" },
  needs_reconnect: { text: () => "Not on the calendar: the calendar connection stopped working.", tone: "var(--color-danger)" },
  not_connected: { text: () => "Not on anyone's calendar: nobody on this interview has connected one.", tone: "var(--color-text-tertiary)" },
  remove_pending: { text: () => "Removing from the calendar…", tone: "var(--color-text-secondary)" },
  removed: { text: () => "Removed from the calendar.", tone: "var(--color-text-tertiary)" },
};

function CalendarLine({ interview }: { interview: api.InterviewOut }) {
  const copy = CALENDAR_COPY[interview.calendar_state];
  if (!copy) return null;
  return (
    <div data-testid="calendar-state" style={{ fontSize: "12px", color: copy.tone, marginTop: "6px" }}>
      {copy.text(interview)}
      {interview.calendar_state === "needs_reconnect" && (
        <>
          {" "}
          <Link href="/settings?tab=calendar">Reconnect in Settings</Link>.
        </>
      )}
      {interview.calendar_state === "removed" && interview.calendar_detail ? ` ${interview.calendar_detail}` : ""}
      {interview.calendar_state === "not_connected" && interview.status === "confirmed" ? " Use the calendar file below." : ""}
    </div>
  );
}

/** B-04: who asks the interviewer for feedback, and the switch. */
function AutoFeedbackLine({ interview, busy, onSet }: { interview: api.InterviewOut; busy: boolean; onSet: (on: boolean) => void }) {
  if (interview.auto_feedback_request === undefined || !["draft", "proposed", "confirmed"].includes(interview.status)) return null;
  const end = interview.confirmed_start ? new Date(interview.confirmed_start).getTime() + interview.duration_minutes * 60_000 : null;
  if (end !== null && end <= Date.now()) return null; // from here the feedback section says where it stands
  const on = interview.auto_feedback_request;
  const everyone = [{ name: interview.interviewer_name, email: interview.interviewer_email }, ...(interview.panel ?? [])];
  const asked = everyone.filter((p) => p.email).map((p) => p.name ?? "");
  const missing = everyone.filter((p) => !p.email).map((p) => p.name ?? "");
  return (
    <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>
      {!on
        ? `You'll ask ${joinNames(everyone.map((p) => p.name ?? ""), 5)} for feedback yourself.`
        : [
            asked.length ? `${joinNames(asked, 5)} ${asked.length === 1 ? "is" : "are"} emailed for feedback when the interview ends.` : "",
            missing.length ? `There's no email address for ${joinNames(missing, 5)}, so you'll need to collect their feedback yourself.` : "",
          ].filter(Boolean).join(" ")}{" "}
      {(asked.length > 0 || !on) && (
        <button
          type="button" disabled={busy} onClick={() => onSet(!on)}
          style={{ background: "none", border: "none", padding: 0, fontSize: "12px", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer" }}
        >
          {on ? "Don't ask automatically" : "Ask automatically"}
        </button>
      )}
    </div>
  );
}

/** Where the approved confirmation and reminder stand. */
function LaterEmails({ interview }: { interview: api.InterviewOut }) {
  const say = (what: string, state: api.MessageDeliveryState | null | undefined, when: string) =>
    !state || state === "draft" || state === "cancelled" ? null
      : state === "sent" ? `${what} sent.`
      : state === "scheduled" ? `${what} approved. It goes out ${when}.`
      : state === "queued" || state === "sending" ? `${what} is being sent.`
      : `${what} wasn't confirmed as sent. Check it under Messages.`;
  const lines = [
    say("Confirmation", interview.confirmation_state, "when they choose a time"),
    say("Reminder", interview.reminder_state, "the day before"),
  ].filter(Boolean);
  if (!lines.length) return null;
  return <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>{lines.join(" ")}</div>;
}

function InterviewCard({
  interview,
  replaces,
  newTimesWaiting = false,
  reveal = false,
  warnings = [],
  rolePlace = null,
  contacts = [],
  onDrafted,
  messages,
  onChanged,
}: {
  interview: api.InterviewOut;
  /** Clashes found when these times were drafted: said beside what is approved. */
  warnings?: string[];
  rolePlace?: string | null;
  contacts?: Contact[];
  onDrafted: (made: api.InterviewCreated) => void;
  /** The interview these new times would replace, while it still stands. */
  replaces?: api.InterviewOut;
  /** New times for this interview are drafted and not sent. */
  newTimesWaiting?: boolean;
  /** Just drafted on this visit: bring its emails to approve into view. */
  reveal?: boolean;
  messages: api.CandidateMessageOut[];
  onChanged: () => Promise<void>;
}) {
  const [mode, setMode] = useState<"idle" | "reschedule" | "correct" | "cancel" | "record">("idle");
  const [reason, setReason] = useState("");
  const [slot, setSlot] = useState(interview.slots[0]?.start ?? "");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const copy = STATUS_COPY[interview.status];
  const unsent = interview.status === "proposed" && ["not_sent", "approved_not_sent"].includes(interview.invitation_state ?? "");
  const declined = interview.status === "proposed" && !!interview.candidate_note;
  const people = [{ name: interview.interviewer_name, email: interview.interviewer_email }, ...(interview.panel ?? [])];
  const emailed = people.filter((p) => p.email).map((p) => p.name ?? "");
  const theyKnow = ["sent", "sending", "unconfirmed"].includes(interview.invitation_state ?? "");
  const booked = interview.status === "confirmed" && !!interview.confirmed_start && Date.parse(interview.confirmed_start) > Date.now();
  const help = declined ? "" : unsent ? "The invitation wasn't sent, so the candidate can't choose a time yet." : copy.help;
  const invitation = messages.find((m) => m.id === interview.invitation_message_id);
  const with_whom = interview.with_whom || interview.interviewer_name;
  // B-06: whatever still waits for the recruiter's approval, approved together.
  const open = ["draft", "proposed", "confirmed"].includes(interview.status);
  const drafted = open
    ? (["interview_invitation", "interview_confirmation", "interview_reminder"] as api.MessageKind[])
        .flatMap((kind) => messages.filter((m) => m.interview_id === interview.id && m.kind === kind && m.delivery_state === "draft" && m.can_approve))
    : [];
  // Once the interview has happened, "your interview is confirmed" and the
  // day-before reminder would arrive after it: they are offered for discarding, not sending.
  const ended = interview.status === "confirmed" && !!interview.confirmed_start
    && Date.parse(interview.confirmed_start) + interview.duration_minutes * 60_000 <= Date.now();
  const stale = ended ? drafted.filter((m) => m.kind !== "interview_invitation") : [];
  const toApprove = drafted.filter((m) => !stale.includes(m));
  const together = toApprove.length > 1 || (toApprove.length === 1 && toApprove[0].kind !== "interview_invitation");
  const cancellation = messages.find((m) => m.id === interview.cancellation_message_id);
  const approvalRef = useRef<HTMLDivElement>(null);
  const hasApproval = toApprove.length > 0 || invitation?.delivery_state === "draft";
  useEffect(() => {
    if (reveal && hasApproval) approvalRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [reveal, hasApproval]);

  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setNote(null);
    try {
      await fn();
      setMode("idle");
      if (done) setNote(done);
      await onChanged();
    } catch (err) {
      setNote(err instanceof Error ? err.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article aria-label={`${interviewName(interview.interview_type)}, ${copy.label}`} data-testid="interview" style={card}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
        <div style={{ fontSize: "15px", fontWeight: 500 }}>
          {interview.interview_type} with {with_whom}
        </div>
        <span style={{ fontSize: "12px", fontWeight: 500, color: declined ? "var(--color-warning)" : copy.tone }}>{declined ? "Needs new times" : copy.label}</span>
      </div>
      {help && <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "4px 0" }}>{help}</div>}
      {replaces && (
        <div role="note" style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "4px 0" }}>
          {replaces.confirmed_label
            ? `These are new times. The interview on ${replaces.confirmed_label} still stands until they are sent.`
            : "These are new times. The ones you sent earlier still stand until these are sent."}
        </div>
      )}
      {newTimesWaiting && (
        <div role="note" style={{ fontSize: "13px", color: "var(--color-warning)", margin: "4px 0" }}>
          New times are drafted. This interview stands until the new times are sent.
        </div>
      )}

      {interview.confirmed_label ? (
        <div style={{ fontSize: "14px", margin: "8px 0" }}>
          <strong>{interview.status === "confirmed" ? "Confirmed:" : "Was:"}</strong> {interview.confirmed_label}
          {interview.confirmed_via && (
            <span style={{ color: "var(--color-text-tertiary)", fontSize: "12px" }}>
              {" "}({interview.confirmed_via === "candidate" ? "chosen by the candidate" : "recorded by your team"})
            </span>
          )}
        </div>
      ) : (
        <div style={{ fontSize: "13px", margin: "8px 0" }}>
          <div style={{ color: "var(--color-text-tertiary)", fontSize: "12px" }}>Offered times (not confirmed)</div>
          <ul style={{ margin: "4px 0 0", paddingLeft: "18px" }}>
            {interview.slots.map((s) => <li key={s.start}>{s.label}</li>)}
          </ul>
        </div>
      )}
      <div style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
        {interview.duration_minutes} minutes
        {interview.meeting_url ? <> · <a href={interview.meeting_url} target="_blank" rel="noreferrer">Meeting link</a></> : null}
        {interview.location ? ` · ${interview.location}` : ""}
      </div>
      <CalendarLine interview={interview} />
      <AutoFeedbackLine interview={interview} busy={busy} onSet={(on) => run(() => api.setAutoFeedback(interview.id, on))} />
      {declined && (
        <div role="note" style={{ fontSize: "13px", color: "var(--color-warning)", marginTop: "6px" }}>
          None of these times work for the candidate. They wrote: “{interview.candidate_note}”
        </div>
      )}
      {interview.status_reason && <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>Reason: {interview.status_reason}</div>}

      <div style={{ display: "flex", gap: "8px", marginTop: "12px", flexWrap: "wrap" }}>
        {interview.status === "confirmed" && (
          <a href={api.interviewIcsUrl(interview.id)} style={{ ...btn(false), textDecoration: "none" }} download>
            Add to calendar (.ics)
          </a>
        )}
        {interview.can_confirm && mode === "idle" && (
          <button type="button" style={btn(false)} disabled={busy} onClick={() => setMode("record")}>Record an agreed time</button>
        )}
        {interview.can_complete && (
          <button type="button" style={btn(false)} disabled={busy} onClick={() => run(() => api.completeInterview(interview.id), "Marked as done. Add feedback below.")}>
            Mark as done
          </button>
        )}
        {interview.can_correct && mode === "idle" && (
          <button type="button" style={btn(false)} disabled={busy} onClick={() => setMode("correct")}>Change this draft</button>
        )}
        {interview.can_reschedule && mode === "idle" && (
          <button type="button" data-approve={declined || undefined} style={btn(declined)} disabled={busy} onClick={() => setMode("reschedule")}>{declined ? "Offer other times" : "Reschedule"}</button>
        )}
        {interview.can_cancel && mode === "idle" && (
          <button type="button" style={btn(false, true)} disabled={busy} onClick={() => setMode("cancel")}>{replaces ? "Discard new times" : "Cancel interview"}</button>
        )}
      </div>

      {mode === "record" && (
        <div style={{ marginTop: "10px" }}>
          <label style={label} htmlFor={`slot-${interview.id}`}>Which offered time did you agree with the candidate?</label>
          <select id={`slot-${interview.id}`} value={slot} onChange={(e) => setSlot(e.target.value)} style={{ ...inputStyle, maxWidth: "420px" }}>
            {interview.slots.map((s) => <option key={s.start} value={s.start}>{s.label}</option>)}
          </select>
          <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
            <button type="button" style={btn(true)} disabled={busy || !slot} onClick={() => run(() => api.confirmInterview(interview.id, slot), "Recorded as confirmed.")}>
              Record as confirmed
            </button>
            <button type="button" style={btn(false)} onClick={() => setMode("idle")}>Back</button>
          </div>
          {interview.status === "draft" && (
            <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "4px" }}>The unsent invitation will be withdrawn.</div>
          )}
        </div>
      )}
      {mode === "cancel" && (
        <div style={{ marginTop: "10px" }}>
          {!replaces && (
            <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "0 0 8px" }}>
              {[
                theyKnow ? "I'll draft an email telling the candidate, for you to approve." : "The candidate hasn't been sent this, so there is no email to them.",
                booked && emailed.length ? `${joinNames(emailed, 5)} ${emailed.length === 1 ? "is" : "are"} told by email straight away.` : "",
                interview.calendar_state === "created" ? "It comes off the calendar." : "",
              ].filter(Boolean).join(" ")}
            </p>
          )}
          <label style={label} htmlFor={`reason-${interview.id}`}>Reason (internal, optional)</label>
          <input id={`reason-${interview.id}`} value={reason} onChange={(e) => setReason(e.target.value)} style={inputStyle} maxLength={500} />
          <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
            <button type="button" style={btn(false, true)} disabled={busy} onClick={() => run(() => api.cancelInterview(interview.id, reason),
              replaces ? "New times withdrawn. Nothing was sent, and the earlier interview still stands." : invitation && ["sending", "sent", "unconfirmed"].includes(invitation.delivery_state)
                ? "Cancelled. The candidate had the invitation, so a cancellation email is drafted below for your approval."
                : "Cancelled. The candidate had not been sent anything.")}>
              {replaces ? "Discard new times" : "Cancel interview"}
            </button>
            <button type="button" style={btn(false)} onClick={() => setMode("idle")}>Back</button>
          </div>
        </div>
      )}
      {(mode === "reschedule" || mode === "correct") && (
        <div style={{ marginTop: "10px" }}>
          {mode === "correct" && (
            <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginBottom: "8px" }}>
              Nothing has been sent. The emails are written again from what you save, so any wording you changed in them is replaced.
            </div>
          )}
          <InterviewForm
            applicationId={interview.application_id}
            rolePlace={rolePlace}
            contacts={contacts}
            initial={interview}
            keepTimes={mode === "correct"}
            submitLabel={mode === "correct" ? "Save the draft" : "Draft new times"}
            onCancel={() => setMode("idle")}
            onSubmit={async (data) => {
              onDrafted(await (mode === "correct" ? api.correctInterview : api.rescheduleInterview)(interview.id, data));
              setMode("idle");
              await onChanged();
            }}
          />
        </div>
      )}

      {note && <div role="status" style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "8px" }}>{note}</div>}

      <div ref={approvalRef} style={{ scrollMarginTop: "72px", scrollMarginBottom: "120px" }}>
      {warnings.length > 0 && ["draft", "proposed"].includes(interview.status) && (
        <div role="alert" style={{ marginTop: "12px", fontSize: "13px", color: "var(--color-warning)" }}>
          {warnings.map((w) => <div key={w}>{w}</div>)}
        </div>
      )}
      {["draft", "proposed"].includes(interview.status) && emailed.length > 0 && (
        <div style={{ marginTop: "12px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {joinNames(emailed, 5)} {emailed.length === 1 ? "is" : "are"} emailed the details once a time is chosen, and get{emailed.length === 1 ? "s" : ""} a
          calendar invitation if the interviewer&apos;s calendar is connected.
        </div>
      )}
      {stale.length > 0 && (
        <div style={{ marginTop: "12px", fontSize: "13px", color: "var(--color-text-secondary)", display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
          <span>The interview has ended, so the {stale.length === 1 ? (stale[0].kind === "interview_reminder" ? "reminder" : "confirmation") : "confirmation and reminder"} drafted for it {stale.length === 1 ? "isn't" : "aren't"} needed. Nothing was sent.</span>
          <button type="button" style={btn(false)} disabled={busy} onClick={() => run(() => Promise.all(stale.map((m) => api.cancelMessage(m.id))), "Discarded. Nothing was sent.")}>
            Discard {stale.length === 1 ? "it" : "them"}
          </button>
        </div>
      )}
      {together && (
        <InterviewEmails key={toApprove.map((m) => m.content_hash).join()} messages={toApprove} onChanged={onChanged} agreed={interview.status === "confirmed" && interview.confirmed_start ? { start: interview.confirmed_start, label: interview.confirmed_label } : null} />
      )}
      {!together && invitation && ["draft", "approved_not_sent", "not_sent", "unconfirmed", "queued", "sending"].includes(invitation.delivery_state) && (
        <div style={{ marginTop: "12px" }}>
          <MessageCard key={`${invitation.id}:${invitation.content_hash}:${invitation.delivery_state}`} message={invitation} onChanged={onChanged} approveLabel="Approve and send invitation" />
        </div>
      )}
      </div>
      {invitation && invitation.delivery_state === "sent" && (
        <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "8px" }}>Invitation sent {when(invitation.sent_at)}.</div>
      )}
      {open && <LaterEmails interview={interview} />}
      {cancellation && cancellation.delivery_state !== "sent" && (
        <div style={{ marginTop: "12px" }}>
          <MessageCard key={`${cancellation.id}:${cancellation.content_hash}:${cancellation.delivery_state}`} message={cancellation} onChanged={onChanged} approveLabel="Approve and send cancellation" />
        </div>
      )}
    </article>
  );
}

export function InterviewsPanel({ applicationId, hiringGoalId, onChanged, startCreating = false, openForm = 0, refreshKey = 0 }: {
  applicationId: string; hiringGoalId?: string; onChanged?: () => void;
  /** Open with the scheduling form already showing (the empty tab's next step). */
  startCreating?: boolean;
  /** Goes up when the bar asks for the form: it opens, and comes into view. */
  openForm?: number;
  /** Goes up when something about this person changed: the interviews are read again. */
  refreshKey?: number;
}) {
  const [rounds, setRounds] = useState<api.PlanStep[]>([]);
  useEffect(() => {
    if (hiringGoalId) api.getInterviewPlan(hiringGoalId).then((p) => setRounds(p.steps)).catch(() => setRounds([]));
  }, [hiringGoalId]);
  // Where the role is, and the clients it was shared with: both save typing, and
  // the first decides whose day the times start in, so the form waits for it.
  const [role, setRole] = useState<{ place: string | null; contacts: Contact[] } | null>(hiringGoalId ? null : { place: null, contacts: [] });
  useEffect(() => {
    if (!hiringGoalId) return;
    let live = true;
    void Promise.allSettled([api.getHiringGoal(hiringGoalId), api.listRoleReviews(hiringGoalId)]).then(([goal, reviews]) => {
      if (!live) return;
      const shared = reviews.status === "fulfilled" ? reviews.value : [];
      setRole({
        place: goal.status === "fulfilled" ? goal.value.role?.location ?? null : null,
        contacts: [...new Map(shared.map((r) => [r.email.toLowerCase(), { name: r.name, email: r.email }])).values()],
      });
    });
    return () => { live = false; };
  }, [hiringGoalId]);
  const [interviews, setInterviews] = useState<api.InterviewOut[]>([]);
  const [creating, setCreating] = useState(startCreating);
  const top = useRef<HTMLElement>(null);
  const asked = useRef(openForm);
  useEffect(() => {
    if (openForm === asked.current) return;
    asked.current = openForm;
    setCreating(true);
    top.current?.scrollIntoView?.({ block: "start" });
  }, [openForm]);
  const [warnings, setWarnings] = useState<Record<string, string[]>>({});
  const drafted = (made: api.InterviewCreated) => {
    if (made?.interview) setWarnings((w) => ({ ...w, [made.interview.id]: made.warnings ?? [] }));
  };
  const { messages, reload: reloadMessages } = useCandidateMessages(applicationId);
  // Interviews drafted on this visit (new, or new times): their emails come into view.
  const known = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const found = await api.listInterviews(applicationId);
      if (known.current) {
        const added = found.find((i) => !known.current!.has(i.id) && i.status === "draft");
        if (added) setFresh(added.id);
      }
      known.current = new Set(found.map((i) => i.id));
      setInterviews(found);
    } catch {
      setInterviews([]);
    }
  }, [applicationId]);
  useEffect(() => {
    void load();
  }, [load, refreshKey]);
  // When one of this person's emails settles (sent, failed), the interview it
  // belongs to has moved on too: a sent cancellation leaves the upcoming list,
  // a sent invitation starts the wait for the candidate. Without this the
  // card kept showing the approved email with "Don't send" until a reload.
  const settled = messages.filter((m) => !TRANSIENT.includes(m.delivery_state)).map((m) => `${m.id}:${m.delivery_state}`).join(",");
  const firstSettled = useRef(true);
  useEffect(() => {
    if (firstSettled.current) { firstSettled.current = false; return; }
    void load();
  }, [settled, load]);

  const refresh = async () => {
    await Promise.all([load(), reloadMessages()]);
    onChanged?.();
  };
  // A cancelled interview whose cancellation email still needs you stays in view.
  const active = (i: api.InterviewOut) =>
    ["draft", "proposed", "confirmed"].includes(i.status) ||
    (i.cancellation_state !== null && !["sent", "cancelled"].includes(i.cancellation_state));
  const upcoming = interviews.filter(active);
  const past = interviews.filter((i) => !active(i));
  const waiting = (i: api.InterviewOut) => ["draft", "proposed"].includes(i.status);
  const replacedBy = (i: api.InterviewOut) =>
    waiting(i) ? interviews.find((o) => o.id === i.previous_interview_id && ["proposed", "confirmed"].includes(o.status)) : undefined;

  return (
    <section aria-label="Interviews" ref={top} style={{ marginBottom: "28px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "10px" }}>
        <h3 style={{ fontSize: "16px", fontWeight: 500, margin: 0 }}>Interviews</h3>
        {!creating && (
          <button type="button" style={btn(false)} onClick={() => setCreating(true)}>Schedule an interview</button>
        )}
      </div>
      {creating && role && (
        <InterviewForm
          applicationId={applicationId}
          rolePlace={role.place}
          contacts={role.contacts}
          earlier={interviews.filter((i) => !["cancelled", "rescheduled"].includes(i.status)).length}
          rounds={rounds}
          doneRounds={interviews.filter((i) => i.plan_step && !["cancelled", "rescheduled"].includes(i.status)).map((i) => i.plan_step!)}
          submitLabel="Draft invitation"
          onCancel={() => setCreating(false)}
          onSubmit={async (data) => {
            drafted(await api.createInterview(applicationId, data));
            setCreating(false);
            await refresh();
          }}
        />
      )}
      {upcoming.length === 0 && !creating && (
        <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", marginBottom: "12px" }}>
          No interviews yet. I draft each invitation for you to approve.
        </div>
      )}
      {upcoming.map((i) => (
        <InterviewCard
          key={i.id} interview={i} replaces={replacedBy(i)} messages={messages} onChanged={refresh} reveal={fresh === i.id}
          warnings={warnings[i.id]} onDrafted={drafted} rolePlace={role?.place} contacts={role?.contacts}
          newTimesWaiting={["proposed", "confirmed"].includes(i.status) && interviews.some((n) => waiting(n) && n.previous_interview_id === i.id)}
        />
      ))}
      {past.length > 0 && (
        <details style={{ marginTop: "8px" }}>
          <summary style={{ cursor: "pointer", fontSize: "13px", color: "var(--color-text-secondary)" }}>Past and cancelled ({past.length})</summary>
          <div style={{ marginTop: "8px" }}>
            {past.map((i) => <InterviewCard key={i.id} interview={i} messages={messages} onChanged={refresh} onDrafted={drafted} />)}
          </div>
        </details>
      )}
    </section>
  );
}
