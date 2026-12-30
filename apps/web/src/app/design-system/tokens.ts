/**
 * The colours of the Recruiter AI design system (docs/DESIGN_SYSTEM.md), for the places CSS
 * cannot reach: page metadata, the installed app's manifest, the contrast table on
 * /design-system and the tests. Mirrors `:root` in globals.css; tokens.test.ts fails if the
 * two disagree.
 */

export const COLOURS = {
  ground: "#f3f5f4",
  panel: "#ffffff",
  "panel-hover": "#f7f9f8",
  well: "#ebefed",
  "well-2": "#dde3e0",
  text: "#16201c",
  "text-2": "#43504a",
  "text-3": "#596660",
  rule: "#dbe1de",
  "rule-2": "#bfc9c4",
  "rule-field": "#7d8a84",
  action: "#14523f",
  "action-2": "#0d3b2d",
  "action-wash": "#e5efea",
  "on-action": "#ffffff",
  shown: "#14613f",
  "shown-wash": "#e5f1ea",
  clay: "#a03d12",
  "clay-wash": "#fbece3",
  marker: "#ffed9e",
  "marker-line": "#e3bd2b",
  caution: "#715300",
  "caution-wash": "#f6f0de",
  possible: "#4f5d56",
  danger: "#a3173c",
  "danger-2": "#7f0f2d",
  "danger-wash": "#fbeaee",
  "source-linkedin": "#0a66c2",
} as const;

export type ColourName = keyof typeof COLOURS;

/** Where each pair is used. `min` is the WCAG AA threshold that applies: 4.5 for text, 3 for a graphic. */
export interface Pair { fg: ColourName; bg: ColourName; use: string; min: 4.5 | 3 }

const T = (fg: ColourName, bg: ColourName, use: string): Pair => ({ fg, bg, use, min: 4.5 });
const G = (fg: ColourName, bg: ColourName, use: string): Pair => ({ fg, bg, use, min: 3 });

/** Every text and background pair in use, plus the graphics a person must see. */
export const PAIRS: Pair[] = [
  T("text", "ground", "Text on the page"),
  T("text", "panel", "Text on panels, dialogs and the top bar"),
  T("text", "panel-hover", "Text on a hovered row"),
  T("text", "action-wash", "The assessment summary, a sent message, a selected row"),
  T("text", "marker", "A quoted line of evidence"),
  T("text-2", "ground", "Secondary text on the page"),
  T("text-2", "panel", "Secondary text on panels"),
  T("text-2", "panel-hover", "Secondary text on a hovered row"),
  T("text-2", "well", "Counts on tabs, a candidate's initials"),
  T("text-2", "action-wash", "Secondary text on a selected row or the summary"),
  T("text-3", "ground", "Meta text on the page"),
  T("text-3", "panel", "Meta text on panels, table column names"),
  T("text-3", "panel-hover", "Meta text on a hovered row"),
  T("text-3", "well", "The lightest pair: a disabled send button"),
  T("text-3", "action-wash", "Meta text on a selected row"),
  T("action", "panel", "Links, the open place, text buttons, the AI tag"),
  T("action", "ground", "Links on the page"),
  T("action", "action-wash", "A chosen filter, initials, a hovered menu row"),
  T("on-action", "action", "The primary button, the sign-in panel"),
  T("on-action", "action-2", "The primary button, hovered"),
  T("shown", "panel", "Shown, Live, Shortlisted"),
  T("shown", "panel-hover", "Shown, on a hovered row"),
  T("shown", "action-wash", "Shown, on a selected row"),
  T("shown", "shown-wash", "A success message"),
  T("clay", "clay-wash", "Needs you"),
  T("clay", "ground", "The Needs you heading"),
  T("clay", "panel", "A count of people who need you"),
  T("caution", "panel", "Partly shown, Sources disagree"),
  T("caution", "caution-wash", "A caution message"),
  T("possible", "panel", "Possible match"),
  T("possible", "panel-hover", "Possible match, on a hovered row"),
  T("possible", "action-wash", "Possible match, on a selected row"),
  T("danger", "panel", "Not met, errors"),
  T("danger", "ground", "Errors on the page"),
  T("danger-2", "danger-wash", "An error message"),
  T("on-action", "danger", "The destructive button"),
  T("on-action", "danger-2", "The destructive button, hovered"),
  T("source-linkedin", "panel", "The LinkedIn link in the candidate table"),
  G("rule-field", "panel", "The edge of a field or checkbox"),
  G("rule-field", "ground", "The edge of a drop area"),
  G("action", "ground", "The focus outline"),
  G("action", "panel", "The logo's brackets, the bar under the open place"),
  G("shown", "panel", "The filled status square"),
  G("clay", "panel", "The Needs you dot"),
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

/** WCAG 2 contrast ratio between two hex colours. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
