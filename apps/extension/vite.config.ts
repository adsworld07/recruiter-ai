import { defineConfig, loadEnv, type Plugin } from "vite";
import { resolve } from "path";
import { fileURLToPath } from "url";

const __dirname = fileURLToPath(new URL(".", import.meta.url));

function generateHostPermissions(apiUrl: string, webUrl: string): string[] {
  const perms = new Set<string>();

  const addOrigin = (raw: string) => {
    try {
      const parsed = new URL(raw);
      perms.add(`${parsed.origin}/*`);
    } catch {
      // ignore unparseable
    }
  };

  addOrigin(apiUrl);
  addOrigin(webUrl);

  if (apiUrl.includes("localhost") || apiUrl.includes("127.0.0.1")) {
    perms.add("http://localhost:8000/*");
    perms.add("http://127.0.0.1:8000/*");
    perms.add("http://localhost:3000/*");
    perms.add("http://127.0.0.1:3000/*");
  }

  return Array.from(perms);
}

function manifestPlugin(mode: string, env: Record<string, string>): Plugin {
  return {
    name: "recruiter-ai-manifest-generator",
    generateBundle() {
      const isProd = mode === "production" || mode === "prod";
      const isStaging = mode === "staging";

      const defaultApi = isProd
        ? "https://api.recruiter-ai.example"
        : isStaging
          ? "https://api-staging.recruiter-ai.example"
          : "http://localhost:8000";

      const defaultWeb = isProd
        ? "https://app.recruiter-ai.example"
        : isStaging
          ? "https://app-staging.recruiter-ai.example"
          : "http://localhost:3000";

      const apiUrl = env.VITE_API_URL || defaultApi;
      const webUrl = env.VITE_WEB_URL || defaultWeb;

      const hostPermissions = generateHostPermissions(apiUrl, webUrl);
      const envLabel = isProd ? "" : isStaging ? " (STAGING)" : " (LOCAL)";

      const manifest = {
        manifest_version: 3,
        name: `Recruiter AI${envLabel}`,
        version: "1.2.0",
        description:
          "Add people to your Recruiter AI roles, with their resume.",
        action: {
          default_popup: "src/popup.html",
          default_title: "Recruiter AI",
          default_icon: {
            "16": "icons/icon-16.png",
            "48": "icons/icon-48.png",
            "128": "icons/icon-128.png",
          },
        },
        icons: {
          "16": "icons/icon-16.png",
          "48": "icons/icon-48.png",
          "128": "icons/icon-128.png",
        },
        permissions: ["storage"],
        host_permissions: hostPermissions,
      };

      this.emitFile({
        type: "asset",
        fileName: "manifest.json",
        source: JSON.stringify(manifest, null, 2),
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, __dirname, "VITE_");

  return {
    plugins: [manifestPlugin(mode, env)],
    build: {
      outDir: "dist",
      emptyOutDir: true,
      modulePreload: false,
      rollupOptions: {
        input: {
          popup: resolve(__dirname, "src/popup.html"),
        },
        output: {
          entryFileNames: "assets/[name].js",
          chunkFileNames: "assets/[name].js",
          assetFileNames: "assets/[name].[ext]",
        },
      },
    },
    test: {
      environment: "node",
    },
  };
});
