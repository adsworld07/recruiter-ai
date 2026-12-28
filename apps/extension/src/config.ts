/**
 * Recruiter AI Chrome Extension Configuration & Environment Validation.
 *
 * Provides environment-aware API & Web origins, URL validation,
 * origin locking for staging/production builds, and safe URL resolution.
 */

export type AppEnvironment = "local" | "staging" | "production";

export interface EnvironmentConfig {
  mode: AppEnvironment;
  apiUrl: string;
  webUrl: string;
  isApiUrlLocked: boolean;
}

export const DEFAULT_CONFIGS: Record<AppEnvironment, { apiUrl: string; webUrl: string }> = {
  local: {
    apiUrl: "http://localhost:8000",
    webUrl: "http://localhost:3000",
  },
  staging: {
    apiUrl: "https://api-staging.recruiter-ai.example",
    webUrl: "https://app-staging.recruiter-ai.example",
  },
  production: {
    apiUrl: "https://api.recruiter-ai.example",
    webUrl: "https://app.recruiter-ai.example",
  },
};

/**
 * Detect the build environment mode.
 */
export function getAppEnvironment(): AppEnvironment {
  const mode = (typeof import.meta !== "undefined" && import.meta.env?.MODE) || "development";
  if (mode === "production" || mode === "prod") return "production";
  if (mode === "staging") return "staging";
  return "local";
}

/**
 * Validate that an API URL is well-formed, safe, and appropriate for the environment.
 */
export function validateApiUrl(
  url: string | undefined | null,
  env: AppEnvironment = getAppEnvironment()
): { valid: boolean; normalizedUrl?: string; error?: string } {
  if (!url || typeof url !== "string" || !url.trim()) {
    return {
      valid: false,
      error: "API URL is required and cannot be empty.",
    };
  }

  const trimmed = url.trim().replace(/\/+$/, "");

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return {
      valid: false,
      error: `Invalid URL format: "${trimmed}". Must include http:// or https://.`,
    };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return {
      valid: false,
      error: `Unsupported protocol "${parsed.protocol}". Only HTTP and HTTPS are permitted.`,
    };
  }

  const hostnameLower = parsed.hostname.toLowerCase();
  const isLocalHost =
    hostnameLower === "localhost" ||
    hostnameLower === "127.0.0.1" ||
    hostnameLower === "0.0.0.0" ||
    hostnameLower === "::1";

  if (env === "production" || env === "staging") {
    if (parsed.protocol !== "https:") {
      return {
        valid: false,
        error: `${env} builds require secure HTTPS connections. "${trimmed}" is insecure.`,
      };
    }
    if (isLocalHost) {
      return {
        valid: false,
        error: `${env} builds cannot point to localhost (${trimmed}). Configure a valid remote API URL.`,
      };
    }
  }

  return {
    valid: true,
    normalizedUrl: trimmed,
  };
}

/**
 * Derive the corresponding Recruiter AI Web Application URL for a given API URL.
 */
export function deriveWebUrl(apiUrl: string, overrideWebUrl?: string): string {
  if (overrideWebUrl && overrideWebUrl.trim()) {
    const val = validateApiUrl(overrideWebUrl, "local");
    if (val.valid && val.normalizedUrl) {
      return val.normalizedUrl;
    }
  }

  try {
    const parsed = new URL(apiUrl);
    // Local dev: port 8000 -> port 3000
    if (parsed.port === "8000") {
      parsed.port = "3000";
      return parsed.origin;
    }
    // Staging / Production domain conversions
    if (parsed.hostname.startsWith("api-staging.")) {
      parsed.hostname = parsed.hostname.replace("api-staging.", "app-staging.");
      return parsed.origin;
    }
    if (parsed.hostname.startsWith("api.")) {
      parsed.hostname = parsed.hostname.replace("api.", "app.");
      return parsed.origin;
    }
    return parsed.origin;
  } catch {
    return apiUrl;
  }
}

/**
 * Get the active environment configuration.
 */
export function getEnvironmentConfig(): EnvironmentConfig {
  const mode = getAppEnvironment();
  const defaults = DEFAULT_CONFIGS[mode];

  const envApiUrl =
    typeof import.meta !== "undefined" && import.meta.env?.VITE_API_URL
      ? import.meta.env.VITE_API_URL
      : defaults.apiUrl;

  const envWebUrl =
    typeof import.meta !== "undefined" && import.meta.env?.VITE_WEB_URL
      ? import.meta.env.VITE_WEB_URL
      : defaults.webUrl;

  const validation = validateApiUrl(envApiUrl, mode);
  const effectiveApiUrl = validation.valid && validation.normalizedUrl ? validation.normalizedUrl : defaults.apiUrl;
  const effectiveWebUrl = deriveWebUrl(effectiveApiUrl, envWebUrl);

  return {
    mode,
    apiUrl: effectiveApiUrl,
    webUrl: effectiveWebUrl,
    isApiUrlLocked: mode === "production" || mode === "staging",
  };
}

/**
 * Sanitize error messages to prevent bearer tokens or credentials from appearing
 * in recruiter UI, alert banners, or telemetry.
 */
export function sanitizeErrorMessage(message: string): string {
  if (!message || typeof message !== "string") return "An unexpected error occurred.";
  return message
    .replace(/\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+/g, "[REDACTED_TOKEN]")
    .replace(/twy_ext_[A-Za-z0-9_\-]+/gi, "[REDACTED_TOKEN]")
    .replace(/Bearer\s+[A-Za-z0-9_\-\.]+/gi, "Bearer [REDACTED]")
    .replace(/(password|secret|key|token)["']?\s*[:=]\s*["']?[^"'\s,]+/gi, "$1=[REDACTED]");
}
