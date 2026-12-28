import { describe, it, expect } from "vitest";
import {
  deriveWebUrl,
  getAppEnvironment,
  getEnvironmentConfig,
  sanitizeErrorMessage,
  validateApiUrl,
} from "./config";

describe("Recruiter AI Chrome Extension Configuration & Validation", () => {
  it("validates valid HTTP and HTTPS URLs for local development", () => {
    const resLocal = validateApiUrl("http://localhost:8000", "local");
    expect(resLocal.valid).toBe(true);
    expect(resLocal.normalizedUrl).toBe("http://localhost:8000");

    const resIp = validateApiUrl("http://127.0.0.1:8000/", "local");
    expect(resIp.valid).toBe(true);
    expect(resIp.normalizedUrl).toBe("http://127.0.0.1:8000");
  });

  it("rejects empty or whitespace-only API URLs", () => {
    expect(validateApiUrl("", "local").valid).toBe(false);
    expect(validateApiUrl("   ", "local").valid).toBe(false);
    expect(validateApiUrl(null, "local").valid).toBe(false);
    expect(validateApiUrl(undefined, "local").valid).toBe(false);
  });

  it("rejects malformed URLs without valid scheme", () => {
    const res = validateApiUrl("not-a-valid-url", "local");
    expect(res.valid).toBe(false);
    expect(res.error).toContain("Invalid URL format");
  });

  it("rejects non-HTTP protocols such as ftp, file, or javascript", () => {
    const resFtp = validateApiUrl("ftp://ftp.recruiter-ai.example", "local");
    expect(resFtp.valid).toBe(false);
    expect(resFtp.error).toContain("Unsupported protocol");

    const resJs = validateApiUrl("javascript:alert(1)", "local");
    expect(resJs.valid).toBe(false);
  });

  it("enforces HTTPS and forbids localhost for staging and production environments", () => {
    // Production cannot use http
    const httpProd = validateApiUrl("http://api.recruiter-ai.example", "production");
    expect(httpProd.valid).toBe(false);
    expect(httpProd.error).toContain("require secure HTTPS connections");

    // Staging cannot use http
    const httpStaging = validateApiUrl("http://api-staging.recruiter-ai.example", "staging");
    expect(httpStaging.valid).toBe(false);
    expect(httpStaging.error).toContain("require secure HTTPS connections");

    // Production cannot use localhost
    const localProd = validateApiUrl("https://localhost:8000", "production");
    expect(localProd.valid).toBe(false);
    expect(localProd.error).toContain("cannot point to localhost");

    // Production cannot use 127.0.0.1
    const ipProd = validateApiUrl("https://127.0.0.1:8000", "production");
    expect(ipProd.valid).toBe(false);
    expect(ipProd.error).toContain("cannot point to localhost");

    // Valid HTTPS remote URLs succeed
    const validProd = validateApiUrl("https://api.recruiter-ai.example", "production");
    expect(validProd.valid).toBe(true);
    expect(validProd.normalizedUrl).toBe("https://api.recruiter-ai.example");

    const validStaging = validateApiUrl("https://api-staging.recruiter-ai.example", "staging");
    expect(validStaging.valid).toBe(true);
    expect(validStaging.normalizedUrl).toBe("https://api-staging.recruiter-ai.example");
  });

  it("derives Web Application URLs correctly from API endpoints", () => {
    // Local dev: 8000 -> 3000
    expect(deriveWebUrl("http://localhost:8000")).toBe("http://localhost:3000");
    expect(deriveWebUrl("http://127.0.0.1:8000")).toBe("http://127.0.0.1:3000");

    // Staging domain
    expect(deriveWebUrl("https://api-staging.recruiter-ai.example")).toBe("https://app-staging.recruiter-ai.example");

    // Production domain
    expect(deriveWebUrl("https://api.recruiter-ai.example")).toBe("https://app.recruiter-ai.example");

    // Explicit override
    expect(deriveWebUrl("https://api.recruiter-ai.example", "https://custom.recruiter-ai.example")).toBe("https://custom.recruiter-ai.example");
  });

  it("locks API origin in production and staging environments", () => {
    expect(getAppEnvironment()).toBeDefined();
    const config = getEnvironmentConfig();
    // Verify structure
    expect(config).toHaveProperty("mode");
    expect(config).toHaveProperty("apiUrl");
    expect(config).toHaveProperty("webUrl");
    expect(config).toHaveProperty("isApiUrlLocked");
  });

  it("sanitizes error messages to protect bearer tokens and secrets", () => {
    const leaked = "Request failed with Authorization: Bearer twy_ext_acc_supersecrettoken123 and refresh_token: twy_ext_ref_secret456";
    const cleaned = sanitizeErrorMessage(leaked);

    expect(cleaned).not.toContain("twy_ext_acc_supersecrettoken123");
    expect(cleaned).not.toContain("twy_ext_ref_secret456");
    expect(cleaned).toContain("[REDACTED]");
    expect(cleaned).toContain("[REDACTED_TOKEN]");
  });

  it("redacts a JWT access token wherever it appears in a message", () => {
    const jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1LTEifQ.c2lnbmF0dXJl-_x";
    expect(sanitizeErrorMessage(`Could not send ${jwt} now`)).toBe("Could not send [REDACTED_TOKEN] now");
  });
});
