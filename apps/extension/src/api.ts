/**
 * Recruiter AI API client for Chrome Extension.
 *
 * Implements bearer token authorization, single-flight token refresh,
 * request timeouts, candidate import with multipart resume uploads,
 * client-side file validation, and sanitized error classification.
 */

import { sanitizeErrorMessage, validateApiUrl } from "./config";
import {
  getStoredBaseUrl,
  getStoredTokens,
  setStoredTokens,
} from "./storage";
import type {
  AuthTokens,
  CandidateImportPayload,
  CandidateImportResult,
  HiringGoalSummary,
  SourcingRunSummary,
} from "./types";

// ── Custom Error Classes ──────────────────────────────────────────────────

export class RecruiterAiApiError extends Error {
  constructor(
    message: string,
    public readonly status?: number,
    public readonly code?: string
  ) {
    super(sanitizeErrorMessage(message));
    this.name = "RecruiterAiApiError";
  }
}

export class AuthenticationError extends RecruiterAiApiError {
  constructor(message = "Session expired. Please log in again.") {
    super(message, 401, "AUTH_EXPIRED");
    this.name = "AuthenticationError";
  }
}

export class AuthorizationError extends RecruiterAiApiError {
  constructor(message = "You do not have permission to perform this action.") {
    super(message, 403, "FORBIDDEN");
    this.name = "AuthorizationError";
  }
}

export class InactiveRunError extends RecruiterAiApiError {
  constructor(message = "Cannot import candidates into an inactive sourcing run.") {
    super(message, 409, "INACTIVE_RUN");
    this.name = "InactiveRunError";
  }
}

export class PayloadTooLargeError extends RecruiterAiApiError {
  constructor(message = "Resume file exceeds 10MB size limit.") {
    super(message, 413, "PAYLOAD_TOO_LARGE");
    this.name = "PayloadTooLargeError";
  }
}

export class UnsupportedFileError extends RecruiterAiApiError {
  constructor(message = "Unsupported file format. Only PDF (.pdf) and DOCX (.docx) files are supported.") {
    super(message, 415, "UNSUPPORTED_MEDIA_TYPE");
    this.name = "UnsupportedFileError";
  }
}

export class ValidationError extends RecruiterAiApiError {
  constructor(message = "Invalid candidate data provided.") {
    super(message, 422, "VALIDATION_ERROR");
    this.name = "ValidationError";
  }
}

export class NetworkError extends RecruiterAiApiError {
  constructor(message = "Unable to connect to Recruiter AI server. Please check your network connection.") {
    super(message, 0, "NETWORK_ERROR");
    this.name = "NetworkError";
  }
}

export class ConfigurationError extends RecruiterAiApiError {
  constructor(message = "Recruiter AI extension API URL configuration is invalid.") {
    super(message, 0, "CONFIG_ERROR");
    this.name = "ConfigurationError";
  }
}

// ── API Client Implementation ─────────────────────────────────────────────

export class RecruiterAiApiClient {
  private baseUrl: string | null = null;
  private refreshPromise: Promise<string> | null = null;
  private requestTimeoutMs = 30000;

  constructor(baseUrl?: string) {
    if (baseUrl) {
      this.setBaseUrl(baseUrl);
    }
  }

  async getBaseUrl(): Promise<string> {
    if (!this.baseUrl) {
      this.baseUrl = await getStoredBaseUrl();
    }
    const check = validateApiUrl(this.baseUrl, "local");
    if (!check.valid || !check.normalizedUrl) {
      throw new ConfigurationError(check.error || "Invalid API configuration");
    }
    return check.normalizedUrl;
  }

  setBaseUrl(url: string): void {
    const check = validateApiUrl(url, "local");
    if (!check.valid || !check.normalizedUrl) {
      throw new ConfigurationError(check.error || "Invalid API URL");
    }
    this.baseUrl = check.normalizedUrl;
  }

