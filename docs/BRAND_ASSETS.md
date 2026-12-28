# Brand assets: other products' logos in Recruiter AI

The register for every external product's logo that Recruiter AI shows (D60). The code reads one registry,
`apps/web/src/lib/brands.ts`. Tests in
`apps/web/src/lib/brands.test.ts` fail if a brand or a file is missing from this page.

## The rules we hold ourselves to

- **The owner's own file, untouched.** Every file is downloaded from the owner's site and is never redrawn,
  recoloured, cropped, stretched, filtered or put in another shape. svgo removes metadata, whitespace and the
  fixed width/height (the component sets the size). It leaves path data, shapes and numbers exactly as drawn. Each
  optimised file was rendered beside the original at 256px in Chromium: the pixel difference is 0. Simple Icons and other third-party sets are never used.
- **Self-hosted.** The files live in `apps/web/src/assets/brands/`. They are served from our own origin, with no
  hotlinking and no CDN. They are SVG. The Chrome extension shows no other product's logo.
- **Beside the name, never instead of it.** `<BrandLabel>` prints the name with the logo; `<BrandLogo>` stands alone
  only with a `title`, which names it for screen readers.
- **State in words.** Connected, not connected and needs reconnecting are shown by a badge or text. A mark is
  never greyed out to show a state.
- **Approved means two things.** We hold the owner's file, and the owner's published rules allow this use: showing
  that Recruiter AI works with their product. If either is missing the brand is **pending asset**. It shows **no mark,
  only its name as text**, until both are true (2026-12-21: a grey letter tile beside the name
  read as a broken image and added nothing the name did not already say).
- **Clear space and size.** `BrandLabel` keeps 6px between mark and name. Nothing renders below the minimum size
  listed here. Sizes are 16, 20, 24 or 32px.

## Approved

| Brand id | Display name | File | Source (fetched 2026-12-20) | Variants | Min size | Owner's rules we follow |
|---|---|---|---|---|---|---|
| `github` | GitHub | `github-invertocat-black.svg` (light ground), `github-invertocat-white.svg` (dark ground) | GitHub Brand Toolkit, <https://brand.github.com/foundations/logo>, download `https://brand.github.com/GitHub_Logos.zip` → `SVG/GitHub_Invertocat_Black.svg`, `SVG/GitHub_Invertocat_White.svg` | black or white only (GitHub has no colour mark); `color` and `mono` are the same file | 16px (GitHub states none) | "Show integration: use a permitted GitHub logo to inform others that your project integrates with GitHub." Use it less prominently than our own name, never as our logo, never in a way that implies affiliation, and never modified. White or black only, with high contrast and no effects. |
| `google_calendar` | Google Calendar | `google-calendar.svg` | Google's own static host, `https://www.gstatic.com/images/branding/productlogos/calendar_2026/v1/192px.svg` (the current, 2026, Calendar icon). Rules: Google Partner Marketing Hub, "Product co-branding", <https://about.google/brand-resource-center/guidance/apis/>. Google's brand-centre icon downloads need a Partner Marketing Hub sign-in, so the file was taken from the host Google serves it from. | full colour only (Google publishes no monochrome Calendar icon, so none is made) | 16px (Google states none on the public page) | "Use product icons only when necessary", for example "a product UI that indicates an action". The only use is Settings → Calendar, where a recruiter connects or reconnects the calendar. Don't modify the icon or make our own version, and don't imply it comes from Google. The page also asks for a trademark line, which Settings → Calendar shows. |

SHA-256 of the files as committed (after svgo):

| File | SHA-256 |
|---|---|
| `github-invertocat-black.svg` | `c1c03f716c23dcf97395d66ded06e2f3f0d28880f41f2fc565136de3a9ff0da2` |
| `github-invertocat-white.svg` | `2d8912555763b7ab5fa346e534e2baf1b93121cbea6ece047dd3a0819ccd2a3f` |
| `google-calendar.svg` | `ba80dc301aafc50a3d281049170a87097d362882b1aed01960c7d44156cf37e1` |

## Pending asset (text only until the owner's rules allow it)

