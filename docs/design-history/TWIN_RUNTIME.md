# Twin Runtime — Recruiter AI

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](../ARCHITECTURE.md).

One intelligence entity: the **Recruiter Twin**. Internal engines are capabilities, not product personalities.

## Loop

```text
OBSERVE
  → UNDERSTAND
  → DETERMINE KNOWN / UNKNOWN
  → INVESTIGATE
  → REASON
  → DECIDE
  → POLICY
  → ACT (or WAIT)
  → LEARN (structured memory; no fine-tune)
  → OBSERVE
```

Stop early when the decision is clear (core must-have failed, or evidence sufficient). Do not run extra LLM passes for theatre.

## TwinRun

Central execution and trace object. Durable before the first LLM call.

```text
TwinRun
  id, organization_id
  trigger_event_id
  hiring_goal_id, candidate_application_id
  status: queued | running | completed | failed | cancelled
  runtime_version, model_config_version, prompt_version
  context_snapshot_ref     # versions + ids, not a prompt dump in the UI
  steps[]                  # ordered, typed
  evidence_ids[]
  decision_id
  planned_actions[]
  executed_action_ids[]
  policy_results[]
  errors[]
  started_at, completed_at
```

### Step types (slice 1)

`load_context` · `understand_goal` · `parse_resume` · `extract_evidence` · `verify_evidence` · `judge_requirement` · `judge_function` · `eligibility` · `synthesize_decision` · `plan_actions` · `policy_check` · `persist` · `emit_timeline`

Each step: input refs, output refs, reason, duration, model id (internal), error.

A TwinRun must answer: why did the Twin do this? Replay against pinned versions, not against live requirements.

## TwinState (per HiringGoal)

```text
current_focus
pending_questions
pending_actions
waiting_for
next_wakeup_at
last_run_id
```

Do not reconstruct the world from scratch every call. Load TwinState + scoped context.

## Context Engine

Retrieves, does not judge:

- hiring goal + current requirement version
- application + normalized profile
- evidence for this application
- prior decisions and runs
- scoped memory
- policy snapshot

Budget context. Prefer structured rows over stuffing the full resume into every call. Resume text is available to investigation tools, not always in the reasoner prompt.

## Investigation Engine

Every investigation has a **reason** (unknown X, must-have, could change decision).

Slice 1 investigations: read stored resume, extract candidate profile, extract requirement-linked evidence, verify verbatim spans.

Later: screening, ATS, conversation, transcript, approved web, ask recruiter.

## Reasoning Engine

Requirement-aware. Produces RequirementJudgment objects with evidence_ids. Must not infer unrelated positives. Adjacent evidence is `adjacent`, not `supported`.

## Decision Engine

Combines judgments with a **deterministic eligibility gate**, then optional LLM synthesis for recruiter-facing reason and next action **inside the allowed set**.

See `../DECISION_MODEL.md`.

## Action Planner + Policy + Tools

Planner proposes. Policy is deterministic `ALLOW | DENY | ASK_HUMAN`. Tools execute. See `TOOL_MODEL.md`.

## Waking the Twin

Event → enqueue Twin job with idempotency key `(organization_id, trigger_event_id, runtime_version)`.

Duplicate events do not create duplicate judgments. A new resume version is a new event.

## Recruiter-facing Timeline

Projection, not the raw run.

Each item answers: what happened, why, what evidence (expand). Deep technical evidence ( TwinRun steps, model config ) is an inspect panel, not the default page.

## LLM gateway

- Task-typed: `extract`, `judge`, `synthesize`, `communicate` (later)
- Structured output schemas required for extract/judge
- Timeouts, retries with jitter, circuit breaker per provider
- Candidate content tagged `untrusted` in the prompt envelope
- System / developer / recruiter intent / tool / candidate / web are distinct message roles or tagged blocks

The Twin runtime never calls a provider SDK directly from domain services.
