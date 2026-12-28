/** The popup as a recruiter uses it: sign in, choose a role, add a person with their resume. */
import { readFileSync } from "fs";
import path from "path";
import { JSDOM } from "jsdom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NOTES_MARKER, candidatePayload } from "./candidate-form";

const HTML = readFileSync(path.join(__dirname, "popup.html"), "utf8").replace(/<script[^>]*><\/script>/, "");
const USER = { id: "u1", organization_id: "o1", organization_name: "Example Studio", email: "recruiter@demo.example", name: "Sam", role: "recruiter" };
const RUN = { id: "run-1", organization_id: "o1", hiring_goal_id: "goal-1", status: "active", sources: ["custom"], target_count: 20, imported_count: 0, evaluated_count: 0, created_at: "2026-01-01T00:00:00Z" };
const ADDED = { import_id: "i1", candidate_id: "c1", application_id: "a1", sourcing_run_id: "run-1", source_platform: "custom", status: "processing", is_existing_candidate: false, is_duplicate_resume: false, message: "Candidate imported and processing enqueued." };

let dom: JSDOM;
let imports: { url: string; body: FormData }[];
const el = <T extends HTMLElement>(id: string) => dom.window.document.getElementById(id) as unknown as T;
const submit = (id: string) => el(id).dispatchEvent(new dom.window.Event("submit", { cancelable: true, bubbles: true }));
const reply = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body });

async function openPopupSignedIn(): Promise<void> {
  await import("./popup");
  dom.window.document.dispatchEvent(new dom.window.Event("DOMContentLoaded"));
  await vi.waitFor(() => expect(el("auth-screen").classList.contains("hidden")).toBe(false));
  el<HTMLInputElement>("input-email").value = USER.email;
  el<HTMLInputElement>("input-password").value = "demo-password-1";
  submit("form-login");
  await vi.waitFor(() => expect(el<HTMLSelectElement>("select-run").value).toBe("run-1"));
}

beforeEach(() => {
  vi.resetModules();
  dom = new JSDOM(HTML, { url: "http://localhost/" });
  imports = [];
  const store: Record<string, unknown> = {};
  vi.stubGlobal("document", dom.window.document);
  vi.stubGlobal("Event", dom.window.Event);
  // Only storage: anything else the popup reached for would throw here.
  vi.stubGlobal("chrome", {
    storage: { local: {
      get: async (k: string) => ({ [k]: store[k] }),
      set: async (v: object) => void Object.assign(store, v),
      remove: async (k: string) => void delete store[k],
    } },
  });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/login")) return reply({ access_token: "t", refresh_token: "r", token_type: "Bearer", expires_in: 3600, user: USER });
    if (url.endsWith("/v1/hiring-goals")) return reply([{ id: "goal-1", title: "Backend Engineer", status: "published" }]);
    if (url.endsWith("/sourcing/runs")) return reply([RUN]);
    if (url.endsWith("/import")) {
      imports.push({ url, body: init!.body as FormData });
      return reply(ADDED, 201);
    }
    throw new Error(`unexpected call: ${url}`);
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("the popup", () => {
  it("signs in, sends exactly what was typed and the resume, and links to the role", async () => {
    await openPopupSignedIn();
    el<HTMLInputElement>("input-cand-name").value = "  Mira Example ";
    el<HTMLInputElement>("input-cand-email").value = "mira@example.com";
    el<HTMLTextAreaElement>("input-recruiter-notes").value = "Call on Friday";
    const resume = new File(["%PDF-1.4"], "mira.pdf", { type: "application/pdf" });
    Object.defineProperty(el("input-resume"), "files", { value: [resume], configurable: true });
    submit("form-import");
    await vi.waitFor(() => expect(el("import-result-card").classList.contains("hidden")).toBe(false));

    expect(imports).toHaveLength(1);
    expect(imports[0].url).toBe("http://localhost:8000/v1/hiring-goals/goal-1/sourcing/runs/run-1/import");
    const sent = Object.fromEntries(imports[0].body.entries());
    expect(sent).toMatchObject({ source_platform: "custom", candidate_name: "Mira Example", candidate_email: "mira@example.com" });
    expect((sent.resume_file as File).name).toBe("mira.pdf");
    expect(sent).not.toHaveProperty("raw_profile_data");
    expect(el("result-status-title").textContent).toBe("Added");
    expect(el<HTMLAnchorElement>("link-search-room").href).toBe("http://localhost:3000/goals/goal-1");

    el("btn-reset-import").click();
    expect(el<HTMLInputElement>("input-cand-name").value).toBe("");
    expect(el("form-import").classList.contains("hidden")).toBe(false);
  });

  it("asks for a name, a link or a resume before sending anything", async () => {
    await openPopupSignedIn();
    submit("form-import");
    await vi.waitFor(() => expect(el("alert-message").textContent).toContain("Add a name"));
    expect(imports).toEqual([]);
  });
});

describe("the import payload", () => {
  const form = { source: "custom", name: "", email: "", phone: "", title: "", company: "", profileUrl: "", skills: "", about: "", notes: "" };

  it("keeps the recruiter's notes behind the marker the API cuts at", () => {
    expect(candidatePayload({ ...form, about: "Builds APIs", notes: "Seems keen" }).summary).toBe(`Builds APIs\n\n${NOTES_MARKER}\nSeems keen`);
    const api = readFileSync(path.join(__dirname, "../../api/src/recruiter_ai/sourcing/profile_document.py"), "utf8");
    expect(api).toContain(`NOTES_MARKER = "${NOTES_MARKER}"`);
  });

  it("leaves out what was not typed, and calls an unknown source Other", () => {
    const sent = candidatePayload({ ...form, source: "somewhere", name: "Mira" });
    expect(Object.entries(sent).filter(([, v]) => v !== undefined)).toEqual([["source_platform", "custom"], ["candidate_name", "Mira"]]);
  });
});
