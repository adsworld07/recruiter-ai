import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  AuthenticationError,
  AuthorizationError,
  InactiveRunError,
  NetworkError,
  PayloadTooLargeError,
  RecruiterAiApiClient,
  UnsupportedFileError,
} from "./api";
import {
  getStoredTokens,
  setStoredTokens,
  getStoredBaseUrl,
  setStoredBaseUrl,
} from "./storage";

describe("Recruiter AI Chrome Extension API Client & Authentication Lifecycle", () => {
  beforeEach(async () => {
    vi.restoreAllMocks();
    await setStoredTokens(null);
    await setStoredBaseUrl("http://localhost:8000");
  });

  // 1. Storage & Base URL Configuration
  it("stores and retrieves auth tokens and baseUrl correctly", async () => {
    expect(await getStoredTokens()).toBeNull();
    expect(await getStoredBaseUrl()).toBe("http://localhost:8000");

    await setStoredTokens({
      access_token: "test_acc_123",
      refresh_token: "test_ref_456",
      token_type: "Bearer",
      expires_in: 3600,
      user: {
        id: "user-1",
        organization_id: "org-1",
        organization_name: "Test Org",
        email: "test@example.com",
        name: "Test Recruiter",
        role: "recruiter",
      },
    });

    const tokens = await getStoredTokens();
    expect(tokens?.access_token).toBe("test_acc_123");
    expect(tokens?.user.email).toBe("test@example.com");

    await setStoredTokens(null);
    expect(await getStoredTokens()).toBeNull();
  });

  // 2. Login Success and Failure
  it("performs login successfully and updates storage", async () => {
    const mockResponse = {
      access_token: "twy_ext_acc_mock123",
      refresh_token: "twy_ext_ref_mock456",
      token_type: "Bearer",
      expires_in: 3600,
      user: {
        id: "uid-1",
        organization_id: "oid-1",
        organization_name: "Acme",
        email: "recruiter@acme.example",
        name: "Recruiter One",
        role: "recruiter",
      },
    };

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => mockResponse,
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const result = await client.login("recruiter@acme.example", "secret123");

    expect(result.access_token).toBe("twy_ext_acc_mock123");
    expect(fetch).toHaveBeenCalledWith(
      "http://localhost:8000/v1/auth/extension/login",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ email: "recruiter@acme.example", password: "secret123" }),
      })
    );

    const stored = await getStoredTokens();
    expect(stored?.access_token).toBe("twy_ext_acc_mock123");
  });

  it("handles login failure with 401 invalid credentials", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: "Invalid email or password" }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(client.login("bad@example.com", "wrongpass")).rejects.toThrow(
      AuthenticationError
    );
  });

  it("handles login failure with 403 unauthorized account", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        json: async () => ({ detail: "Account not authorized for extension access" }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(client.login("forbidden@example.com", "pass")).rejects.toThrow(
      AuthorizationError
    );
  });

  it("handles network unreachable during login", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("Failed to fetch"))
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(client.login("user@example.com", "pass")).rejects.toThrow(
      NetworkError
    );
  });

  // 3. Token Refresh and Rotation
  it("handles token refresh correctly with rotated refresh token", async () => {
    await setStoredTokens({
      access_token: "old_acc",
      refresh_token: "valid_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: {
        id: "uid",
        organization_id: "oid",
        organization_name: "Acme",
        email: "u@acme.example",
        name: "U",
        role: "recruiter",
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          access_token: "new_acc_789",
          refresh_token: "rotated_ref_999",
          token_type: "Bearer",
          expires_in: 3600,
        }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const newAcc = await client.refreshTokens();

    expect(newAcc).toBe("new_acc_789");
    const stored = await getStoredTokens();
    expect(stored?.access_token).toBe("new_acc_789");
    expect(stored?.refresh_token).toBe("rotated_ref_999");
  });

  // 4. Token Refresh Failure & Revocation
  it("clears stored tokens when refresh fails or is revoked", async () => {
    await setStoredTokens({
      access_token: "old_acc",
      refresh_token: "revoked_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: "Refresh token revoked or expired" }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(client.refreshTokens()).rejects.toThrow(AuthenticationError);

    // Stored tokens must be completely wiped
    expect(await getStoredTokens()).toBeNull();
  });

  // 5. Concurrent Requests During Refresh (Single-Flight)
  it("deduplicates concurrent refreshTokens calls via single-flight promise", async () => {
    await setStoredTokens({
      access_token: "old_acc",
      refresh_token: "valid_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "uid", organization_id: "oid", organization_name: "Acme", email: "u@acme.example", name: "U", role: "recruiter" },
    });

    const mockFetch = vi.fn().mockImplementation(async () => {
      await new Promise((r) => setTimeout(r, 10));
      return {
        ok: true,
        json: async () => ({
          access_token: "single_flight_acc",
          refresh_token: "single_flight_ref",
          token_type: "Bearer",
          expires_in: 3600,
        }),
      };
    });
    vi.stubGlobal("fetch", mockFetch);

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const [token1, token2] = await Promise.all([
      client.refreshTokens(),
      client.refreshTokens(),
    ]);

    expect(token1).toBe("single_flight_acc");
    expect(token2).toBe("single_flight_acc");
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  // 6. Automatic 401 Recovery in API Requests
  it("automatically retries request after refreshing token on 401 response", async () => {
    await setStoredTokens({
      access_token: "expired_token",
      refresh_token: "valid_refresh",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    let callCount = 0;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => {
      callCount++;
      if (url.includes("/v1/hiring-goals") && callCount === 1) {
        // First attempt fails with 401
        return { ok: false, status: 401 };
      }
      if (url.includes("/v1/auth/extension/refresh")) {
        // Token refresh succeeds
        return {
          ok: true,
          status: 200,
          json: async () => ({
            access_token: "brand_new_token",
            refresh_token: "rotated_refresh",
            token_type: "Bearer",
            expires_in: 3600,
          }),
        };
      }
      if (url.includes("/v1/hiring-goals") && callCount === 3) {
        // Retried attempt succeeds with brand_new_token
        return {
          ok: true,
          status: 200,
          json: async () => [{ id: "goal-1", title: "Backend Lead", status: "active" }],
        };
      }
      return { ok: false, status: 500 };
    }));

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const goals = await client.listHiringGoals();

    expect(goals).toHaveLength(1);
    expect(goals[0].title).toBe("Backend Lead");
    const stored = await getStoredTokens();
    expect(stored?.access_token).toBe("brand_new_token");
  });

  // 7. Successful Candidate Import Feedback (Without Resume)
  it("imports candidate profile without resume and returns imported status", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    const mockImportResult = {
      import_id: "imp-1",
      candidate_id: "cand-1",
      application_id: "app-1",
      sourcing_run_id: "run-1",
      source_platform: "linkedin",
      status: "imported",
      is_existing_candidate: false,
      is_duplicate_resume: false,
      job_id: null,
      message: "Candidate imported successfully.",
    };

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => mockImportResult,
    }));

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const res = await client.importCandidate("goal-123", "run-456", {
      source_platform: "linkedin",
      candidate_name: "Dev Patel",
      candidate_email: "dev@example.com",
      current_title: "Senior SRE",
      current_company: "DevOps Co",
      skills: "Kubernetes, Go, Prometheus",
    });

    expect(res.status).toBe("imported");
    expect(res.job_id).toBeNull();
    expect(res.is_existing_candidate).toBe(false);
  });

  // 8. Successful Candidate Import Feedback (With Resume Enqueued)
  it("imports candidate with resume and returns processing status with job_id", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    const mockResult = {
      import_id: "imp-2",
      candidate_id: "cand-2",
      application_id: "app-2",
      sourcing_run_id: "run-1",
      source_platform: "github",
      status: "processing",
      is_existing_candidate: false,
      is_duplicate_resume: false,
      job_id: "job-uuid-1234",
      message: "Candidate imported and processing enqueued.",
    };

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => mockResult,
    }));

    const dummyFile = new File(["%PDF-1.4 sample content"], "resume.pdf", {
      type: "application/pdf",
    });

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const res = await client.importCandidate("goal-123", "run-456", {
      source_platform: "github",
      candidate_name: "Priya Sharma",
      resume_file: dummyFile,
    });

    expect(res.status).toBe("processing");
    expect(res.job_id).toBe("job-uuid-1234");
    expect(res.is_duplicate_resume).toBe(false);
  });

  // 9. Duplicate Candidate Import Feedback
  it("handles duplicate candidate feedback correctly", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    const mockDuplicateResult = {
      import_id: "imp-dup",
      candidate_id: "cand-existing",
      application_id: "app-existing",
      sourcing_run_id: "run-1",
      source_platform: "naukri",
      status: "already_exists",
      is_existing_candidate: true,
      is_duplicate_resume: false,
      job_id: null,
      message: "Candidate already in pipeline. Linked to sourcing run.",
    };

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => mockDuplicateResult,
    }));

    const client = new RecruiterAiApiClient("http://localhost:8000");
    const res = await client.importCandidate("goal-123", "run-456", {
      source_platform: "naukri",
      candidate_name: "Amit Kumar",
      candidate_email: "amit@example.com",
    });

    expect(res.status).toBe("already_exists");
    expect(res.is_existing_candidate).toBe(true);
  });

  // 10. File Validation (Size and Extension)
  it("rejects resume files exceeding 10MB client-side before network request", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    // Create an oversized file (>10MB)
    const largeContent = new Uint8Array(11 * 1024 * 1024);
    const oversizedFile = new File([largeContent], "huge_resume.pdf", {
      type: "application/pdf",
    });

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(
      client.importCandidate("goal-1", "run-1", {
        source_platform: "linkedin",
        resume_file: oversizedFile,
      })
    ).rejects.toThrow(PayloadTooLargeError);
  });

  it("rejects unsupported file formats client-side before network request", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    const invalidFile = new File(["binary bytes"], "resume.png", {
      type: "image/png",
    });

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(
      client.importCandidate("goal-1", "run-1", {
        source_platform: "linkedin",
        resume_file: invalidFile,
      })
    ).rejects.toThrow(UnsupportedFileError);
  });

  // 11. Inactive Sourcing Run Handling (409 Conflict)
  it("maps 409 Conflict to InactiveRunError when importing into closed run", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({ detail: "Cannot import candidates into a completed sourcing run." }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await expect(
      client.importCandidate("goal-1", "run-1", {
        source_platform: "linkedin",
        candidate_name: "Late Candidate",
      })
    ).rejects.toThrow(InactiveRunError);
  });

  // 12. Idempotency Key Inclusion
  it("includes idempotency key in import request to prevent duplicate submissions", async () => {
    await setStoredTokens({
      access_token: "test_token",
      refresh_token: "test_ref",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    let sentFormData: FormData | null = null;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (_url, options) => {
      sentFormData = options.body;
      return {
        ok: true,
        status: 201,
        json: async () => ({
          import_id: "imp-1",
          candidate_id: "c-1",
          application_id: "a-1",
          sourcing_run_id: "r-1",
          source_platform: "linkedin",
          status: "imported",
          is_existing_candidate: false,
          is_duplicate_resume: false,
          message: "Imported",
        }),
      };
    }));

    const client = new RecruiterAiApiClient("http://localhost:8000");
    await client.importCandidate("goal-1", "run-1", {
      source_platform: "linkedin",
      candidate_name: "Safe Candidate",
      idempotency_key: "custom-idempotent-key-999",
    });

    expect(sentFormData).not.toBeNull();
    expect(sentFormData!.get("idempotency_key")).toBe("custom-idempotent-key-999");
  });

  // 13. Bearer Token Sanitization
  it("ensures error messages never expose bearer tokens or passwords", async () => {
    await setStoredTokens({
      access_token: "twy_ext_acc_sensitive_secret",
      refresh_token: "twy_ext_ref_sensitive_secret",
      token_type: "Bearer",
      expires_in: 3600,
      user: { id: "1", organization_id: "1", organization_name: "O", email: "e", name: "n", role: "r" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
        json: async () => ({
          detail: "Error verifying Authorization: Bearer twy_ext_acc_sensitive_secret",
        }),
      })
    );

    const client = new RecruiterAiApiClient("http://localhost:8000");
    try {
      await client.listHiringGoals();
      expect.fail("Should have thrown error");
    } catch (err: any) {
      expect(err.message).not.toContain("twy_ext_acc_sensitive_secret");
      expect(err.message).toContain("[REDACTED_TOKEN]");
    }
  });
});
