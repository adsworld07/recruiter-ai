/**
 * The one line that says what the assistant did since the recruiter last looked.
 * Pure: counts in, a sentence (or nothing) out. Every number is a count of
 * people from the timeline; nothing is estimated, and nothing is said when
 * nothing happened.
 */

import type { AssistantSince } from "@/lib/api";
import { firstName } from "@/lib/first-name";

const n = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

export function assistantSinceSentence(t: Pick<AssistantSince, "counts" | "clamped" | "total">): string | null {
  if (!t.total) return null;
  const c = t.counts;
  const parts = [
    c.read && `read ${n(c.read, "resume", "resumes")}`,
    c.questions && `drafted ${n(c.questions, "screening question", "screening questions")} for your approval`,
    c.answers && `read ${n(c.answers, "candidate's answers", "candidates' answers")}`,
    c.feedback && `asked for interview feedback on ${n(c.feedback, "candidate", "candidates")}`,
    c.rejection_drafts && `prepared ${n(c.rejection_drafts, "rejection email", "rejection emails")} for your approval`,
  ].filter(Boolean) as string[];
  if (!parts.length) return null;
  const list = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  return `${t.clamped ? "In the last 90 days" : "Since your last visit"}, the assistant ${list}.`;
}

/* ── The last visit, kept in this browser (pending decision D44) ─────────── */

const KEY = (userId: string, scope: string) => `recruiter-ai.lastVisit.${userId}.${scope}`;
// One answer per page load, so a re-render (or React's double effect in
// development) cannot read back the visit it has just written.
const taken = new Map<string, string | null>();

/** The previous visit to `scope` (null on the first), and records this one. */
export function takeLastVisit(userId: string, scope: string, now = new Date()): string | null {
  const key = KEY(userId, scope);
  if (taken.has(key)) return taken.get(key)!;
  let before: string | null = null;
  try {
    before = window.localStorage.getItem(key);
    window.localStorage.setItem(key, now.toISOString());
  } catch {
    before = null;
  }
  // Only a sane past moment counts as a visit.
  const valid = before && !Number.isNaN(Date.parse(before)) && Date.parse(before) <= now.getTime() ? before : null;
  taken.set(key, valid);
  return valid;
}

/** For tests: forget what this page load has already taken. */
export function _resetLastVisits() { taken.clear(); }

/* ── "Since you were last here": up to three counts, each with one line ── */

export interface SinceItem {
  key: string;
  count: number;
  /** One plain line after the count: "résumés read. 2 meet every must-have." */
  line: string;
}

const called = (name: string | null | undefined) => firstName(name) || "them";

function said(r: NonNullable<AssistantSince["client_replies"]>[number]): string {
  const who = called(r.reviewer);
  const them = called(r.candidate_name);
  if (r.verdict === "question") return `${who} asked about ${them}.`;
  return `${who} said ${r.verdict} to ${them}.`;
}

/** Every non-zero kind, in the order a recruiter cares about; the card shows the first three. */
export function sinceItems(t: Pick<AssistantSince, "counts" | "total" | "client_replies" | "interview_replies" | "interviewer_feedback">): SinceItem[] {
  const c = t.counts;
  const items: SinceItem[] = [];
  if (c.read) {
    const met = c.meets_all ?? 0;
    const meets = met ? ` ${met} ${met === 1 ? "meets" : "meet"} every must-have.` : "";
    items.push({ key: "read", count: c.read, line: `${c.read === 1 ? "resume" : "resumes"} read.${meets}` });
  }
  const replies = c.client_replies ?? 0;
  if (replies) {
    const newest = t.client_replies?.[0];
    const words = replies === 1 ? "client reply" : "client replies";
    items.push({ key: "client_replies", count: replies, line: newest ? `${words}: ${replies === 1 ? "" : "newest, "}${said(newest)}` : `${words}.` });
  }
  const answered = c.interview_replies ?? 0;
  if (answered) {
    const newest = t.interview_replies?.[0];
    const words = answered === 1 ? "interview reply" : "interview replies";
    const how = newest && `${called(newest.candidate_name)} ${newest.answer === "other_times" ? "needs other times" : "chose a time"}.`;
    items.push({ key: "interview_replies", count: answered, line: how ? `${words}: ${answered === 1 ? "" : "newest, "}${how}` : `${words}.` });
  }
  const rated = c.interviewer_feedback ?? 0;
  if (rated) {
    const newest = t.interviewer_feedback?.[0];
    const words = rated === 1 ? "interviewer's feedback" : "interviewers' feedback";
    const whose = newest && `${called(newest.interviewer)} on ${called(newest.candidate_name)}.`;
    items.push({ key: "interviewer_feedback", count: rated, line: whose ? `${words}: ${rated === 1 ? "" : "newest, "}${whose}` : `${words}.` });
  }
  if (c.questions) {
    items.push({ key: "questions", count: c.questions, line: `screening ${c.questions === 1 ? "question" : "questions"} drafted. Nothing is sent until you approve.` });
  }
  if (c.rejection_drafts) {
    items.push({ key: "rejection_drafts", count: c.rejection_drafts, line: `rejection ${c.rejection_drafts === 1 ? "email" : "emails"} drafted. Nothing is sent until you approve.` });
  }
  if (c.answers) {
    items.push({ key: "answers", count: c.answers, line: `${c.answers === 1 ? "candidate's answers" : "candidates' answers"} read.` });
  }
  if (c.feedback) {
    items.push({ key: "feedback", count: c.feedback, line: `${c.feedback === 1 ? "person" : "people"} I asked interviewers about.` });
  }
  return items;
}

export const SINCE_SHOWN = 3;
