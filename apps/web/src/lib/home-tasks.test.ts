import { describe, it, expect } from "vitest";
import { briefing, deriveActionRequiredTasks, deriveRolesList, deriveWaitingOn } from "./home-tasks";
import * as api from "./api";
import { roleMeta } from "@/components/role-status";

function goal(over: Partial<api.HiringGoalOut> = {}): api.HiringGoalOut {
  return {
    id: "g1", title: "Senior Backend Engineer", description_raw: "x", status: "published", target_hires: 1,
    intent_version: 1, requirements_version: 1, policy_version: 1, role: null, requirements: [], public_job: null,
    created_at: "2026-12-01T12:00:00Z", updated_at: "2026-12-01T12:00:00Z", ...over,
  };
}
type Person = api.NextStepsOut["people"][number];
function person(id: string, step: Partial<api.NextStep> = {}, over: Partial<Person> = {}): Person {
  return {
    application_id: id, hiring_goal_id: "g1", role_title: "Senior Backend Engineer", candidate_name: `Person ${id}`, resume_filename: null,
    next_step: {
      phase: "new", phase_label: "New", who: "you", kind: "decide", label: "Meets every must-have. Shortlist?", action: "Decide",
      since: "2026-12-10T10:00:00Z", ...step,
    },
    ...over,
  };
}
function steps(people: Person[], roles: Partial<api.NextStepsOut["roles"][number]>[] = [{}]): api.NextStepsOut {
  return {
    as_of: "2026-12-15T10:00:00Z", people,
    roles: roles.map((r) => ({
      hiring_goal_id: "g1", title: "Senior Backend Engineer", status: "published", candidates: people.length, not_told: 0,
      needs_you: people.filter((p) => p.next_step.who === "you").length, phases: {}, ...r,
    })),
  };
}

describe("Home: what needs the recruiter (B-01)", () => {
  it("is empty without roles", () => {
    expect(deriveActionRequiredTasks([], null)).toEqual([]);
    expect(deriveRolesList([], null)).toEqual([]);
    expect(deriveWaitingOn(null)).toEqual([]);
  });

  it("names one person, says why, and opens them", () => {
    const [task] = deriveActionRequiredTasks([goal()], steps([person("a")]));
    expect(task).toMatchObject({
      title: "Person a", roleTitle: "Senior Backend Engineer", explanation: "Meets every must-have. Shortlist?", actionLabel: "Decide",
      actionHref: "/goals/g1?tab=candidates&candidate=a",
    });
  });

  it("groups people on one role who need the same thing, and opens the first of them over that list", () => {
    const tasks = deriveActionRequiredTasks([goal()], steps([
      person("a"), person("b"), person("c", { kind: "schedule", label: "Shortlisted. No interview arranged yet.", action: "Schedule interview" }),
    ]));
    expect(tasks).toHaveLength(2);
    expect(tasks[0]).toMatchObject({ title: "2 people", explanation: "Meets every must-have. Shortlist?", actionHref: "/goals/g1?tab=candidates&view=needs_review&candidate=a" });
    expect(tasks[1].title).toBe("Person c");
  });

  it("people come before role setup, and others' turns are not the recruiter's", () => {
    const tasks = deriveActionRequiredTasks(
      [goal({ id: "g2", title: "Designer", status: "evaluation_confirmed" }), goal()],
      steps([person("a"), person("b", { who: "candidate", kind: "choose_time", label: "Choosing a time for the phone interview.", action: null })]),
    );
    expect(tasks.map((t) => t.title)).toEqual(["Person a", "Designer"]);
  });

  it("F-05: a draft is never hidden because another role shares its title", () => {
    const goals = [goal({ id: "live" }), goal({ id: "d1", status: "job_drafted" }), goal({ id: "d2", status: "job_drafted" })];
    expect(deriveRolesList(goals, null).map((r) => r.id)).toEqual(["live", "d1", "d2"]);
    expect(deriveActionRequiredTasks(goals, null).map((t) => t.goalId)).toEqual(["d1", "d2"]);
  });

  it("a closed role with something left open still needs the recruiter", () => {
    const closed = goal({ status: "closed" });
    const open = person("a", { kind: "cancel_interview", label: "An interview is still open for them.", action: "Cancel interview" });
    expect(deriveActionRequiredTasks([closed], steps([open], [{ status: "closed" }]))).toHaveLength(1);
  });
});

describe("Home: who is waiting on whom", () => {
  it("lists candidates and interviewers, never the assistant or the recruiter", () => {
    const waiting = deriveWaitingOn(steps([
      person("a"),
      person("b", { who: "interviewer", kind: "feedback_due", label: "Waiting for feedback from Meera.", action: null }),
      person("c", { who: "candidate", kind: "choose_time", label: "Choosing a time for the phone interview.", action: null }),
    ]));
    expect(waiting.map((w) => [w.title, w.explanation])).toEqual([
      ["Person b", "Waiting for feedback from Meera."],
      ["Person c", "Choosing a time for the phone interview."],
    ]);
  });

  it("says it in one sentence", () => {
    const s = steps([
      person("a"),
      person("b", { who: "interviewer" }), person("c", { who: "candidate" }), person("d", { who: "candidate" }),
    ]);
    expect(briefing([goal()], s)).toBe("1 person needs you across 1 live role. Waiting on 2 candidates and 1 interviewer.");
    expect(briefing([goal()], steps([]))).toBe("Nothing needs you across 1 live role.");
    expect(briefing([goal({ status: "job_drafted" })], steps([]))).toBe("No role is live yet.");
    expect(briefing([goal({ status: "closed" })], steps([]))).toBe("No role is live right now.");
  });
});

describe("Roles list", () => {
  it("F-04: a closed role opens the role, not the setup wizard, and says it is closed", () => {
    const [role] = deriveRolesList([goal({ status: "closed" })], null);
    expect(role).toMatchObject({ isClosed: true, isLive: false, actionHref: "/goals/g1" });
  });

  it("B-02: a closed role says how it ended", () => {
    const filled = goal({ status: "closed", close_outcome: "filled", hired: [{ application_id: "a", name: "Asha" }] });
    expect(deriveRolesList([filled], null)[0].outcome).toBe("Filled: Asha");
    expect(deriveRolesList([goal()], null)[0].outcome).toBeNull();
  });

  it("counts come from the server, by role id", () => {
    const [role] = deriveRolesList([goal()], steps([person("a"), person("b", { who: "candidate" })]));
    expect(role).toMatchObject({ candidateCount: 2, attentionCount: 1, isLive: true });
  });

  it("says how many people were declined but never told", () => {
    const [two] = deriveRolesList([goal()], steps([person("a")], [{ not_told: 2 }]));
    expect(roleMeta(two)).toContain("2 not told yet");
    const [none] = deriveRolesList([goal()], steps([person("a")]));
    expect(roleMeta(none).join(" ")).not.toMatch(/told/);
  });

  it("orders live roles, then drafts, then closed ones", () => {
    const goals = [goal({ id: "c", status: "closed" }), goal({ id: "d", status: "job_drafted" }), goal({ id: "l" })];
    expect(deriveRolesList(goals, null).map((r) => r.id)).toEqual(["l", "d", "c"]);
  });

  it("simulation 8: a role for a client says whose it is", () => {
    const [role] = deriveRolesList([{ id: "g1", title: "Backend", status: "published", client_name: "PayNest" } as never], null);
    expect(roleMeta(role)[0]).toBe("For PayNest");
  });
});
