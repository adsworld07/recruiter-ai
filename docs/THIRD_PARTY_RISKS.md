# Third-party services and terms

What this project touches that belongs to someone else. This is not legal advice, and nothing here claims that any use
complies with anyone's terms. Read the current terms yourself before you use an integration.

## LinkedIn and Naukri

Recruiter AI does not read, scrape or copy anything from LinkedIn or Naukri. What remains:

- **Search links.** The chat can write a search text and a link. The recruiter opens it in their own browser.
- **Job posts.** It prepares text and links that the recruiter posts themselves, and an XML feed of open roles that
  LinkedIn accepts only from companies it approves.
- **Spreadsheets.** It recognises the columns of files the recruiter exported from those sites. Check that your contract
  with the site allows the export and this use of it.
- **Labels.** A recruiter can record that they found someone there, and a candidate can give their own profile link.

LinkedIn's [User Agreement](https://www.linkedin.com/legal/user-agreement) (section 8.2, read 28 December 2026) prohibits
browser extensions that copy profiles or change its pages. Contributions that add such a reader will not be accepted.

## People's data

A person a recruiter adds may not have applied. Depending on where you and they are, laws such as the GDPR or India's
DPDP Act may ask for a legal basis, a notice to the person, and deletion on request. The product can record sources and
erase a person; whether your use is lawful is for you to establish. Some places also regulate automated tools in hiring.

## Other services

Google Gemini, Resend, Google Calendar, Microsoft 365 and Greenhouse are used only with your own accounts and keys, under
those services' terms. GitHub and WhatsApp are only linked to. Résumé text is sent to Gemini; check that your Gemini
plan's data terms suit personal data.

## Logos

Two logos ship with the code: GitHub's and Google Calendar's. Their owners' rules and what was checked are in
[BRAND_ASSETS.md](BRAND_ASSETS.md). No owner has given written permission.

## Packages

Dependencies are not copied into this repository; the lockfiles name exact versions. Most are MIT, BSD, ISC or
Apache-2.0. The others:

| Package | Licence | How it is used |
|---|---|---|
| `sharp-libvips` (prebuilt, optional) | LGPL-3.0-or-later | Installed with Next.js for image resizing; part of a built web image |
| `lightningcss` | MPL-2.0 | Build and test tool |
| `certifi`, `pathspec` | MPL-2.0 | Python packages, used unmodified |
| `caniuse-lite` | CC-BY-4.0 | Browser data used while building |
| `regex` | Apache-2.0 and CNRI-Python | Installed with a test tool only; not in the Docker images |

Anyone who publishes a built Docker image also distributes these packages and must include their notices.

## Known vulnerability: Pillow

`pillow` 13.0.0 (the newest release) is affected by
[GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) / CVE-2026-137940, rated moderate: a crafted
image can crash a program that divides pixels with `ImageMath`. No fixed version exists as of 28 December 2026.
Recruiter AI does not use `ImageMath`, a test checks that nothing it loads does
(`apps/api/tests/test_dependency_audit.py`), and résumés are read in a separate process. The audit in CI accepts this
one advisory only until a fix is published; then the build fails until Pillow is upgraded.
