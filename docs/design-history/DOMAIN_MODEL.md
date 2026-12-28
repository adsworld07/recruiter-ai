# Domain Model — Recruiter AI

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](../ARCHITECTURE.md).

The domain is recruiting, not scoring.

```text
Organization
  User / RecruiterProfile
  HiringGoal
    Role (1:1 in slice 1)
    Requirement[] (versioned)
    PolicySnapshot
    TwinState (per goal)
  Candidate (person, org-scoped)
    CandidateApplication (person × goal)
      CandidateEvidence[]
      RequirementJudgment[]
      Decision[]
      TimelineEvent[]
  TwinRun
  TwinEvent
  AttentionItem
  MemoryRecord
  Action (slice 1: persist-only)
  AuditRecord
```

## Entity catalog

### Organization
Tenant. Isolation root.

### User
Human with membership in an organization. Slice 1: one org per user is enough; schema still supports membership.

### RecruiterProfile
Preferences that are explicit and inspectable (tone, what is not a knockout). Empty in slice 1 except identity.

### HiringGoal
The long-running object the Twin owns.

| Field | Notes |
|---|---|
| id, organization_id, created_by | required |
| title, description_raw | recruiter language |
| goal_type | `hire` first |
| target_hires | integer, default 1 |
| status | `created` → `understanding` → `active` → `paused` → `achieved` → `closed` |
| role_id | 1:1 for slice 1 |
| intent_version, requirements_version, policy_version | monotonic |
| closed_at | |

A goal stays alive until filled, paused, or closed. Evaluation is a loop inside the goal, not the goal itself.

### Role
Structured understanding of the job: function, seniority, location, team context, responsibilities. Derived from the hiring goal, not a JD parser dump.

### Requirement
First-class. Versioned with the goal.

| Field | Notes |
|---|---|
| id, hiring_goal_id, version | |
| name, description | recruiter-readable |
| function_hint | optional; may be null |
| importance | `must_have` \| `preferred` \| `nice_to_have` |
| type | `skill` \| `experience` \| `function` \| `constraint` \| `quality` \| `other` |
| evidence_needed | what would count |
| source | `recruiter` \| `twin_extracted` \| `confirmed` |
| confirmation_state | `proposed` \| `confirmed` \| `rejected` |

The Twin may propose importance. Slice 1: show proposed requirements on the goal; recruiter can edit before or after first candidate. Do not silently treat marketing copy as must-haves.

**Function itself is a requirement** (or a dedicated FunctionJudgment bound to the application), not a regex on title.

### Candidate
Person independent of a role. Identity + contact + normalized profile + source. Dedup: normalized email hash within organization.

### CandidateApplication
Participation of a person in a hiring goal.

| Field | Notes |
|---|---|
| stage | process state, not a score band |
| eligibility_status | `pending` \| `eligible` \| `ineligible` \| `not_assessable` |
| current_judgment_id | pointer to latest Decision |
| current_lane | see Decision model |
| waiting_for | e.g. `none`, `recruiter`, `screening_response` |

Intake never sets eligibility. The Twin does.

### CandidateEvidence
See `../EVIDENCE_MODEL.md`. Append-only. Provenanced. Bound to a requirement when possible; unbound evidence is allowed as observation, never as a silent pass.

### RequirementJudgment
The object evaluation actually happens on.

| Field | Notes |
|---|---|
| requirement_id | |
| state | evidence states, rolled up |
| evidence_ids | |
| reason | recruiter language |
| unknowns | |
| contradictions | |
| twin_run_id | |

### Decision
See `../DECISION_MODEL.md`. Immutable. Created by Twin, recruiter, hiring manager, or system.

### TwinRun
See `TWIN_RUNTIME.md`. One execution of the loop for a trigger.

### TwinEvent / TimelineEvent
Recruiter-facing projection of what happened. Derived from TwinRun steps. Concise by default; expandable to evidence.

### AttentionItem
Level-2 interruption. Slice 1 may create one if function is unknown or a must-have is contradicted and policy says ask. Most slice 1 paths stay silent.

### MemoryRecord
Scoped: recruiter, organization, hiring_goal, candidate, process, decision. Explicit source, confirmation, optional expiry. Slice 1: store extracted goal understanding as goal-scoped memory; do not infer permanent org rules from one click.

### Action
Intended side effect + policy result + idempotency key + tool result. Slice 1 actions are internal (store judgment, emit timeline). External tools come later.

### Integration / Capability / Permission / Policy
Schema exists as tables or versioned JSON snapshots. Slice 1: default policy “no outbound communication.”

## HiringGoal vs Role (slice 1)

One HiringGoal has one Role. A later “hire 3 SDRs” goal may still be one Role with `target_hires = 3`. Do not introduce req-of-reqs until a real product need.

## What is explicitly not a domain entity

- Score
- DimensionWeight
- EmbeddingMatch
- AgentPersona
- FeatureFlag for intelligence paths
