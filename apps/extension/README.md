# Recruiter AI Chrome extension

A small form in the browser toolbar. A recruiter signs in, chooses a role, types a person's details, attaches their
résumé (PDF or Word, up to 10 MB) and adds them. Nobody is contacted.

It does not read, change or run inside any website: there are no content scripts and no background script, and the only
permissions are `storage` (to stay signed in) and the address of your own Recruiter AI server. `src/manifest.test.ts`
and the packaging script fail if that changes.

## Build and install

```bash
npm ci
npm run build:local          # writes dist/, for localhost:8000 and localhost:3000
```

In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and choose
`apps/extension/dist`.

For a server of your own, set its address and package it:

```bash
VITE_API_URL=https://app.example.com VITE_WEB_URL=https://app.example.com npm run package:prod
```

The zip is written to `package/`. Production and staging builds accept only `https` addresses, and the address cannot be
changed in the extension. Add the extension's id to `CORS_EXTENSION_IDS` on the server.

`npm run package:web` rebuilds the local copy that the web app offers under **Settings → Integrations**.

## What happens to someone you add

| You add | Result |
|---|---|
| A résumé | It is read against the role, like any other |
| Details only, found on LinkedIn or Naukri | Held as "Not yet applied". They are not read or judged; you can invite them to apply |
| Details only, found elsewhere | The details are read, marked as self-reported |
| Someone already on the role | Nothing is duplicated |

Your notes are stored with the person and never read as their own words.

## Checks

```bash
npm run typecheck && npm test
```
