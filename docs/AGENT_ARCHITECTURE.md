# Agent architecture

The assistant, called "your Twin" in the app, is **a controlled workflow with model calls inside it**, not a model that
picks its own next step. Code decides what runs, with which data, and what happens to the answer. The model reads,
quotes, compares and drafts.

Two things a reader might expect are not here:

- **No provider function calling.** The model is never handed tools. It returns JSON that must fit a schema, and code acts on it.
- **No open-ended planning loop.** A multi-step planner exists as a schema and is not used.

There are two workflows: a durable pipeline that reads a résumé, and a chat that answers questions about a role.

## Who decides what

| Step | Model | Deterministic code |
|---|---|---|
| Draft a role | Writes the description and proposed requirements | Validates; nothing is live until the recruiter confirms |
| Read the file | | Text extraction in a limited process, hidden text removed, unreadable files held |
| Find evidence | Proposes quotes for each requirement | Finds each quote in the source. Not found: marked unverified and never used |
| Judge a requirement | Proposes a state and cites evidence | Drops unverified citations, applies contracts, adds up job dates |
| Rule someone out | Must agree twice, with a verifiable quote | Asks for the second reading; downgrades the finding if the two differ |
| Eligibility and group | No say | Rules only ([`eligibility.py`](../apps/api/src/recruiter_ai/intelligence/eligibility.py), [`shortlisting.py`](../apps/api/src/recruiter_ai/agents/shortlisting.py)) |
| Explain | Writes a short note | Composes the "why" from stored data; keeps the note only if it does not contradict it |
| Ask the candidate | Drafts one question | Chooses which gaps may be asked about; nothing is sent |
| Send, shortlist, reject | No access | A person, through an authenticated endpoint |

## Workflow 1: reading a résumé

Started by an upload, an import, an application on the job page, a forwarded email or the extension. Each creates a job row;
the worker runs [`process_candidate_job`](../apps/api/src/recruiter_ai/twin/runtime.py).

```mermaid
stateDiagram-v2
  [*] --> Received
  Received --> Parsing
  Parsing --> Understanding: text found
  Parsing --> Recruiter: scanned or unreadable
  Understanding --> Verifying: quotes proposed
  Verifying --> Judging: offsets stored
  Judging --> Completed: settled by rules
  Judging --> Planning: a must-have is unclear
  Planning --> Recruiter: question drafted, waits for approval
  Recruiter --> Evaluating: approved, sent and answered
  Evaluating --> Completed
  Completed --> [*]
```

Each stage saves its output before the next begins and skips work already saved, so a crash costs at most one stage. The
run record keeps the versions of the prompts, the rules and the requirements, the model that answered, and the steps
taken.

**How candidate information moves**

1. *Extract* sees the résumé with protected details masked. It still sees the name and contact details, because it records them.
2. *Judge* sees the résumé with the name, email, phone and protected details masked, and the verified quotes as data.
3. *Note* sees only states and reasons, not the résumé.
4. Logs hold ids, stages and error types. Résumé text and prompts are not logged or kept in the call ledger.

**One question at most.** If a must-have is unclear and the person applied for this role, the model drafts one screening
question. The run then stops at a recruiter's approval. After an answer, the same judging code runs again on both sources.

## Workflow 2: chat about a role

```mermaid
flowchart TB
  Q["Question"] --> P{"About a protected<br/>characteristic?"}
  P -- yes --> N["Declined"]
  P -- no --> R{"Rules can<br/>read it?"}
  R -- yes --> T
  R -- no --> C["Model names one of<br/>17 intents"] --> T["Python function<br/>queries this workspace"]
  T --> O["Typed blocks:<br/>text, table, evidence"]
  T --> F["Numbered facts"] --> M["Model writes a sentence<br/>citing fact ids"] --> V{"Every name, number<br/>and claim in a cited fact?"}
  V -- yes --> O
  V -- no --> D["Sentence dropped,<br/>facts shown"] --> O
```

- The dispatch is tool use with the choice constrained: the model may name an intent, and
  [`engine.py`](../apps/api/src/recruiter_ai/twin/search_room/engine.py) runs the matching typed function from
  [`tools.py`](../apps/api/src/recruiter_ai/twin/search_room/tools.py). The model never writes a query or sees another workspace.
- "Who has X?" is answered from stored judgments, often with no model call.
- A question about one résumé sends that whole résumé, masked. Quotes in the answer are checked like any other evidence.
- "Shortlist Mina" returns a card to confirm. "Email Mina" is refused, with directions to the page where a person can do it.

![An answer in the chat, with the people and sources it rests on](screenshots/chat.png)

## Structured output

Every call goes through [`LLMGateway.complete_structured`](../apps/api/src/recruiter_ai/llm/gateway.py):

- The task fixes the model and a Pydantic schema. The schema is sent to Gemini and the answer is validated again on return.
- An answer that does not validate is asked for once more. A second bad answer is an error, never a guess.
- Messages carry a trust level. Résumés, email and web text are labelled as data, never as instructions.
- Each call is recorded with task, model, prompt version, input hash, tokens, latency and result, without its text.

## Errors and retries

| Failure | What happens |
|---|---|
| Provider busy, 429, 5xx or timeout (90 s) | One quick retry on the same model, then backoff from about 15 s to 10 min, 8 attempts |
| Answer does not fit the schema | Asked again once |
| Workspace's daily model limit reached | The job waits for the reset and loses no attempt |
| Worker dies | The lease expires; the sweep queues a first read once more, then asks the recruiter |
| Same job delivered twice | Row lock and claim id: one worker proceeds |
| Candidate erased while being read | The run stops and writes nothing |
| Retries exhausted | A "needs you" item for the recruiter. The person is never marked as unsuitable |

The configured model is never silently swapped for another.

## Human approval boundaries

| Action | Who | Enforced where |
|---|---|---|
| Publish requirements | Recruiter confirms | API |
| Shortlist, reject, hold | Recruiter, with a reason | API; stored beside the model's read, not over it |
| Screening question, invitation, any message to one person | Recruiter approves the exact text and address | Checked again in the worker just before sending ([`tasks.py`](../apps/api/src/recruiter_ai/communication/tasks.py)) |
| "We received your application" email | Recruiter approves the wording once, per role | Then sent to each applicant automatically |

## Known gaps

- `policy/engine.py`, an allow-list for autonomous actions, is tested but has no caller.
- Embedding a résumé happens in the parsing stage. If that call fails the read fails, although nothing uses the vectors
  yet. This happened to 1 of 16 candidates in [one evaluation run](EVALUATION.md#results).
- `outbox_events` and its poller are scaffolding: no code writes to that table.
