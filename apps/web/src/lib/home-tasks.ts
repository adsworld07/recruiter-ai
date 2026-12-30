import { roleOutcome } from "./role-outcome";
import * as api from "./api";
import { candidateDisplayName } from "./canonical-state";

/**
 * Home and the roles list. Who needs the recruiter, and who everyone else is
 * waiting on, is decided by the server (`/v1/next-steps`, B-01) and only
 * arranged here, so Home can never disagree with a role's own page.
 */

export interface ActionRequiredItem {
  id: string;
  goalId: string;
  /** The person, "3 people", or the role itself for setup work. */
  title: string;
  /** Null when the title already is the role. */
  roleTitle: string | null;
  explanation: string;
  actionLabel: string;
  actionHref: string;
  /** People only: the server's step, and how many people share it. */
  kind?: string;
  count?: number;
  personName?: string;
}

export interface WaitingItem {
  id: string;
  title: string;
  roleTitle: string;
  explanation: string;
  since: string | null;
  href: string;
}

export interface EnrichedRole {
  id: string;
  title: string;
  status: string;
  isLive: boolean;
  isClosed: boolean;
  /** "Filled: Asha", "Stopped" or "Closed"; null while open. */
  outcome?: string | null;
  /** Declined, and no email has told them. */
  notToldCount?: number;
  candidateCount: number;
  attentionCount: number;
  /** People per stage, counted by the server (`/v1/next-steps`). */
  phases?: Partial<Record<string, number>>;
  /** Résumés the assistant is reading right now (open jobs). */
  readingCount?: number;
  location?: string | null;
  clientName?: string | null;
  updatedAt?: string | null;
  createdAt?: string | null;
  actionHref: string;
}

type Steps = api.NextStepsOut | null;

export function isClosedStatus(status: string): boolean {
  return status === "closed" || status === "achieved";
}

function titleOf(goal: api.HiringGoalOut): string {
  return goal.public_job?.public_title || goal.title || "Untitled role";
}

function candidateHref(p: api.NextStepsOut["people"][number]): string {
  return `/goals/${p.hiring_goal_id}?tab=candidates&candidate=${p.application_id}`;
}

/** What is left to do before a role can go live. */
const SETUP: Record<string, { explanation: string; actionLabel: string; step?: string }> = {
  clarifying_intent: { explanation: "I have a question about this role.", actionLabel: "Continue" },
  job_drafted: { explanation: "I drafted the job description. Check it before it goes further.", actionLabel: "Review draft" },
  job_confirmed: { explanation: "Job description confirmed. Next, decide what to look for.", actionLabel: "Continue", step: "criteria" },
  evaluation_drafted: { explanation: "I drafted what to look for. Confirm it to continue.", actionLabel: "Review", step: "criteria" },
  evaluation_confirmed: { explanation: "Everything is confirmed. Publish when you are ready.", actionLabel: "Publish", step: "publish" },
};

/** Everything waiting on the recruiter: people first (longest waiting first), then role setup. */
export function deriveActionRequiredTasks(goals: api.HiringGoalOut[], steps: Steps): ActionRequiredItem[] {
  const titles = new Map(goals.map((g) => [g.id, titleOf(g)]));

  // People on one role who need exactly the same thing are one line.
  const groups = new Map<string, api.NextStepsOut["people"]>();
  for (const p of steps?.people ?? []) {
    if (p.next_step.who !== "you") continue;
    const key = `${p.hiring_goal_id}|${p.next_step.kind}|${p.next_step.label}`;
    groups.set(key, [...(groups.get(key) ?? []), p]);
  }
  const people = [...groups.entries()].map(([key, group]): ActionRequiredItem => {
    const first = group[0];
    const many = group.length > 1;
    return {
      id: key,
      goalId: first.hiring_goal_id,
      title: many ? `${group.length} people` : candidateDisplayName(first.candidate_name, first.resume_filename),
      roleTitle: titles.get(first.hiring_goal_id) ?? first.role_title,
      explanation: first.next_step.label,
      actionLabel: first.next_step.action ?? "Open",
      kind: first.next_step.kind,
      count: group.length,
      personName: candidateDisplayName(first.candidate_name, first.resume_filename),
      // A group opens its first person over the "Needs you" list: the pop-up's arrows go to the next one.
      actionHref: many ? `/goals/${first.hiring_goal_id}?tab=candidates&view=needs_review&candidate=${first.application_id}` : candidateHref(first),
    };
  });

  const setup = goals.flatMap((goal): ActionRequiredItem[] => {
    const s = SETUP[goal.status];
    if (!s) return [];
    return [{
      id: `setup_${goal.id}`, goalId: goal.id, title: titleOf(goal), roleTitle: null, explanation: s.explanation, actionLabel: s.actionLabel,
      actionHref: `/goals/new?id=${goal.id}${s.step ? `&step=${s.step}` : ""}`,
    }];
  });
  return [...people, ...setup];
}

