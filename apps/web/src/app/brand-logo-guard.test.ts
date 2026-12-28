/**
 * D60 guard: an external product named as a LABEL in the interface carries its logo
 * through <BrandLogo>/<BrandLabel>, and nothing draws a brand by other means.
 *
 * A label is a short visible name: a JSX text node of at most five words, a `name="…"`
 * prop, or a `label: "…"` entry. Running prose is not a label: a logo in the middle of
 * a sentence breaks the reading and names nothing new (D60); a
 * full sentence (ending . … ! ?) is prose too.
 *
 * One logo per anchor: an action inside a row or panel whose heading already carries
 * that brand's logo ("Post on LinkedIn" in the LinkedIn row) is covered by the heading,
 * so the check looks for the SAME brand within the enclosing block.
 */
import { readFileSync, readdirSync, statSync } from "fs";
import path from "path";
import { BRANDS, BRAND_IDS } from "@/lib/brands";

const SRC = path.resolve(__dirname, "..");

/** Files that name products only as data or logic: ids, enums, request payloads, copy built for the API. */
const LOGIC_FILES = new Set([
  "lib/api.ts",
  "lib/brands.ts",
  "lib/canonical-state.ts",
  "lib/search-room-api.ts",
  "lib/sourcing-api.ts",
  "app/design-system/tokens.ts",
  "app/sitemap.ts",
]);

/** Labels that cannot or must not carry a logo, each with its reason. */
const EXEMPT: { file: string; text: string; why: string }[] = [
  { file: "components/hiring-workspace/candidates-tab.tsx", text: "From LinkedIn", why: "an <option>: it cannot hold an image" },
  { file: "components/hiring-workspace/candidates-tab.tsx", text: "From Naukri", why: "an <option>: it cannot hold an image" },
  { file: "components/hiring-workspace/candidates-tab.tsx", text: "From GitHub", why: "an <option>: it cannot hold an image" },
  { file: "components/hiring-workspace/candidates-tab.tsx", text: "LinkedIn", why: "a CSV header and a column id, not shown as a label" },
];

const BRAND_WORDS = [...new Set(BRAND_IDS.flatMap((id) => [BRANDS[id].name, BRANDS[id].name.split(" ").pop()!]))]
  .filter((w) => !["Calendar", "Jobs", "Outlook"].includes(w))
  .concat(["Microsoft", "Google"]);
const BRAND_RE = new RegExp(`\\b(${BRAND_WORDS.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})\\b`);

/** The brand ids a piece of text names ("Check with Google" → both Google products). */
function brandsIn(text: string): string[] {
  return BRAND_IDS.filter((id) => {
    const name = BRANDS[id].name;
    const first = name.split(" ")[0];
    return text.includes(name) || text.includes(first === "Google" || first === "Microsoft" ? first : name.split(" ").pop()!);
  });
}

function walk(dir: string, out: string[] = []): string[] {
  for (const f of readdirSync(dir)) {
    const p = path.join(dir, f);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(tsx?|ts)$/.test(f) && !/\.test\.tsx?$/.test(f)) out.push(p);
  }
  return out;
}
const files = walk(SRC).map((p) => ({ rel: path.relative(SRC, p).split(path.sep).join("/"), src: readFileSync(p, "utf8") }));
const display = files.filter((f) => !LOGIC_FILES.has(f.rel));

/** Short visible names in a file, with their line numbers. */
function labels(src: string): { line: number; text: string }[] {
  const out: { line: number; text: string }[] = [];
  const lines = src.split("\n");
  lines.forEach((l, i) => {
    const t = l.trim();
    if (/^(\/\/|\*|\/\*|\{\/\*)/.test(t)) return; // comments
    const found: string[] = [];
    // A JSX text line (`  LinkedIn profile`) between tags, or text inside one line's tags.
    if (!/[<>{}=;()"'`]/.test(t) && t.length > 0) found.push(t);
    for (const m of l.matchAll(/>([^<>{}]+)</g)) found.push(m[1].trim());
    for (const m of l.matchAll(/\bname="([^"]+)"/g)) found.push(m[1]);
    for (const m of l.matchAll(/\blabel: "([^"]+)"/g)) found.push(m[1]);
    for (const text of found) {
      if (!text || /[.…!?]$/.test(text)) continue; // a sentence: prose
      if (text.split(/\s+/).length <= 5 && BRAND_RE.test(text)) out.push({ line: i + 1, text });
    }
  });
  return out;
}

describe("brand logos (D60 guard)", () => {
  it("no lucide brand stand-ins", () => {
    const offenders = files
      .filter((f) => /from "lucide-react"/.test(f.src))
      .filter((f) => /import\s*\{[^}]*\b(Linkedin|Github|Gitlab|Chrome|Chromium|Slack|Twitter|Facebook|Instagram|Figma|Trello|Dribbble)\b[^}]*\}\s*from "lucide-react"/.test(f.src))
      .map((f) => f.rel);
    expect(offenders).toEqual([]);
  });

  it("no hand-drawn brand icons", () => {
    const offenders = files
      .filter((f) => /function\s+(Linkedin|LinkedIn|Github|GitHub|Google|Chrome|Indeed|Naukri|Greenhouse|WhatsApp|Whatsapp|Outlook|Microsoft)\w*Icon\b/.test(f.src))
      .map((f) => f.rel);
    expect(offenders).toEqual([]);
  });

  it("every brand named as a label carries <BrandLogo> or <BrandLabel>", () => {
    const missing: string[] = [];
    for (const f of display) {
      const lines = f.src.split("\n");
      for (const { line, text } of labels(f.src)) {
        if (EXEMPT.some((e) => e.file === f.rel && e.text === text)) continue;
        if (lines[line - 1].includes("aria-label=")) continue; // not visible text
        // The same line or the four before it (the label's own logo), or the enclosing block for that brand.
        const own = lines.slice(Math.max(0, line - 5), line).join("\n");
        if (/<Brand(Logo|Label)\b|\bbrand(=|: )["{]/.test(own)) continue;
        const block = lines.slice(Math.max(0, line - 30), line + 15).join("\n");
        if (brandsIn(text).some((id) => block.includes(`brand="${id}"`) || block.includes(`brand: "${id}"`))) continue;
        missing.push(`${f.rel}:${line} "${text}"`);
      }
    }
    expect(missing).toEqual([]);
  });

  it("each exemption still matches a real label, so the list cannot rot", () => {
    for (const e of EXEMPT) {
      const f = display.find((d) => d.rel === e.file);
      expect(f, e.file).toBeTruthy();
      expect(labels(f!.src).map((l) => l.text), `${e.file} "${e.text}"`).toContain(e.text);
    }
  });
});
