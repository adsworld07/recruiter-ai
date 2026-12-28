# Contributing

Thank you for looking. This is a one-person project, so replies may take a while.

The code is licensed under AGPL-3.0-only. By opening a pull request you agree that your contribution is under the same
licence and that you have the right to give it.

## Reporting a bug

Open an issue with what you did, what you expected and what happened. Use invented people: never paste a real résumé,
name, email address, key or log line about a candidate. Report security problems
[privately](docs/SECURITY.md#reporting-a-vulnerability).

## Changing code

1. For anything bigger than a small fix, open an issue first.
2. Set up as in [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md).
3. Add a test that fails without your change.
4. Run the checks below, and open a pull request against `main`. CI runs the same ones.

```bash
(cd apps/api && .venv/bin/ruff check src/ --select F821 && .venv/bin/python -m pytest -q)
(cd apps/web && npm run typecheck && npm test && npm run build)
(cd apps/extension && npm run typecheck && npm test)
```

A database change needs an Alembic migration. A new dependency needs a licence compatible with AGPL-3.0 and a reason.

## What will not be accepted

These are the [principles](docs/PRODUCT_PRINCIPLES.md) the product is built on:

- a total score or percentage for a candidate;
- a finding shown without a checked quote, or a setting that turns the check off;
- rejecting or contacting a candidate without a recorded decision by a person;
- anything that reads or copies profiles from LinkedIn, Naukri or similar sites;
- real people's data, in tests, examples or screenshots.
