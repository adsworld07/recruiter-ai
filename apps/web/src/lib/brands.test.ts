import { readFileSync, readdirSync } from "fs";
import path from "path";
import { BRANDS, BRAND_IDS, brandForSource, sourceDisplayName, type BrandEntry } from "./brands";

const ASSETS = path.resolve(__dirname, "../assets/brands");
const DOC = path.resolve(__dirname, "../../../../docs/BRAND_ASSETS.md");
const REGISTRY_SRC = readFileSync(path.resolve(__dirname, "brands.ts"), "utf8");

describe("brand registry (D60)", () => {
  it.each(BRAND_IDS)("%s has a display name, sizes and either files or a reason", (id) => {
    const b: BrandEntry = BRANDS[id];
    expect(b.name.trim()).not.toBe("");
    expect([16, 20, 24, 32]).toContain(b.minSize);
    expect(b.variants.length).toBeGreaterThan(0);
    if (b.status === "approved") {
      for (const v of b.variants) {
        for (const g of ["light", "dark"] as const) expect(b.assets?.[`${v}-${g}`], `${id} ${v}-${g}`).toBeTruthy();
      }
      expect(b.pendingReason).toBeUndefined();
    } else {
      expect(b.assets).toBeUndefined();
      expect((b.pendingReason ?? "").length).toBeGreaterThan(20);
    }
  });

  const files = readdirSync(ASSETS).filter((f) => !f.startsWith("."));

  it("holds only SVGs, and every file is used by the registry", () => {
    expect(files.length).toBeGreaterThan(0);
    for (const f of files) {
      expect(f).toMatch(/\.svg$/);
      expect(REGISTRY_SRC, `${f} is not imported by lib/brands.ts`).toContain(`@/assets/brands/${f}`);
    }
  });

  it.each(files)("%s is self-contained: no script, no outside reference", (f) => {
    const svg = readFileSync(path.join(ASSETS, f), "utf8");
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).not.toMatch(/<script|<foreignObject|on[a-z]+=/i);
    expect(svg).not.toMatch(/(href|src)="(?!#)/i); // only same-document references
    expect(svg).not.toMatch(/https?:\/\/(?!www\.w3\.org\/)/i);
  });

  it("docs/BRAND_ASSETS.md lists every brand and every file", () => {
    const doc = readFileSync(DOC, "utf8");
    for (const id of BRAND_IDS) expect(doc, id).toContain(`\`${id}\``);
    for (const f of files) expect(doc, f).toContain(f);
  });

  it("maps source platforms to brands and their owners' spelling", () => {
    expect(brandForSource("linkedin")).toBe("linkedin");
    expect(brandForSource("sourcing:linkedin_recruiter")).toBe("linkedin");
    expect(brandForSource("GitHub")).toBe("github");
    expect(brandForSource("internal")).toBeNull();
    expect(brandForSource("apply:google")).toBe("google_jobs");
    expect(brandForSource("apply:direct")).toBeNull();
    expect(brandForSource("greenhouse_import")).toBe("greenhouse");
    expect(brandForSource(undefined)).toBeNull();
    expect(sourceDisplayName("github")).toBe("GitHub");
    expect(sourceDisplayName("linkedin")).toBe("LinkedIn");
    expect(sourceDisplayName("linkedin_recruiter")).toBe("LinkedIn Recruiter");
    expect(sourceDisplayName("referral")).toBe("referral");
  });
});
