# Security

## Reporting a vulnerability

Please report it privately: on GitHub, open the **Security** tab and choose **Report a vulnerability**. Do not open a
public issue, and do not include real candidates' data. This is a one-person project with no guaranteed response time.

Only the latest code on `main` is maintained. Nobody outside the project has audited it.

## What the code does

**Workspaces.** Every business row has an `organization_id`, and queries are filtered by it in the repository layer. File
keys start with `org/{organization_id}/`. There is no database row-level security, so a query that forgot the filter
would not be stopped by PostgreSQL.

**Sign-in.**
- Passwords are hashed with Argon2.
- The web session is a signed JWT in an HTTP-only cookie. The Chrome extension uses a one-hour bearer token and a
  rotating refresh token; reusing an old refresh token ends that session.
- Each token is also checked against the database, so signing out, changing a password or suspending an account takes
  effect at once.
- Two roles: admins also manage the team and workspace settings. There is no SSO, SCIM or two-factor sign-in.

**Uploaded files.** A résumé is a stranger's file. Its type is checked by content, and it is opened in a separate process
with limits on time, pages and unpacked size (and on memory, on Linux). Files are served through the API to signed-in
members of the workspace; there are no public links to them.

**Prompt injection.** Résumés, emails and web text are passed to the model as untrusted data. The stronger protection is
after the model: a quote must be found word for word in the résumé, rules decide the lane, and the model has no tool that
sends, rejects or deletes anything.

**Outgoing messages.** Each needs a recorded approval of its exact text and address, which the send step checks again. The
exception is the "application received" email: its wording is approved once per role, then it is sent to each applicant.

Each safeguard with its tests, and what is missing: [RELIABILITY_AND_SAFETY.md](RELIABILITY_AND_SAFETY.md).

**Abuse.** Public forms, sign-in and links are rate-limited, and model calls have daily limits per workspace and in total.

**Secrets.** Keys come from the environment only. Calendar and Greenhouse credentials are encrypted in the database. In
production the API refuses to start with a default `SECRET_KEY`, a local database, insecure cookies or missing keys.

## Personal data

- A candidate can be exported and erased, and each workspace can set how long to keep people. Erasure covers files,
  text, quotes, embeddings and chat, and a nightly check looks for anything left.
- Résumé text is sent to Google Gemini. Names, contact details and protected characteristics are masked when the model
  judges; the step that finds quotes sees the name and contact details, because it records them.
- Views and downloads of a résumé are **not** logged. Staff actions in `/admin` are.

## Before you put it on the internet

Read `production_config_problems` in `apps/api/src/recruiter_ai/infra/settings.py`, set `REGISTRATION_CODES` or
`REGISTRATION_ALLOWED_DOMAINS`, put it behind HTTPS, and back up the database and files. The Compose file is for local
use: its passwords are published in this repository.
