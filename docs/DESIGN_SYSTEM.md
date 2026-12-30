# Design system: Recruiter AI

The web app, the Chrome extension and the emails share one visual identity. This page explains the
choices. The values live in `apps/web/src/app/globals.css`, and `/design-system` in a running app shows them
with their contrast.

## The idea

**Every claim cites its source.** Recruiter AI reads resumes and says what they show, so the interface is built
like a well-edited page: quiet around the edges, with the quoted line as the brightest thing on it.

- **The mark** is a pair of square brackets around a highlighted line, the way an editor marks a quoted source.
- **The marker** is a yellow highlight behind a person's own words. It is used for nothing else, so a recruiter can
  scan a page for evidence.
- **The assistant speaks in plain sentences**, led by a small outlined `AI` tag. No gradients, glows or sparkles.

## Colour

Three colours carry meaning. Nothing decorative uses them.

| Colour | Tokens | Means |
|---|---|---|
| Evergreen | `--action`, `--shown` | What you can do, and what is shown to be true |
| Clay | `--clay` | This waits on you |
| Marker | `--marker` | A person's own words, quoted as evidence |

| Group | Token | Value | Contrast |
|---|---|---|---|
| Surfaces | `--ground` / `--panel` | `#f3f5f4` / `#ffffff` | |
| | `--well` / `--well-2` | `#ebefed` / `#dde3e0` | |
| Text | `--text` | `#16201c` | 15.3:1 on ground |
| | `--text-2` | `#43504a` | 7.7:1 |
| | `--text-3` | `#596660` | 5.5:1, the lightest text allowed |
| Lines | `--rule` / `--rule-2` | `#dbe1de` / `#bfc9c4` | Dividers / button edges |
| | `--rule-field` | `#7d8a84` | 3.6:1, so a field can be found |
| Action | `--action` / `--action-2` | `#14523f` / `#0d3b2d` | White on it 9.1:1 |
| | `--action-wash` / `--action-edge` | `#e5efea` / `#b4cfc3` | Selected rows, the assessment panel |
| Status | `--shown` | `#14613f` | 7.5:1 |
| | `--clay` on `--clay-wash` | `#a03d12` on `#fbece3` | 5.7:1 |
| | `--caution` on `--caution-wash` | `#715300` on `#f6f0de` | 6.3:1 |
| | `--possible` | `#4f5d56` | 6.9:1. Undecided is grey, never a warning |
| | `--danger` on `--danger-wash` | `#a3173c` on `#fbeaee` | 6.6:1 |
| Evidence | `--text` on `--marker` | on `#ffed9e` | 14.2:1 |

Status is never colour alone. Each has a word and a small square: filled (shown), half filled (partly), empty (not
settled).

## Type

| Face | Use |
|---|---|
| Schibsted Grotesk 600, 700 | Page titles, section titles, people's names in the record |
| IBM Plex Sans 400, 500, 600 | Everything you read or press |
| IBM Plex Mono 500 | Counts, keyboard shortcuts, the `AI` tag |

Sizes: 12, 13, 14 (the default), 15, 17, 20, 26 and 38px. All three are open fonts (`THIRD_PARTY_NOTICES.md`).

## Shape, space and motion

- **Corners:** 4px for tags and small controls, 6px for buttons and fields, 10px for panels and dialogs.
- **Space:** 4, 8, 12, 16, 24, 32, 48 and 64px.
- **Shadow** belongs to things that float: menus (`--lift-2`), dialogs and the candidate record (`--lift-3`).
- **Motion:** 0.12s for a control, 0.22s for a panel. Reduced motion switches it off.
- **Controls:** 32px in rows, 36px in forms, 46px for a page's main action. One evergreen button per task; the
  rest are white with an edge. Focus is a 2px evergreen outline.

## Layout

- **A top bar**, not a sidebar: Overview, Roles (with the last five roles in a menu) and People, then New role, help
  and the account. On a phone the same places sit along the foot of the screen.
- **Every page starts with a white band** holding its title, and its tabs if it has any. The work sits below on the
  grey ground, 1216px wide at most.
- **Overview** puts the work that waits on you first. What the assistant did and what waits on others sit beside
  it, and give up their column when there is nothing to say. Roles follow in a table.
