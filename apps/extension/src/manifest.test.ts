import { describe, it, expect, afterAll } from "vitest";
import fs from "fs";
import os from "os";
import path from "path";
import { execSync } from "child_process";
import { fileURLToPath } from "url";

describe("Recruiter AI Chrome Extension Manifest & Packaging Verification", () => {
  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const rootDir = path.resolve(__dirname, "..");
  const packageDir = path.resolve(rootDir, "package");

  // Each manifest check builds into its own temporary folder, never the shared
  // dist/: anything else using dist/ at the same moment (a dev build, a
  // parallel test, another checkout's tooling) made these tests flaky (G-19).
  function buildInto(mode: "production" | "staging" | "development"): string {
    const outDir = fs.mkdtempSync(path.join(os.tmpdir(), `recruiter-ai-ext-${mode}-`));
    execSync(`npx vite build --mode ${mode} --outDir "${outDir}" --emptyOutDir`, { cwd: rootDir, stdio: "pipe" });
    return outDir;
  }

  it("builds production manifest with minimal permissions and exact host origins", () => {
    const outDir = buildInto("production");

    const manifestPath = path.resolve(outDir, "manifest.json");
    expect(fs.existsSync(manifestPath)).toBe(true);

    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));

    expect(manifest.manifest_version).toBe(3);
    expect(manifest.name).toBe("Recruiter AI"); // D49: the extension says the product's name
    expect(manifest.action.default_title).toBe("Recruiter AI");
    expect(manifest.permissions).toEqual(["storage"]);

    // Must NOT contain broad wildcards
    expect(manifest.host_permissions).not.toContain("<all_urls>");
    expect(manifest.host_permissions).not.toContain("*://*/*");

    // Must contain exact production API and Web origins
    expect(manifest.host_permissions).toContain("https://api.recruiter-ai.example/*");
    expect(manifest.host_permissions).toContain("https://app.recruiter-ai.example/*");

    // Must reference existing popup
    const popupPath = path.resolve(outDir, manifest.action.default_popup);
    expect(fs.existsSync(popupPath)).toBe(true);

    // Must reference icons
    expect(manifest.icons).toHaveProperty("16");
    expect(manifest.icons).toHaveProperty("48");
    expect(manifest.icons).toHaveProperty("128");
  });

  it("builds staging manifest with staging host permissions", () => {
    const manifestPath = path.resolve(buildInto("staging"), "manifest.json");
    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));

    expect(manifest.manifest_version).toBe(3);
    expect(manifest.name).toContain("STAGING");
    expect(manifest.host_permissions).toContain("https://api-staging.recruiter-ai.example/*");
    expect(manifest.host_permissions).toContain("https://app-staging.recruiter-ai.example/*");
  });

  it("builds local development manifest with localhost host permissions", () => {
    const manifestPath = path.resolve(buildInto("development"), "manifest.json");
    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));

    expect(manifest.manifest_version).toBe(3);
    expect(manifest.name).toContain("LOCAL");
    expect(manifest.host_permissions).toContain("http://localhost:8000/*");
    expect(manifest.host_permissions).toContain("http://localhost:3000/*");
  });

  it("refuses to package for production without the deployed address", () => {
    const env = { ...process.env, VITE_API_URL: "", VITE_WEB_URL: "" };
    expect(() => execSync("npm run package:prod", { cwd: rootDir, stdio: "pipe", env })).toThrow(/VITE_API_URL and VITE_WEB_URL/);
  });

  it("produces clean zip distribution artifacts without dev or secret files", () => {
    // Package production
    const env = { ...process.env, VITE_API_URL: "https://app.example.com", VITE_WEB_URL: "https://app.example.com" };
    execSync("npm run package:prod", { cwd: rootDir, stdio: "pipe", env });

    const zipPath = path.resolve(packageDir, "recruiter-ai-extension-v1.2.0-production.zip");
    expect(fs.existsSync(zipPath)).toBe(true);

    // List contents of the zip file
    const zipListing = execSync(`unzip -l "${zipPath}"`, { encoding: "utf-8" });

    // Must contain compiled artifacts
    expect(zipListing).toContain("manifest.json");
    expect(zipListing).toContain("popup.html");
    expect(zipListing).toContain("popup.js");
    expect(zipListing).toContain("popup.css");

    // Must NOT contain sensitive files or source code
    expect(zipListing).not.toContain(".env");
    expect(zipListing).not.toContain(".git");
    expect(zipListing).not.toContain(".ts");
    expect(zipListing).not.toContain("node_modules");
  });

  // Settings → Download the extension serves this file (rebuild it with `npm run package:web`).
  it("commits a download built for local use, at this version", () => {
    const zip = path.resolve(rootDir, "../web/public/downloads/recruiter-ai-assistant.zip");
    const served = JSON.parse(execSync(`unzip -p "${zip}" manifest.json`, { encoding: "utf-8" }));
    const source = JSON.parse(fs.readFileSync(path.resolve(rootDir, "manifest.json"), "utf-8"));
    expect([...served.host_permissions].sort()).toEqual([...source.host_permissions].sort());
    expect(served.version).toBe(source.version);
  });

  it("never runs inside, or asks for access to, any other website", () => {
    const zip = path.resolve(rootDir, "../web/public/downloads/recruiter-ai-assistant.zip");
    const served = execSync(`unzip -p "${zip}" manifest.json`, { encoding: "utf-8" });
    const built = fs.readFileSync(path.resolve(buildInto("development"), "manifest.json"), "utf-8");
    const sources = ["manifest.json", "public/manifest.json"].map((f) => fs.readFileSync(path.resolve(rootDir, f), "utf-8"));
    for (const text of [served, built, ...sources]) {
      const manifest = JSON.parse(text);
      for (const key of ["content_scripts", "background", "web_accessible_resources", "optional_permissions", "optional_host_permissions"]) {
        expect(manifest).not.toHaveProperty(key);
      }
      expect(manifest.permissions).toEqual(["storage"]);
      for (const host of manifest.host_permissions) expect(host).toMatch(/^http:\/\/(localhost|127\.0\.0\.1):(8000|3000)\/\*$/);
    }
    // And the code never looks at a tab.
    const code = ["popup.ts", "api.ts", "storage.ts", "config.ts", "candidate-form.ts"]
      .map((f) => fs.readFileSync(path.resolve(__dirname, f), "utf-8")).join("\n");
    expect(code).not.toMatch(/chrome\.(tabs|scripting|webNavigation|cookies|history)/);
  });

  afterAll(() => {
    // Restore local development build so dist/ is always ready for local testing
    execSync("npm run build:local", { cwd: rootDir, stdio: "pipe" });
  });
});
