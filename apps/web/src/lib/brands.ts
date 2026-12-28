/**
 * The one registry of external products Recruiter AI names in its interface (D60, proposed).
 *
 * Every <BrandLogo> reads from here, so an unknown brand is a type error. A brand is
 * "approved" only when we hold the owner's own file AND the owner's published rules
 * allow this use (showing that Recruiter AI works with the product). Otherwise it is "pending":
 * <BrandLogo> shows the name as text only, never a guessed or redrawn logo, and the
 * reason is recorded here and in docs/BRAND_ASSETS.md.
 *
 * Files live in src/assets/brands/ and are served from our own origin (no hotlinking).
 */
import githubBlack from "@/assets/brands/github-invertocat-black.svg";
import githubWhite from "@/assets/brands/github-invertocat-white.svg";
import googleCalendar from "@/assets/brands/google-calendar.svg";

/** Next gives a static import as { src }, Vite (tests) as a string. */
type AssetImport = string | { src: string };
export const assetUrl = (a: AssetImport): string => (typeof a === "string" ? a : a.src);

export type BrandSize = 16 | 20 | 24 | 32;
export type BrandVariant = "color" | "mono";
/** The ground the logo sits on. The app has no dark theme today; the design system shows both. */
export type BrandGround = "light" | "dark";

export interface BrandEntry {
  /** The product's name exactly as its owner writes it. */
  name: string;
  status: "approved" | "pending";
  /** Approved: the official files, per variant and ground. */
  assets?: Partial<Record<`${BrandVariant}-${BrandGround}`, AssetImport>>;
  /** Variants the owner allows. "color" is the owner's primary mark (GitHub's is black or white). */
  variants: readonly BrandVariant[];
  /** Smallest size we render it at. */
  minSize: BrandSize;
  /** Pending: why there is no logo yet. */
  pendingReason?: string;
}

export const BRANDS = {
  github: {
    name: "GitHub",
    status: "approved",
    // brand.github.com: the Invertocat appears only in black or white; "Show integration" is a permitted use.
    assets: { "color-light": githubBlack, "color-dark": githubWhite, "mono-light": githubBlack, "mono-dark": githubWhite },
    variants: ["color", "mono"],
    minSize: 16,
  },
  google_calendar: {
    name: "Google Calendar",
    status: "approved",
    // Google's co-branding guidance: a product icon may show a product UI action (connecting a calendar).
    // Full colour only: Google publishes no monochrome Calendar icon, so none is made.
    assets: { "color-light": googleCalendar, "color-dark": googleCalendar },
    variants: ["color"],
    minSize: 16,
  },
  google_jobs: {
    name: "Google for Jobs",
    status: "pending",
    variants: ["color"],
    minSize: 16,
    pendingReason:
      "Google for Jobs has no product icon, and Google's guidance says to show compatibility in plain text. The Google \"G\" needs Google's permission.",
  },
  linkedin: {
    name: "LinkedIn",
    status: "pending",
    variants: ["color", "mono"],
    minSize: 16,
    pendingReason:
      "LinkedIn allows third parties the [in] logo only as a Share button or Follow widget under its API terms, and publishes it as PNG only. Needs trademarkrequest@linkedin.com.",
  },
  indeed: {
    name: "Indeed",
    status: "pending",
    variants: ["color"],
    minSize: 16,
    pendingReason: "Indeed licenses its logos only under a signed agreement, for uses it has approved in writing.",
  },
  naukri: {
    name: "Naukri",
    status: "pending",
    variants: ["color"],
    minSize: 16,
    pendingReason: "Info Edge publishes no brand guidelines or logo files. Needs a request to Info Edge.",
  },
  greenhouse: {
    name: "Greenhouse",
    status: "pending",
    variants: ["color", "mono"],
    minSize: 16,
    pendingReason:
      "Greenhouse's co-branding guide is for Greenhouse Partners. Pending the operator confirming Recruiter AI's partner status.",
  },
  microsoft_outlook: {
    name: "Microsoft Outlook",
    status: "pending",
    variants: ["color"],
    minSize: 16,
    pendingReason: "Microsoft's product icons can't be used without an express licence from Microsoft.",
  },
  chrome: {
    name: "Chrome",
    status: "pending",
    variants: ["color"],
    minSize: 16,
    pendingReason:
      "The Chrome logo needs Google's written permission. The \"Available in the Chrome Web Store\" badge applies only once the extension is listed there.",
  },
  whatsapp: {
    name: "WhatsApp",
    status: "pending",
    variants: ["color", "mono"],
    minSize: 16,
    pendingReason:
      "Meta requires its official WhatsApp files from its brand site, which refuses automated download. Needs a person to download and check them.",
  },
} as const satisfies Record<string, BrandEntry>;

export type BrandId = keyof typeof BRANDS;
export const BRAND_IDS = Object.keys(BRANDS) as BrandId[];

export const brandName = (id: BrandId): string => BRANDS[id].name;

/** The brand whose owner-spelled name this is exactly ("Google Calendar" → google_calendar), or null. */
export const brandByName = (name: string | null | undefined): BrandId | null =>
  BRAND_IDS.find((id) => BRANDS[id].name === name) ?? null;

/**
 * The brand behind a candidate's source platform or a source label, when it is one.
 * "linkedin_recruiter" is LinkedIn's product, so it carries LinkedIn's mark.
 */
export function brandForSource(source: string | null | undefined): BrandId | null {
  // "sourcing:github" (found with the extension), "apply:linkedin" (applied through a shared link), "greenhouse_import".
  const s = (source ?? "").toLowerCase().replace(/^(sourcing|apply):/, "").trim();
  if (s === "linkedin" || s === "linkedin_recruiter" || s === "linkedin recruiter") return "linkedin";
  if (s === "naukri") return "naukri";
  if (s === "github") return "github";
  if (s === "greenhouse" || s === "greenhouse_import") return "greenhouse";
  if (s === "indeed") return "indeed";
  if (s === "whatsapp") return "whatsapp";
  if (s === "google") return "google_jobs"; // the job-page channel Google reads
  return null;
}

/** A source platform's name as its owner writes it ("github" → "GitHub", "linkedin_recruiter" → "LinkedIn Recruiter"). */
export function sourceDisplayName(source: string): string {
  const s = source.toLowerCase().replace(/^(sourcing|apply):/, "");
  if (s === "linkedin_recruiter") return "LinkedIn Recruiter";
  const id = brandForSource(s);
  return id ? brandName(id) : source;
}