- **A role** opens on its candidates. The assistant's summary and its chat share a second tab, side by side.
- **A candidate** opens in a sheet docked to the right, over the list, with previous and next. The decision buttons
  sit beside the name. Each requirement is one row: the claim and where it stands on the left, the quote it rests on
  on the right.
- **Public pages** show the recruiter's company first. Recruiter AI is one small line at the foot.

## States

| State | How it looks |
|---|---|
| Loading | Grey blocks in the shape of what is coming |
| The assistant is working | A 2px line with an evergreen block moving along it, only while work is really running |
| Empty | A dashed panel that says what goes here and offers the one next step |
| Error | A rose panel with an icon, what happened, and Retry |
| Success | A short message at the foot of the screen, with Undo where that is possible |

## In the Chrome extension

`apps/extension/src/popup.css` holds a copy of the values, and `src/design-values.test.ts` compares it with the web
app's. The role sits in a grey band at the top, the person's details below, and the one action stays in view while
the form scrolls. The typefaces ship inside the package.

## Email

Every email is made by one layout, `apps/api/src/recruiter_ai/communication/layout.py`. Nothing else in the API may
build an email's HTML; `tests/test_emails.py` fails if something does.

- **Parts:** `Prose` (paragraphs), `Facts` (When, Where, Length…), `Items` (roles in the digest), `Button`,
  `Small`, and a header and footer that `compose` adds. A part holds its words once, as plain text. The
  plain-text version is those words and the HTML is a drawing of them, so they can't drift.
- **Words** live in `domain/candidate_messages.py` (candidates), `communication/email.py` (screening),
  `communication/notifications.py` (digest, weekly, quiet role) and `communication/emails.py` (the rest).
- **Who it is from.** Recruiter AI users get the Recruiter AI logo. Candidates, clients and interviewers get the
  recruiter's company name in the heading face, and "Powered by Recruiter AI" with the 16px mark as the last line.
- **Look:** a white sheet with a 4px evergreen top edge on the grey ground. Who sent it is above the sheet, and why
  is below it. Dark mode has its own small set of colours, kept in the layout. Email can't read CSS variables, so the
  layout holds copies; a test compares them with `globals.css` and checks their contrast.
- **Type:** title 26/32 Schibsted Grotesk (23/29 on a phone), company name 18/28, text 16/26 IBM Plex Sans, small
  13 to 14. Arial stands in where web fonts are blocked, which is common.
- **Build:** tables and inline styles, 600px at most, nothing scrolls sideways at 320px, under 100 KB. No SVG,
  script or form. One button per email, with its address written out under it. Only `http(s)` addresses
  become links.
- **Images** are three PNGs in `apps/web/public/email/`, drawn at three times their size, with alt text. Their
  addresses are the same in every email: never add anything per person, a pixel or a redirect.
- **Approval screens** show the real thing. `EmailPreview` in the web app displays the HTML made by the
  sender's own renderer (`POST /v1/messages/render`); only the private link and a time not yet chosen are
  placeholders.

**To see them all:** `cd apps/api && .venv/bin/python -m scripts.email_gallery --open`. It sends nothing. Each
email is shown on desktop, at 320px, in dark mode, with images and web fonts off, and as plain text. A new
email must be added to `samples()` there, which is also the list the tests check.

## Brand files

| File | Where it is used |
|---|---|
| `apps/web/src/components/brand-mark.tsx` | The mark and the wordmark in the app |
| `apps/web/public/recruiter-ai-mark.svg` (same as `src/app/icon.svg`) | The tile, and the source of every PNG icon |
| `apps/web/src/app/favicon.ico`, `apple-icon.png`, `public/icon-*.png` | Browser tab and installed app |
| `apps/web/public/email/*.png` | Emails, drawn at three times their size |
| `apps/extension/public/icons/` | The extension |

## Checks

`design-rules.test.ts` (web and extension), `design-system/tokens.test.ts`, `design-values.test.ts` and
`tests/test_emails.py` hold the rules above: no colour outside a token, the marker only behind quotes, clay never on
a judgment, no gradients. Look at every changed screen at 1440 and 390, and check that nothing scrolls sideways from
320 to 1440.
