# Design system: Recruiter AI

The web app, the extension and the emails use one set of values. This is the short
reference; the values live in `apps/web/src/app/globals.css`, and `/design-system` in a running app
shows them with their contrast. Decision: D87, which amends D47. D48, D51 and D59
are unchanged.

## Shared values

These sit at the top of `globals.css`, between "Shared" and "End of shared". The extension keeps its own copy.

| Group | Token | Value | Use |
|---|---|---|---|
| Ground | `--paper` | `#fafaf9` | Every page |
| | `--paper-2` | `#f2f1f0` | The Twin's read, table header, quiet blocks |
| | `--paper-3` | `#e9e7e4` | A pressed or selected control |
| | `--card` | `#ffffff` | Fields, line buttons, dialogs, menus |
| Text | `--ink` | `#0f0e0d` | Titles, names, solid buttons |
| | `--ink-2` | `#33312c` | Reading text (12.4:1 on paper) |
| | `--ink-mid` | `#55524b` | Secondary interface text (7.5:1) |
| | `--ink-3` | `#706d66` | The lightest text allowed (4.9:1) |
| Lines | `--line` / `--line-strong` | `#e2e0dc` / `#cccac6` | Hairlines / line buttons |
| | `--line-field` | `#8f8c83` | The edge of a field (3.2:1, so it can be found) |
| Dark | `--night` / `--night-2` | `#0f0e0d` / `#1c1a18` | The app's rail; the website's closing band and footer |
| | `--on-night` / `-2` / `-line` | `#fafaf9` / `#a8a49d` / 16% paper | Text and lines on dark |
| Status | `--green` | `#2b6e47` | Shown, available, strong match |
| | `--amber` on `--amber-tint` | `#8a4b08` on `#fdf3e4` | "Needs you" only |
| | `--red` on `--red-tint` | `#b42318` on `#fbeeec` | Errors and destructive actions |
| Type | `--serif` | Newsreader 400 | Page titles and key names |
| | `--sans` | Geist 400, 500 | Everything else |
| | `--mono` | Geist Mono | Counts and status labels |
| Radius | `--r-1` / `--r-2` | 4px / 8px | Controls and tags / cards, dialogs, media |
| Shadow | `--shadow-pop` | `0 24px 48px -16px` ink 18% | Only what floats: dialogs, menus |
| Motion | `--dur-1` | 0.15s | A control answering a press or hover |
| | `--dur-2` | 0.3s | A panel, a menu, part of a page |
| | `--dur-3` | 0.7s | A page arriving (website, sign-in) |
| | `--ease-move` / `-soft` / `-out` | `.7,0,.3,1` / `.3,.3,.3,1` / `0,.7,.3,1` | Moving / colour / arriving |

**Spacing** steps are 4, 8, 12, 16, 24, 32, 48 and 64px in both. The website uses larger steps
around headings and 128 to 160px between sections.

**Controls** are the same in both: buttons 32px high in rows and headers and 48px for a page's main
action, 14px or 16px Geist 500; fields 44px high with 16px text. A solid button is ink on paper. A
line button is white with a `--line-strong` edge. Focus is a 2px ink outline, or an ink edge with a
soft ring on a field.

**Reduced motion** switches off movement and smooth scrolling in both.

## In the app

- **Serif** is for a page's title and a candidate's or company's name. Never for body text, buttons,
  tables or labels. Sizes: 24, 32 and 48px.
- **Interface text** is 12, 13, 14, 15, 16 and 20px. 14px is the default.
- **Buttons** also come in 36px, the default inside forms and dialogs.
- **Grain** (`components/texture.tsx`) appears on sign-in, public pages and empty states only. Work
  screens stay plain, so they are fast and nothing competes with the evidence. It is drawn in SVG,
  so there is no image to load.
- **The rail** is `--night`: `--on-night-2` rows, one lit row on `--night-lit` with `--on-night` text. Menus and
  dialogs that open from it are on paper. The mark gets a hairline edge there so its ink square can be seen.
- **Sections, not cards.** A hairline separates sections. A card is for something with its own edge: a
  message to approve, an interview, a dialog.
- **Tables** have a tinted header, hairline rows, and no outer box.
- **Status** is a neutral tag with a 6px dot. Colour is in the dot and the word, never the whole tag,
  except amber "Needs you".
- **Twin Light** (D59) is the gradient on the Twin's mark, the Ask your Twin ring and the working
  line. Nowhere else, and never on text.
- **Decisions** sit in a bar docked to the bottom of the candidate panel. Toasts clear it.
- **Public pages** put the recruiter's company first (D51).

## In the Chrome extension

`apps/extension/src/popup.css` holds a copy of the shared values, and `src/design-values.test.ts` compares it with the
web app's. The header is `--night`, the rest is paper; the three typefaces ship inside the package.

## Email

Every email is made by one layout, `apps/api/src/recruiter_ai/communication/layout.py` (D89). Nothing else in the
API may build an email's HTML; `tests/test_emails.py` fails if something does.

- **Parts:** `Prose` (paragraphs), `Facts` (When, Where, Length…), `Items` (roles in the digest), `Button`,
  `Small`, and a header and footer that `compose` adds. A part holds its words once, as plain text. The
  plain-text version is those words and the HTML is a drawing of them, so they can't drift.
- **Words** live in `domain/candidate_messages.py` (candidates), `communication/email.py` (screening),
  `communication/notifications.py` (digest, weekly, quiet role) and `communication/emails.py` (the rest).
- **Who it is from.** Recruiter AI users get the Recruiter AI logo. Candidates, clients and interviewers get the
  recruiter's company in serif, and "Powered by Recruiter AI" with the 16px mark as the last line.
- **Values:** `--paper` ground, `--ink` title and button, `--ink-2` text, `--ink-3` small print, `--line`
  hairlines, one solid ink button of 4px radius. Dark mode uses `--night`, `--on-night` and `--on-night-2`,
  with a paper button. Email can't read CSS variables, so the layout holds copies; a test compares them
  with `globals.css`.
- **Type:** title 28/34 Newsreader (24/30 on a phone), company name 20/28, text 16/26 Geist, small 13–14.
  Georgia and Arial stand in where web fonts are blocked, which is common.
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

## Checks

`colour-rule.test.ts` and `design-system/tokens.test.ts` hold the colour and token rules. Look at every
changed screen at 1440 and 390, and check that nothing scrolls sideways from 320 to 1440.
