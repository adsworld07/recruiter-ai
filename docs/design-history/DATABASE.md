# Initial database model — Recruiter AI

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](../ARCHITECTURE.md).

PostgreSQL 16. UUID primary keys. `organization_id` on every tenant table. Timestamps `timestamptz`. Soft-delete only where legally required; TwinRuns and Decisions are retained.

The first tables. The migrations in `apps/api/alembic/versions/` are the source of truth.

## Tenancy and identity

```text
organizations (
  id uuid pk,
  name text not null,
  created_at timestamptz not null
)

users (
  id uuid pk,
  email citext unique not null,
  password_hash text not null,
  name text,
  created_at timestamptz not null
)

memberships (
  organization_id uuid not null references organizations,
  user_id uuid not null references users,
  role text not null default 'recruiter',
  primary key (organization_id, user_id)
)

recruiter_profiles (
  user_id uuid pk references users,
  organization_id uuid not null,
  preferences jsonb not null default '{}'
)
```

## Hiring

```text
hiring_goals (
  id uuid pk,
  organization_id uuid not null,
  created_by uuid not null,
  title text not null,
  description_raw text not null,
  goal_type text not null default 'hire',
  target_hires int not null default 1,
  status text not null,
  intent_version int not null default 1,
  requirements_version int not null default 1,
  policy_version int not null default 1,
  created_at timestamptz not null,
  updated_at timestamptz not null,
  closed_at timestamptz
)

roles (
  id uuid pk,
  organization_id uuid not null,
  hiring_goal_id uuid not null unique references hiring_goals,
  function_label text,
  seniority text,
  location text,
  summary text,
  structured jsonb not null default '{}'
)

requirements (
  id uuid pk,
  organization_id uuid not null,
  hiring_goal_id uuid not null,
  version int not null,
  name text not null,
  description text not null,
  function_hint text,
  importance text not null,          -- must_have | preferred | nice_to_have
  type text not null,
  evidence_needed text,
  source text not null,              -- recruiter | twin_extracted | confirmed
  confirmation_state text not null,  -- proposed | confirmed | rejected
  created_at timestamptz not null
)
-- unique (hiring_goal_id, version, id) conceptually; id is stable across versions
-- by inserting a new row set per requirements_version
```

## Candidates

```text
candidates (
  id uuid pk,
  organization_id uuid not null,
  email_hash text,                   -- sha256 normalized email, nullable
  email text,
  name text,
  source text not null,
  normalized_profile jsonb not null default '{}',
  created_at timestamptz not null,
  updated_at timestamptz not null
)
-- unique (organization_id, email_hash) where email_hash is not null

candidate_applications (
  id uuid pk,
  organization_id uuid not null,
  candidate_id uuid not null,
  hiring_goal_id uuid not null,
  source text not null,
  stage text not null default 'applied',
  eligibility_status text not null default 'pending',
  current_decision_id uuid,
  current_lane text,
  waiting_for text not null default 'none',
  created_at timestamptz not null,
  updated_at timestamptz not null,
  unique (candidate_id, hiring_goal_id)
)

resume_artifacts (
  id uuid pk,
  organization_id uuid not null,
  candidate_id uuid not null,
  application_id uuid not null,
  s3_key text not null,
  content_sha256 text not null,
  mime_type text,
  parse_status text not null,
  extracted_text text,
  parse_version text,
  created_at timestamptz not null
)
```

## Intelligence records

```text
candidate_evidence (
  id uuid pk,
  organization_id uuid not null,
  application_id uuid not null,
  requirement_id uuid,
  source_type text not null,
  source_id uuid,
  source_locator jsonb,
  verbatim_text text not null,
  state text not null,
  relevance text,
  function_relevance text,
  verified boolean not null,
  extraction_version text not null,
  verifier_version text not null,
  twin_run_id uuid,
  created_at timestamptz not null
)

requirement_judgments (
  id uuid pk,
  organization_id uuid not null,
  application_id uuid not null,
  requirement_id uuid not null,
  twin_run_id uuid not null,
  state text not null,
  evidence_ids uuid[] not null,
  reason text not null,
  unknowns jsonb not null default '[]',
  contradictions jsonb not null default '[]',
  created_at timestamptz not null
)

decisions (
  id uuid pk,
  organization_id uuid not null,
  application_id uuid not null,
  hiring_goal_id uuid not null,
  decision_type text not null,
  lane text not null,
  eligibility_status text not null,
  reason text not null,
  evidence_ids uuid[] not null,
  requirement_states jsonb not null,
  function_state jsonb,
  next_action text not null,
  twin_run_id uuid,
  decision_policy_version text not null,
  created_by text not null,          -- twin | recruiter | hiring_manager | system
  created_at timestamptz not null
)
-- no updates
```

