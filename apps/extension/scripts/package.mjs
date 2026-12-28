/**
 * Recruiter AI Chrome Extension Packaging & Distribution Script.
 *
 * Builds the extension for the specified environment (local, staging, production),
 * audits the generated Manifest V3 for security and minimal permissions,
 * and produces a clean, distributable zip artifact for recruiter pilot testing.
 */

import { execSync } from "child_process";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { loadEnv } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const distDir = path.resolve(rootDir, "dist");
const packageDir = path.resolve(rootDir, "package");

const targetEnv = process.argv[2] || process.env.EXT_ENV || "production";
const validEnvs = ["local", "staging", "production"];

if (!validEnvs.includes(targetEnv)) {
  console.error(`Invalid environment: "${targetEnv}". Valid options: ${validEnvs.join(", ")}`);
  process.exit(1);
}

// The built-in production and staging addresses are placeholders, so a build without the
// real ones would install fine and then fail to reach Recruiter AI.
if (targetEnv !== "local") {
  const env = loadEnv(targetEnv, rootDir, "VITE_");
  const missing = ["VITE_API_URL", "VITE_WEB_URL"].filter((name) => !env[name]?.trim());
  if (missing.length > 0) {
    console.error(`Set ${missing.join(" and ")} to the deployed https address before packaging for ${targetEnv}.`);
    process.exit(1);
  }
}

const viteMode = targetEnv === "local" ? "development" : targetEnv;

console.log(`\n======================================================`);
console.log(`Packaging Recruiter AI Assistant for: [${targetEnv.toUpperCase()}]`);
console.log(`======================================================\n`);

// 1. Run Vite Build
console.log(`1. Compiling extension assets with mode="${viteMode}"...`);
try {
  execSync(`npx vite build --mode ${viteMode}`, {
    cwd: rootDir,
    stdio: "inherit",
  });
} catch (err) {
  console.error("Vite build failed.");
  process.exit(1);
}

// 2. Validate Manifest V3 Output
console.log(`\n2. Auditing generated Manifest V3...`);
const manifestPath = path.resolve(distDir, "manifest.json");
if (!fs.existsSync(manifestPath)) {
  console.error(`Fatal: dist/manifest.json not found!`);
  process.exit(1);
}

const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));

if (manifest.manifest_version !== 3) {
  console.error(`Fatal: Expected manifest_version 3, got ${manifest.manifest_version}`);
  process.exit(1);
}

// Check permissions
const allowedPermissions = ["storage"];
for (const p of manifest.permissions || []) {
  if (!allowedPermissions.includes(p)) {
    console.error(`Security alert: Unexpected permission "${p}" in manifest!`);
    process.exit(1);
  }
}

// The extension never runs inside other websites.
for (const key of ["content_scripts", "background", "web_accessible_resources"]) {
  if (manifest[key]) {
    console.error(`Security alert: "${key}" must not be in the manifest!`);
    process.exit(1);
  }
}

// Check host permissions - ensure no broad wildcards
for (const hp of manifest.host_permissions || []) {
  if (hp === "<all_urls>" || hp === "*://*/*" || hp.startsWith("http://*") || hp.startsWith("https://*")) {
    console.error(`Security alert: Overly broad host_permission "${hp}" detected!`);
    process.exit(1);
  }
}

// Verify popup HTML
const popupFile = path.resolve(distDir, manifest.action?.default_popup || "src/popup.html");
if (!fs.existsSync(popupFile)) {
  console.error(`Fatal: Popup entrypoint not found: ${popupFile}`);
  process.exit(1);
}

console.log(`  ✓ Manifest V3 valid.`);
console.log(`  ✓ Permissions: ${JSON.stringify(manifest.permissions)}`);
console.log(`  ✓ Host Permissions: ${JSON.stringify(manifest.host_permissions)}`);

// 3. Ensure package output directory
if (!fs.existsSync(packageDir)) {
  fs.mkdirSync(packageDir, { recursive: true });
}

const zipName = `recruiter-ai-extension-v${manifest.version}-${targetEnv}.zip`;
const zipPath = path.resolve(packageDir, zipName);

// Remove existing zip if present
if (fs.existsSync(zipPath)) {
  fs.unlinkSync(zipPath);
}

// 4. Archive dist into clean zip
console.log(`\n3. Creating distribution artifact: ${zipName}...`);
try {
  // Zip contents of distDir directly (excluding any accidental .DS_Store or map files)
  execSync(`zip -r -q "${zipPath}" . -x "*.DS_Store" "*.map"`, {
    cwd: distDir,
    stdio: "inherit",
  });
} catch (err) {
  console.error("Failed to create zip package.");
  process.exit(1);
}

// 5. D31: put the build where the web app serves it, so Settings → Integrations →
//    "Download the extension" works without a store listing. `npm run package:web`
//    builds it for localhost; for a deployment, pass "production" with VITE_API_URL and VITE_WEB_URL set.
if (process.argv.includes("--to-web")) {
  const webDownloads = path.resolve(rootDir, "..", "web", "public", "downloads");
  fs.mkdirSync(webDownloads, { recursive: true });
  const served = path.resolve(webDownloads, "recruiter-ai-assistant.zip");
  fs.copyFileSync(zipPath, served);
  console.log(`  ✓ Copied to ${served} (served at /downloads/recruiter-ai-assistant.zip)`);
}

const stat = fs.statSync(zipPath);
const sizeKb = (stat.size / 1024).toFixed(1);

console.log(`\n======================================================`);
console.log(`🎉 Distribution package created successfully!`);
console.log(`Artifact: ${zipPath}`);
console.log(`Size:     ${sizeKb} KB`);
console.log(`Target:   ${targetEnv.toUpperCase()}`);
console.log(`======================================================\n`);
