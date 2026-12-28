# Reliability and safety

What is implemented, where, and which tests check it. Tests are in [`apps/api/tests`](../apps/api/tests). What is missing is
listed at the end, with the same weight. For reporting a vulnerability and running this on the internet, see
[SECURITY.md](SECURITY.md).

"Tested" here means automated tests with a scripted model, on one developer's machine and in CI. This has not run in
production, been load-tested or been audited by anyone outside the project.

## Grounding

| Safeguard | Tests |
|---|---|
| A quote that isn't in the source can't support a finding | `test_verifier`, `test_evidence_offsets`, `test_evidence_integrity_contract` |
| Silence or ambiguity never becomes a "no" | `test_silence_is_not_denial`, `test_evidence_semantics_regression` |
| A negative on a must-have needs a second, independent reading | `test_contradiction_corroboration` |
| The model can't choose the group | `test_shortlisting_lanes`, `test_eligibility_semantics` |
| A chat sentence with an unsupported name, number or claim is dropped | `test_search_room_faithfulness`, `test_search_room_open_questions` |

## Untrusted files and text

A résumé is a file from a stranger that is opened by a parser and read by a model.

- Uploads are limited to 10 MB, and the type is read from the bytes, not the name (`test_uploads_and_rate_limits`).
- PDF and Word files are opened in a **separate process** with limits: 60 s, 30 s of CPU, 50 pages, 60 MB unpacked, and 200 MB
  of extra memory on Linux. The result returns as JSON, never pickle. A file that breaks a limit is held for the recruiter and the
  worker goes on ([`file_reader.py`](../apps/api/src/recruiter_ai/intelligence/file_reader.py), `test_hostile_files`).
- White, microscopic and off-page text is removed before the model reads, and the recruiter is told (`test_hidden_text`).
- Instructions inside a résumé reach the model labelled as data. The label is the weak part. The strong part is that the
  model has no tool to misuse, its quotes are checked, and rules pick the group.

## Background work

The queue may lose, repeat or reorder jobs. PostgreSQL holds the truth.

- **Commit, then queue.** A job can't run before its row exists, and a row whose job was lost is queued again by a sweep
  every 15 seconds (`test_enqueue_after_commit`, `test_job_recovery`).
- **One reader at a time.** A row lock, a claim id and a 180-second lease renewed every minute (`test_job_reliability`).
- **Resumable stages.** Finished stages are skipped. A read cut off by a crash is resumed once, then handed to the recruiter
  (`test_interrupted_reads`).
- **Bounded retries.** Eight attempts, with backoff and jitter, only for errors that can pass (`test_llm_timeouts`).
- **Visible failure.** When work can't finish, the recruiter gets an item saying so, and the person isn't marked down.
- **Dead worker noticed.** The worker renews a heartbeat in Redis. `/readyz` reports "not ready" within two minutes of it
  dying (`test_worker_health`).

## Spending limits

Model calls are counted in the database per workspace, per public job page and in total each day. At the limit, reading waits
for the reset and the chat says so (`test_daily_ai_limit`).

## Nothing leaves without a person

- A message to a candidate is a draft until a recruiter approves it. The approval records who, when, the exact text and the
  address. The worker checks all of it again just before sending, and refuses if anything changed (`test_screening_approval`,
  `test_candidate_journey`).
- If the email provider's answer is lost, the message is marked unconfirmed and a person settles it. It is not resent
  blindly.
- One exception by design: an "application received" email goes out automatically, in wording the recruiter approved for that
  role (`test_acknowledgement`).
- No code path lets the model reject anyone.

## Access and isolation

- Every query for business data goes through a repository bound to one workspace. Another workspace's id gives a 404
  (`test_tenancy`, `test_tenancy_matrix`, `test_tenant_storage`).
- Passwords use Argon2. Sessions are HTTP-only cookies, checked against the database on every request, so signing out or
  suspending someone works at once (`test_session_and_link_hygiene`, `test_security_t3`).
- Candidate links carry signed tokens stored as hashes. Sign-in, public forms and links are rate-limited.
- In production the API refuses to start with a default secret, a local database, insecure cookies or missing keys
  (`test_production_guard`).

## Personal data

- Export and erasure for one person, covering files, text, quotes, embeddings and chat. Erasing someone while they are being
  read stops the read. A nightly job looks for leftovers (`test_data_rights`, `test_erasure_wins_over_reading`).
- Logs and the model-call ledger hold no résumé text or prompts (`test_logs_hold_no_resume_text`, `test_llm_call_records`).
- Protected details, names and contacts are masked before judging (`test_fairness`, `test_fairness_phone`).

## Errors people see

API errors share one shape, with a code and a plain sentence. Provider and database details go to the server log with a
correlation id, not to the browser. A busy model gives a 503 with "try again", a daily limit a 429.

## What is missing or weak

- **No row-level security in the database.** Isolation depends on the repository layer and its tests.
- **A failed embedding call fails the whole read**, though no screen uses the vectors. It should be optional or retried.
- **Rate limiting fails open**: if Redis is down, requests are allowed.
- **The API container runs as root**, and the memory limit on file parsing does nothing on macOS.
- **Masking is pattern matching.** It can miss a detail, and it can't stop inference from context.
- **No tracing or metrics backend.** There are structured logs, the call ledger and a staff dashboard.
- **No load test, penetration test or bias audit.**
- Résumé text goes to Google's Gemini API. Whether that suits real applicants' data is for whoever runs it to settle.
- Views and downloads of a résumé are not logged.
- One known dependency advisory is [accepted](THIRD_PARTY_RISKS.md#known-vulnerability-pillow).
