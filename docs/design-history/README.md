# Design history

The plans written before the code. They are kept to show how the design started, and they are **not** a description of
what was built: names, scope and some mechanisms changed. For what exists, read [the architecture](../ARCHITECTURE.md),
[the agent architecture](../AGENT_ARCHITECTURE.md) and [the evaluation results](../EVALUATION.md).

| Plan | What changed since |
|---|---|
| [TWIN_RUNTIME.md](TWIN_RUNTIME.md) | The open-ended observe-reason-act loop became a fixed, resumable pipeline |
| [TOOL_MODEL.md](TOOL_MODEL.md) | The model was never given tools. Code calls typed functions; the policy gate has no caller |
| [EVALUATION_PLAN.md](EVALUATION_PLAN.md) | The harnesses exist. Live-model runs in CI do not |
| [DOMAIN_MODEL.md](DOMAIN_MODEL.md), [DATABASE.md](DATABASE.md) | Many more tables. The migrations are the truth |
| [FRONTEND_SEARCH_ROOM_SPEC.md](FRONTEND_SEARCH_ROOM_SPEC.md) | The three-column layout became a role page with a candidate panel |