/** Who owes the next move, when it isn't the recruiter or the assistant. */
export function deriveWaitingOn(steps: Steps): WaitingItem[] {
  return (steps?.people ?? [])
    .filter((p) => p.next_step.who === "candidate" || p.next_step.who === "interviewer")
    .map((p) => ({
      id: p.application_id, title: candidateDisplayName(p.candidate_name, p.resume_filename), roleTitle: p.role_title,
      explanation: p.next_step.label, since: p.next_step.since, href: candidateHref(p),
    }));
}

/** Every role, by id: live first, then drafts, then closed. Nothing is hidden for sharing a title (F-05). */
export function deriveRolesList(goals: api.HiringGoalOut[], steps: Steps): EnrichedRole[] {
  const counts = new Map((steps?.roles ?? []).map((r) => [r.hiring_goal_id, r]));
  const rank = (r: EnrichedRole) => (r.isLive ? 0 : r.isClosed ? 2 : 1);
  return goals
    .map((goal): EnrichedRole => {
      const isLive = goal.status === "published";
      const isClosed = isClosedStatus(goal.status);
      return {
        id: goal.id, title: titleOf(goal), status: goal.status, isLive, isClosed, outcome: roleOutcome(goal),
        notToldCount: counts.get(goal.id)?.not_told ?? 0,
        candidateCount: counts.get(goal.id)?.candidates ?? 0,
        attentionCount: counts.get(goal.id)?.needs_you ?? 0,
        phases: counts.get(goal.id)?.phases ?? {},
        readingCount: counts.get(goal.id)?.reading ?? 0,
        location: goal.public_job?.location || null, clientName: goal.client_name || null,
        updatedAt: goal.updated_at || null, createdAt: goal.created_at || null,
        actionHref: isLive || isClosed ? `/goals/${goal.id}` : `/goals/new?id=${goal.id}`,
      };
    })
    .sort((a, b) => rank(a) - rank(b));
}

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** One sentence in the assistant's voice instead of a wall of counters. */
export function briefing(goals: api.HiringGoalOut[], steps: Steps): string {
  const live = goals.filter((g) => g.status === "published").length;
  const count = (who: api.NextStep["who"]) => (steps?.people ?? []).filter((p) => p.next_step.who === who).length;
  const you = count("you");
  const across = live > 0 ? ` across ${plural(live, "live role")}` : "";
  if (live === 0 && you === 0) return goals.some((g) => isClosedStatus(g.status)) ? "No role is live right now." : "No role is live yet.";
  const parts = [you > 0 ? `${plural(you, "person needs", "people need")} you${across}.` : `Nothing needs you${across}.`];
  const waiting = [
    count("candidate") > 0 ? plural(count("candidate"), "candidate") : null,
    count("interviewer") > 0 ? plural(count("interviewer"), "interviewer") : null,
  ].filter(Boolean);
  if (waiting.length) parts.push(`Waiting on ${waiting.join(" and ")}.`);
  return parts.join(" ");
}

/** "Needs you · N people": the one count, in people, the same as each role's "N need you". */
export function needsYouPeople(steps: Steps): number {
  return (steps?.people ?? []).filter((p) => p.next_step.who === "you").length;
}

/** Résumés the assistant is reading right now, across every role (open processing jobs). */
export function readingNow(steps: Steps): number {
  return (steps?.roles ?? []).reduce((n, r) => n + (r.reading ?? 0), 0);
}
