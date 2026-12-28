/**
 * The Recruiter AI design system (docs/DESIGN_SYSTEM.md; Ink palette D47, Twin Light D59, D87) for the places CSS cannot reach: page metadata, the PWA
 * manifest, the contrast table on /design-system and the tests that hold the
 * colour rule and AA contrast. Mirrors `:root` in globals.css; the test
 * `tokens.test.ts` fails if the two disagree.
 */

export const COLOURS = {
  paper: "#fafaf9",
  "paper-2": "#f2f1f0",
  "paper-3": "#e9e7e4",
  ink: "#0f0e0d",
  "ink-2": "#33312c",
  white: "#ffffff",
  "surface-hover": "#f6f5f4",
  "text-secondary": "#55524b",
  "text-tertiary": "#706d66",
  border: "#e2e0dc",
  "border-strong": "#cccac6",
  "border-input": "#8f8c83",
  "twin-light-1": "#1d4ed8",
  "twin-light-2": "#0891b2",
  "twin-light-3": "#5eead4",
  "judgment-possible": "#5b6a80",
  needs: "#8a4b08",
  "needs-subtle": "#fdf3e4",
  success: "#2b6e47",
  "success-subtle": "#edf4ef",
  danger: "#b42318",
  "danger-hover": "#8a1c1c",
  "danger-subtle": "#fbeeec",
  info: "#44596d",
  "info-subtle": "#eef1f3",
  "source-linkedin": "#0a66c2",
} as const;

export type ColourName = keyof typeof COLOURS;

/**
 * Twin Light (D59): the Twin's gradient. 120deg on shapes (the mark, the
 * glyph, Ask your Twin's ring), left to right on lines (the working line).
 * Used only by the three components named in colour-rule.test.ts.
 */
export const TWIN_LIGHT = {
  stops: [COLOURS["twin-light-1"], COLOURS["twin-light-2"], COLOURS["twin-light-3"]] as const,
  middle: 0.55,
  shapes: 120,
} as const;

/** Where each pair is used. `min` is the WCAG AA threshold that applies. */
export interface Pair { fg: ColourName; bg: ColourName; use: string; min: 4.5 | 3 }

const T = (fg: ColourName, bg: ColourName, use: string): Pair => ({ fg, bg, use, min: 4.5 });
const G = (fg: ColourName, bg: ColourName, use: string): Pair => ({ fg, bg, use, min: 3 });

/** Every text and background pair in use, plus the graphics a person must see. */
export const PAIRS: Pair[] = [
  T("ink", "paper", "Body text and headings on the page ground"),
  T("ink", "white", "Text on cards, dialogs, panels"),
  T("ink", "surface-hover", "Text on a hovered row"),
  T("ink", "paper-2", "Text on tinted panels, table headers, the side rail"),
  T("ink", "paper-3", "The selected place, chip or filter"),
  T("ink-2", "paper", "Reading text: quotes, resumes, public pages"),
  T("ink-2", "white", "Reading text on cards"),
  T("text-secondary", "paper", "Secondary ink on the page; the wordmark's \"Hire\""),
  T("text-secondary", "white", "Secondary ink on cards"),
  T("text-secondary", "paper-2", "Secondary ink on wells"),
  T("text-secondary", "surface-hover", "Secondary ink on a hovered row"),
  T("text-tertiary", "paper", "Meta text on the page"),
  T("text-tertiary", "white", "Meta text on cards"),
  T("text-tertiary", "paper-2", "Meta text on wells (the lightest pair)"),
  T("text-tertiary", "surface-hover", "Meta text on a hovered row"),
  T("paper", "ink", "The recruiter's primary button, initials on the account avatar"),
  T("paper", "ink-2", "The primary button, hovered"),
  T("paper", "ink", "Paper on ink (the selected segment, the mark's Y)"),
  T("ink", "white", "Twin lines, counts and labels on cards (ink since D59; the glyph marks them)"),
  T("ink", "paper", "Twin lines, counts and labels on the page"),
  T("text-secondary", "white", "\"What I did\" lines on cards (secondary ink)"),
  T("text-secondary", "paper", "\"What I did\" lines and \"Now:\" on the page"),
  T("white", "ink", "Ask your Twin and the composer's send button (ink fill)"),
  T("white", "ink-2", "Ask your Twin, hovered"),
  T("judgment-possible", "white", "Possible match on cards and table rows"),
  T("judgment-possible", "paper", "Possible match on the page"),
  T("judgment-possible", "surface-hover", "Possible match on a hovered row"),
  T("judgment-possible", "paper-2", "Possible match on a well"),
  T("needs", "needs-subtle", "\"Needs you\""),
  T("needs", "white", "\"Needs you\" on a card"),
  T("needs", "paper", "\"Needs you\" on the page"),
  T("needs", "paper-2", "\"Needs you\" on a tinted panel"),
  T("success", "white", "Meets: judgment text on cards"),
  T("success", "paper", "Meets: on the page"),
  T("success", "paper-2", "Meets: on a tinted panel"),
  T("success", "success-subtle", "Meets: on its tint"),
  T("danger", "white", "Errors, does not meet: on cards"),
  T("danger", "paper", "Errors: on the page"),
  T("danger", "danger-subtle", "Errors: on their tint"),
  T("danger", "paper-2", "Errors: on a tinted panel"),
  T("danger-hover", "danger-subtle", "An error notice"),
  T("white", "danger", "Destructive button"),
  T("white", "danger-hover", "Destructive button, hovered"),
  T("info", "white", "Information text"),
  T("info", "info-subtle", "Information badge"),
  T("source-linkedin", "white", "The LinkedIn source label"),
  G("ink", "paper", "Ask your Twin's edge on the page: the ink button inside its ring (graphic)"),
  G("ink", "white", "Ask your Twin's edge on a card or panel (graphic)"),
  G("ink", "white", "The glyph's front square, which gives it its shape (graphic)"),
  G("judgment-possible", "white", "The Possible match dot (graphic)"),
  G("success", "white", "The Strong match dot (graphic)"),
  G("border-input", "white", "A field's border (graphic)"),
  G("border-input", "paper", "A field's border on the page (graphic)"),
  G("ink", "paper", "The focus ring (graphic)"),
];

/**
 * Twin Light's stops against the grounds they sit on. Shown for the record, not
 * held to 3:1: the gradient is decoration (WCAG 1.4.11 asks 3:1 only of what a
 * person needs to see to use a control or understand it). Ask your Twin's edge
 * is its ink fill (above); the glyph's shape is its ink square; the working
 * line and the glyph are aria-hidden and the words beside them say the same.
 */
export const DECORATIVE: { fg: ColourName; bg: ColourName; use: string }[] = [
  { fg: "twin-light-1", bg: "paper", use: "Twin Light, first stop (blue), on the page" },
  { fg: "twin-light-2", bg: "paper", use: "Twin Light, middle stop (cyan), on the page" },
  { fg: "twin-light-3", bg: "paper", use: "Twin Light, last stop (aqua), on the page" },
  { fg: "twin-light-1", bg: "white", use: "Twin Light, first stop, on a card" },
  { fg: "twin-light-2", bg: "white", use: "Twin Light, middle stop, on a card" },
  { fg: "twin-light-3", bg: "white", use: "Twin Light, last stop, on a card" },
];

function channel(c: number) {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

export function luminance(hex: string): number {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
