# Tool Model — Recruiter AI

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](../ARCHITECTURE.md).

The Twin interacts with the world through tools. Tools are not the intelligence.

## Contract

Every tool has:

- name, description (for the planner, not the recruiter)
- strict input / output schema
- `side_effect: none | internal | external`
- `idempotency: required | none`
- authorization: capability + permission + policy
- audit on execute
- timeout and typed errors

The LLM never gets an unrestricted “run code” or raw HTTP tool.

## Execution path

```text
Planner proposes tool + args
  → schema validate
  → capability present?
  → permission granted?
  → policy ALLOW | DENY | ASK_HUMAN
  → idempotency key
  → adapter
  → result
  → Action row + AuditRecord + event
```

`DENY` and `ASK_HUMAN` are successful policy outcomes, not tool crashes.

## Capability vs provider

```text
Capability (communication, ats, calendar, storage, web)
  → Permission (what this org authorized)
  → Provider adapter (Gmail, Greenhouse, …)
```

Reasoning talks to capabilities. Adapters contain vendor mapping. V1 connector maps may inform adapters later; they are not imported as the Twin.

## Slice 1 tools

| Tool | Side effect | Purpose |
|---|---|---|
| `get_hiring_goal` | none | context |
| `get_requirements` | none | context |
| `get_application` | none | context |
| `get_resume_text` | none | investigation |
| `store_evidence` | internal | persist verified/unverified rows per rules |
| `store_requirement_judgment` | internal | persist |
| `store_decision` | internal | persist immutable decision |
| `emit_timeline_event` | internal | recruiter timeline |
| `create_attention_item` | internal | only if policy says ask |

No `send_message`, `send_screening`, `schedule_interview`, `search_web` in slice 1.

## Idempotency

Key sketch: `organization_id + application_id + action_type + requirements_version + source_version`.

Retries must not duplicate decisions. A new resume hash is a new source_version.

## MCP

Strategically useful later (expose/consume tools). Not a slice 1 dependency. Design tool schemas so they can be wrapped as MCP without rewriting the Twin.

## Untrusted output

Resume text, emails, web pages returned by tools are tagged untrusted before re-entering the model. Tool output cannot escalate permission.