  private async fetchWithTimeout(url: string, options: RequestInit = {}): Promise<Response> {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), this.requestTimeoutMs);

    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
      });
      return response;
    } catch (err: any) {
      if (err.name === "AbortError") {
        throw new NetworkError("Request timed out after 30 seconds. Please try again.");
      }
      throw new NetworkError(
        `Unable to connect to Recruiter AI API. Please verify network connectivity and API origin.`
      );
    } finally {
      clearTimeout(timeoutId);
    }
  }

  async login(email: string, password: string): Promise<AuthTokens> {
    const base = await this.getBaseUrl();
    let res: Response;
    try {
      res = await this.fetchWithTimeout(`${base}/v1/auth/extension/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
    } catch (err: any) {
      if (err instanceof RecruiterAiApiError) throw err;
      throw new NetworkError("Failed to reach login service.");
    }

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      const rawDetail = typeof errData.detail === "string" ? errData.detail : "";

      if (res.status === 401) {
        throw new AuthenticationError(rawDetail || "Invalid email or password.");
      }
      if (res.status === 403) {
        throw new AuthorizationError(
          rawDetail || "Your account is not authorized to use the Recruiter AI extension."
        );
      }
      if (res.status === 429) {
        throw new RecruiterAiApiError("Too many login attempts. Please wait a moment and try again.", 429);
      }
      throw new RecruiterAiApiError(rawDetail || "Authentication failed.", res.status);
    }

    const data: AuthTokens = await res.json();
    await setStoredTokens(data);
    return data;
  }

  async refreshTokens(): Promise<string> {
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    this.refreshPromise = (async () => {
      try {
        const tokens = await getStoredTokens();
        if (!tokens?.refresh_token) {
          throw new AuthenticationError("No active session to refresh.");
        }

        const base = await this.getBaseUrl();
        const res = await this.fetchWithTimeout(`${base}/v1/auth/extension/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: tokens.refresh_token }),
        });

        if (!res.ok) {
          await setStoredTokens(null);
          throw new AuthenticationError("Session expired or revoked. Please log in again.");
        }

        const data = await res.json();
        const updated: AuthTokens = {
          ...tokens,
          access_token: data.access_token,
          refresh_token: data.refresh_token || tokens.refresh_token,
          expires_in: data.expires_in,
        };
        await setStoredTokens(updated);
        return data.access_token;
      } catch (err: any) {
        await setStoredTokens(null);
        if (err instanceof RecruiterAiApiError) throw err;
        throw new AuthenticationError("Session expired. Please log in again.");
      } finally {
        this.refreshPromise = null;
      }
    })();

    return this.refreshPromise;
  }

  async logout(): Promise<void> {
    const tokens = await getStoredTokens();
    if (tokens?.refresh_token) {
      try {
        const base = await this.getBaseUrl();
        await this.fetchWithTimeout(`${base}/v1/auth/extension/revoke`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: tokens.refresh_token }),
        });
      } catch {
        // Clear local credentials even if revocation request fails
      }
    }
    await setStoredTokens(null);
  }

  private async fetchWithAuth(url: string, options: RequestInit = {}): Promise<Response> {
    const tokens = await getStoredTokens();
    if (!tokens?.access_token) {
      throw new AuthenticationError("Not authenticated. Please sign in.");
    }

    const headers = new Headers(options.headers || {});
    headers.set("Authorization", `Bearer ${tokens.access_token}`);

    let res = await this.fetchWithTimeout(url, { ...options, headers });

    // Handle 401 with automatic token refresh single-retry
    if (res.status === 401) {
      try {
        const newToken = await this.refreshTokens();
        headers.set("Authorization", `Bearer ${newToken}`);
        res = await this.fetchWithTimeout(url, { ...options, headers });
      } catch {
        await setStoredTokens(null);
        throw new AuthenticationError("Session expired. Please log in again.");
      }

      if (res.status === 401) {
        await setStoredTokens(null);
        throw new AuthenticationError("Session expired. Please log in again.");
      }
    }

    return res;
  }

  async getMe(): Promise<any> {
    const base = await this.getBaseUrl();
    const res = await this.fetchWithAuth(`${base}/v1/auth/extension/me`);
    if (!res.ok) {
      if (res.status === 401) throw new AuthenticationError();
      if (res.status === 403) throw new AuthorizationError();
      const errData = await res.json().catch(() => ({}));
      throw new RecruiterAiApiError(errData.detail || "Failed to load user profile", res.status);
    }
    return res.json();
  }

  async listHiringGoals(): Promise<HiringGoalSummary[]> {
    const base = await this.getBaseUrl();
    const res = await this.fetchWithAuth(`${base}/v1/hiring-goals`);
    if (!res.ok) {
      if (res.status === 401) throw new AuthenticationError();
      if (res.status === 403) throw new AuthorizationError();
      const errData = await res.json().catch(() => ({}));
      throw new RecruiterAiApiError(errData.detail || "Failed to load hiring goals", res.status);
    }
    const data = await res.json();
    return (data || []).map((g: any) => ({
      id: g.id,
      title: g.title,
      status: g.status,
      target_hires: g.target_hires,
    }));
  }

  async listSourcingRuns(goalId: string): Promise<SourcingRunSummary[]> {
    const base = await this.getBaseUrl();
    const res = await this.fetchWithAuth(`${base}/v1/hiring-goals/${goalId}/sourcing/runs`);
    if (!res.ok) {
      if (res.status === 401) throw new AuthenticationError();
      if (res.status === 403) throw new AuthorizationError();
      const errData = await res.json().catch(() => ({}));
      throw new RecruiterAiApiError(errData.detail || "Failed to load sourcing runs", res.status);
    }
    return res.json();
  }

  async createSourcingRun(
    goalId: string,
    sources: string[] = ["custom"],
    targetCount: number = 20
  ): Promise<SourcingRunSummary> {
    const base = await this.getBaseUrl();
    const res = await this.fetchWithAuth(`${base}/v1/hiring-goals/${goalId}/sourcing/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sources, target_count: targetCount }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (res.status === 401) throw new AuthenticationError();
      if (res.status === 403) throw new AuthorizationError();
      throw new RecruiterAiApiError(err.detail || "Failed to create sourcing run", res.status);
    }
    return res.json();
  }

  async importCandidate(
    goalId: string,
    runId: string,
    payload: CandidateImportPayload
  ): Promise<CandidateImportResult> {
    // 1. Client-side resume validation before network transmission
    if (payload.resume_file) {
      const file = payload.resume_file;
      const MAX_SIZE = 10 * 1024 * 1024; // 10MB
      if (file.size > MAX_SIZE) {
        const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
        throw new PayloadTooLargeError(
          `Resume file exceeds 10MB size limit (selected file is ${sizeMb} MB).`
        );
      }

      const nameLower = file.name.toLowerCase();
      if (!nameLower.endsWith(".pdf") && !nameLower.endsWith(".docx")) {
        throw new UnsupportedFileError(
          "Unsupported file format. Please upload a PDF (.pdf) or Word document (.docx)."
        );
      }
    }

    const base = await this.getBaseUrl();
    const formData = new FormData();

    formData.append("source_platform", payload.source_platform);
    if (payload.candidate_name) formData.append("candidate_name", payload.candidate_name);
    if (payload.candidate_email) formData.append("candidate_email", payload.candidate_email);
    if (payload.candidate_phone) formData.append("candidate_phone", payload.candidate_phone);
    if (payload.profile_url) formData.append("profile_url", payload.profile_url);
    if (payload.current_title) formData.append("current_title", payload.current_title);
    if (payload.current_company) formData.append("current_company", payload.current_company);
    if (payload.location) formData.append("location", payload.location);
    if (payload.skills) formData.append("skills", payload.skills);
    if (payload.summary) formData.append("summary", payload.summary);

    // Generate idempotency key if not provided to guarantee replay safety
    const idemKey =
      payload.idempotency_key ||
      (typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `ext-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`);
    formData.append("idempotency_key", idemKey);

    if (payload.resume_file) {
      formData.append("resume_file", payload.resume_file);
    }

    const res = await this.fetchWithAuth(
      `${base}/v1/hiring-goals/${goalId}/sourcing/runs/${runId}/import`,
      {
        method: "POST",
        body: formData,
      }
    );

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const rawDetail = typeof err.detail === "string" ? err.detail : "";

      if (res.status === 409) {
        throw new InactiveRunError(
          rawDetail || "This sourcing run is no longer active and cannot accept new candidates."
        );
      }
      if (res.status === 413) {
        throw new PayloadTooLargeError(rawDetail || "Resume file exceeds 10MB size limit.");
      }
      if (res.status === 415) {
        throw new UnsupportedFileError(
          rawDetail || "Unsupported or corrupted resume file. Must be valid PDF or DOCX."
        );
      }
      if (res.status === 422) {
        throw new ValidationError(rawDetail || "Candidate data failed validation.");
      }
      if (res.status === 401) throw new AuthenticationError();
      if (res.status === 403) throw new AuthorizationError();

      throw new RecruiterAiApiError(rawDetail || "Failed to import candidate", res.status);
    }

    return res.json();
  }
}
