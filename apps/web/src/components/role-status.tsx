import type { EnrichedRole } from "@/lib/home-tasks";

const DRAFT_STEP: Record<string, string> = {
  job_drafted: "Job description drafted",
  job_confirmed: "Next: set up what to look for",
  evaluation_drafted: "Next: review what to look for",
  evaluation_confirmed: "Ready to publish",
};

export function RoleStatusBadge({ role }: { role: EnrichedRole }) {
  if (role.isLive) return <span className="status-pill live">Live</span>;
  if (role.isClosed) return <span className="status-pill">{role.outcome ?? "Closed"}</span>;
  if (["clarifying_intent", "evaluation_generating"].includes(role.status)) {
    return <span className="status-pill working">Assistant drafting</span>;
  }
  return <span className="status-pill">Draft</span>;
}

export function roleMeta(role: EnrichedRole): string[] {
  return [...(role.clientName ? [`For ${role.clientName}`] : []), ...standing(role)];
}

function standing(role: EnrichedRole): string[] {
  if (!role.isLive && !role.isClosed) {
    // Two drafts can share a title; the date tells them apart.
    const started = role.createdAt ? new Date(role.createdAt) : null;
    const when = started && !Number.isNaN(started.getTime())
      ? [`Started ${started.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`] : [];
    return [DRAFT_STEP[role.status] || "Draft in progress", ...when];
  }
  if (role.isClosed && role.candidateCount === 0) return ["No longer taking applications"];
  // The role's stages in words ("4 new · 2 shortlisted · 1 interviewing"), counted by the server.
  const stages = stageWords(role.phases);
  const parts = stages.length ? stages : [`${role.candidateCount} candidate${role.candidateCount !== 1 ? "s" : ""}`];
  if (role.notToldCount) parts.push(`${role.notToldCount} not told yet`);
  if (role.location) parts.push(role.location);
  return parts;
}

export function AttentionPill({ count }: { count: number }) {
  if (count <= 0) return null;
  return <span className="status-pill attention">{count} need{count === 1 ? "s" : ""} you</span>;
}

/** Stage counts in words, in the order people move through a role. */
const STAGE_WORDS: [string, string][] = [
  ["new", "new"], ["shortlisted", "shortlisted"], ["interviewing", "interviewing"], ["deciding", "deciding"],
  ["offer", "with an offer"], ["hired", "hired"], ["on_hold", "on hold"], ["not_progressing", "not progressing"],
  ["offer_declined", "declined an offer"], ["withdrew", "withdrew"], ["not_applied", "not yet applied"],
];

export function stageWords(phases?: Partial<Record<string, number>> | null): string[] {
  if (!phases) return [];
  return STAGE_WORDS.filter(([k]) => (phases[k] ?? 0) > 0).map(([k, words]) => `${phases[k]} ${words}`);
}