## Twin runtime

```text
twin_runs (
  id uuid pk,
  organization_id uuid not null,
  trigger_event_id uuid,
  hiring_goal_id uuid,
  application_id uuid,
  status text not null,
  runtime_version text not null,
  model_config_version text not null,
  prompt_version text not null,
  context_snapshot jsonb not null,   -- ids + versions; not full resume
  steps jsonb not null default '[]',
  evidence_ids uuid[] not null default '{}',
  decision_id uuid,
  planned_actions jsonb not null default '[]',
  policy_results jsonb not null default '[]',
  errors jsonb not null default '[]',
  started_at timestamptz,
  completed_at timestamptz
)

twin_events (
  id uuid pk,
  organization_id uuid not null,
  hiring_goal_id uuid,
  application_id uuid,
  twin_run_id uuid,
  type text not null,
  payload jsonb not null,
  created_at timestamptz not null
)

timeline_events (
  id uuid pk,
  organization_id uuid not null,
  application_id uuid not null,
  twin_run_id uuid,
  title text not null,
  why text not null,
  evidence_ids uuid[] not null default '{}',
  sort_key bigint not null,
  created_at timestamptz not null
)

twin_states (
  hiring_goal_id uuid pk,
  organization_id uuid not null,
  current_focus jsonb,
  pending_questions jsonb not null default '[]',
  pending_actions jsonb not null default '[]',
  waiting_for text,
  next_wakeup_at timestamptz,
  last_run_id uuid,
  updated_at timestamptz not null
)

domain_events (
  id uuid pk,
  organization_id uuid not null,
  type text not null,
  payload jsonb not null,
  processed_at timestamptz,
  created_at timestamptz not null
)
```

## Attention, memory, actions, audit

```text
attention_items (
  id uuid pk,
  organization_id uuid not null,
  hiring_goal_id uuid,
  application_id uuid,
  priority text not null,
  reason text not null,
  context jsonb not null,
  status text not null,              -- open | resolved
  created_at timestamptz not null,
  resolved_at timestamptz,
  resolved_by uuid
)

memory_records (
  id uuid pk,
  organization_id uuid not null,
  scope text not null,               -- recruiter | organization | hiring_goal | candidate | process | decision
  scope_id uuid,
  content text not null,
  source text not null,
  confirmation_state text not null,
  confidence_internal real,
  expires_at timestamptz,
  created_at timestamptz not null,
  updated_at timestamptz not null
)

actions (
  id uuid pk,
  organization_id uuid not null,
  twin_run_id uuid,
  application_id uuid,
  action_type text not null,
  tool text not null,
  arguments jsonb not null,
  policy_result text not null,
  idempotency_key text not null unique,
  status text not null,
  result jsonb,
  created_at timestamptz not null,
  completed_at timestamptz
)

audit_records (
  id uuid pk,
  organization_id uuid not null,
  actor_type text not null,
  actor_id text not null,
  action text not null,
  resource_type text,
  resource_id uuid,
  twin_run_id uuid,
  policy_result text,
  ip inet,
  created_at timestamptz not null
)
```

## pgvector (later, same database)

```text
retrieval_chunks (
  id uuid pk,
  organization_id uuid not null,
  application_id uuid,
  kind text not null,
  text text not null,
  embedding vector(n),
  created_at timestamptz not null
)
```

Not used for eligibility. Not in the first vertical slice unless retrieval is needed for long resumes.

## Indexes (minimum)

- `(organization_id, id)` pattern on hot tables
- `candidate_applications (hiring_goal_id, eligibility_status)`
- `candidate_evidence (application_id)`
- `timeline_events (application_id, sort_key)`
- `domain_events (processed_at) where processed_at is null`
- `actions (idempotency_key)` unique