| Brand id | Display name | What the owner's rules say (read 2026-12-20) | Source | What would unblock it |
|---|---|---|---|---|
| `linkedin` | LinkedIn | Third parties may use the [in] logo only "as a 'Share' button" or "a widget to allow users to easily follow your company page", as a third-party API developer with a client ID, under LinkedIn's API terms. Never use it "in a manner that implies affiliation". The download is PNG only (`LI-In-Bug.png`, 635×540). | <https://brand.linkedin.com/in-logo>, download `in-logo.zip` | Written permission from `trademarkrequest@linkedin.com` for integration labels, and an SVG from LinkedIn. The share button in the posting panel ("Post on LinkedIn") is the use closest to what LinkedIn allows; the operator may want to ask about it first. |
| `indeed` | Indeed | Indeed's marks are used only under an agreement, for "materials, uses, and territories that have been submitted to and pre-approved in writing by Indeed". ATS partner logos sit behind a licence. | <https://www.indeed.com/legal/trademark-guidelines>, <https://www.indeed.com/news/media-kit> | An agreement with Indeed. |
| `naukri` | Naukri | No public brand guidelines or logo files found from Info Edge (India) Ltd, which owns NAUKRI. | Searched 2026-12-20; none official | A request to Info Edge. |
| `greenhouse` | Greenhouse | The co-branding guide is for Greenhouse Partners: "official logo files, unmodified", with no implied endorsement. The files are on Greenhouse's Brandfolder. | <https://brand.greenhouse.com/co-branding-guide>, <https://brand.greenhouse.com/trademark-guidelines> | The operator confirms it is a Greenhouse Partner, or applies at <https://www.greenhouse.com/integration-partner>. Then take the file from the guide's Brandfolder link. |
| `microsoft_outlook` | Microsoft Outlook | Microsoft's logos and product icons "can never be used without an express license". The name may be used to state compatibility truthfully. | <https://www.microsoft.com/en-us/legal/intellectualproperty/trademarks> | A licence from Microsoft. |
| `google_jobs` | Google for Jobs | There is no product icon. Google's guidance for showing compatibility is "Use plain text", and the Google "G" is a Google logo, not a product icon. | <https://about.google/brand-resource-center/guidance/apis/> | Permission through Google's Partner Marketing Hub, or keep plain text. |
| `chrome` | Chrome | "Don't use Google trademarks ... without written permission from Google." The "Available in the Chrome Web Store" badge needs no pre-approval but must link to a live store listing. The extension is a download today (`NEXT_PUBLIC_EXTENSION_STORE_URL` unset). | <https://developer.chrome.com/docs/webstore/branding> | List the extension in the Chrome Web Store and use the badge on "Add to Chrome", or get Google's permission. |
| `whatsapp` | WhatsApp | Meta: use only the files from its WhatsApp brand site, unmodified, with no implied partnership. The site refuses automated download (HTTP 400), so neither the file nor the full rules could be taken from it. | <https://www.meta.com/brand/resources/whatsapp/whatsapp-brand/> | A person downloads the files from Meta's site and confirms that the share and "Open in WhatsApp" buttons are an allowed use. |

## Named in the interface without a logo, on purpose

- **Ashby, Workable, Zoho Recruit.** The API catalog (`GET /v1/settings/integrations`) lists them as `planned`, and
  Settings → Integrations names them in one sentence ("… aren't connected directly yet"). The code supports none
  of them, so they get no logo and no registry entry.
- **Excel, Google Sheets** appear in one API error sentence about old `.xls` files. That's prose, not a label.

## Adding or approving a brand

1. Confirm the owner's rules allow showing the product as an integration, and link the page here.
2. Download the owner's SVG from the owner's site, and run svgo with `preset-default` (turning off
   `removeViewBox`, `convertPathData`, `convertShapeToPath`, `mergePaths`, `cleanupNumericValues` and
   `convertTransform`) plus `removeDimensions`. Check that it renders pixel-identical to the original, then save it to `apps/web/src/assets/brands/`. Record the source URL, the date and
   the SHA-256 above.
3. In `lib/brands.ts`, set `status: "approved"`, list the files per variant and ground, and remove
   `pendingReason`.
4. Review it at `/design-system` → "Other products' logos", at every size, on light and dark ground.
