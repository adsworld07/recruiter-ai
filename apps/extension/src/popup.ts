/**
 * Main script for Recruiter AI Chrome Extension popup.
 *
 * Implements environment awareness, robust session management,
 * proactive file and run validation, single-flight imports,
 * and comprehensive recruiter feedback.
 */

import { candidatePayload } from "./candidate-form";
import {
  AuthenticationError,
  InactiveRunError,
  NetworkError,
  PayloadTooLargeError,
  RecruiterAiApiClient,
  UnsupportedFileError,
  ValidationError,
} from "./api";
import {
  deriveWebUrl,
  getEnvironmentConfig,
  sanitizeErrorMessage,
  validateApiUrl,
} from "./config";
import {
  getStoredActiveGoalId,
  getStoredActiveRunId,
  getStoredBaseUrl,
  getStoredTokens,
  setStoredActiveGoalId,
  setStoredActiveRunId,
  setStoredBaseUrl,
} from "./storage";
import type { HiringGoalSummary, SourcingRunSummary } from "./types";

const api = new RecruiterAiApiClient();
const config = getEnvironmentConfig();

// DOM elements
const envBadge = document.getElementById("env-badge")!;
const headerActions = document.getElementById("header-actions")!;
const connectionStatus = document.getElementById("connection-status")!;
const btnLogout = document.getElementById("btn-logout")!;
const globalAlert = document.getElementById("global-alert")!;
const alertMessage = document.getElementById("alert-message")!;
const btnDismissAlert = document.getElementById("btn-dismiss-alert")!;

const authScreen = document.getElementById("auth-screen")!;
const formLogin = document.getElementById("form-login") as HTMLFormElement;
const inputApiUrl = document.getElementById("input-api-url") as HTMLInputElement;
const apiUrlHelp = document.getElementById("api-url-help")!;
const inputEmail = document.getElementById("input-email") as HTMLInputElement;
const inputPassword = document.getElementById("input-password") as HTMLInputElement;
const btnLogin = document.getElementById("btn-login") as HTMLButtonElement;

const mainScreen = document.getElementById("main-screen")!;
const selectGoal = document.getElementById("select-goal") as HTMLSelectElement;
const btnRefreshGoals = document.getElementById("btn-refresh-goals")!;
const selectRun = document.getElementById("select-run") as HTMLSelectElement;
const btnNewRun = document.getElementById("btn-new-run")!;
const runWarning = document.getElementById("run-warning")!;
const runWarningText = document.getElementById("run-warning-text")!;

const formImport = document.getElementById("form-import") as HTMLFormElement;
const selectPlatform = document.getElementById("select-platform") as HTMLSelectElement;
const inputCandName = document.getElementById("input-cand-name") as HTMLInputElement;
const inputCandEmail = document.getElementById("input-cand-email") as HTMLInputElement;
const inputCandPhone = document.getElementById("input-cand-phone") as HTMLInputElement;
const inputCandTitle = document.getElementById("input-cand-title") as HTMLInputElement;
const inputCandCompany = document.getElementById("input-cand-company") as HTMLInputElement;
const inputProfileUrl = document.getElementById("input-profile-url") as HTMLInputElement;
const inputSkills = document.getElementById("input-skills") as HTMLInputElement;
const inputCandAbout = document.getElementById("input-cand-about") as HTMLTextAreaElement;
const inputRecruiterNotes = document.getElementById("input-recruiter-notes") as HTMLTextAreaElement;
const dropzone = document.getElementById("dropzone")!;
const inputResume = document.getElementById("input-resume") as HTMLInputElement;
const fileLabel = document.getElementById("file-label")!;
const btnImport = document.getElementById("btn-import") as HTMLButtonElement;

const importResultCard = document.getElementById("import-result-card")!;
const resultStatusTitle = document.getElementById("result-status-title")!;
const resultMessage = document.getElementById("result-message")!;
const resultLine = document.getElementById("result-line")!;
const linkSearchRoom = document.getElementById("link-search-room") as HTMLAnchorElement;
const btnResetImport = document.getElementById("btn-reset-import")!;

// Cached sourcing runs for active/inactive validation
let currentRuns: SourcingRunSummary[] = [];

// ── Alert Helpers ─────────────────────────────────────────────────────────

function showAlert(message: string, isWarning = false): void {
  alertMessage.textContent = sanitizeErrorMessage(message);
  globalAlert.className = isWarning ? "alert alert-warning" : "alert";
  globalAlert.classList.remove("hidden");
}

function hideAlert(): void {
  globalAlert.classList.add("hidden");
}

btnDismissAlert.addEventListener("click", hideAlert);

// ── Screen Transitions ────────────────────────────────────────────────────

function showAuthScreen(): void {
  authScreen.classList.remove("hidden");
  mainScreen.classList.add("hidden");
  headerActions.classList.add("hidden");
  connectionStatus.textContent = "Disconnected";
  connectionStatus.className = "status-pill disconnected";
}

function showMainScreen(): void {
  authScreen.classList.add("hidden");
  mainScreen.classList.remove("hidden");
  headerActions.classList.remove("hidden");
  connectionStatus.textContent = "Connected";
  connectionStatus.className = "status-pill connected";
}

// ── Initialization & Configuration ───────────────────────────────────────

async function init(): Promise<void> {
  // 1. Configure environment badge
  // A recruiter on the real product needs no build label; local and staging builds say what they are.
  const isProduction = config.mode === "production";
  envBadge.textContent = config.mode.charAt(0).toUpperCase() + config.mode.slice(1);
  envBadge.className = `env-badge ${config.mode}`;
  envBadge.classList.toggle("hidden", isProduction);

  // 2. Resolve & validate API URL
  const base = await getStoredBaseUrl();
  const validation = validateApiUrl(base, config.mode);

  if (!validation.valid || !validation.normalizedUrl) {
    showAuthScreen();
    showAlert(validation.error || "Recruiter AI isn't set up correctly in this build.", false);
    return;
  }

  api.setBaseUrl(validation.normalizedUrl);
  inputApiUrl.value = validation.normalizedUrl;

  // Staging and Production origins cannot be overridden in the UI
  if (config.isApiUrlLocked) {
    inputApiUrl.readOnly = true;
    apiUrlHelp.textContent = `Fixed for the ${config.mode} build.`;
    // The production address is fixed: showing a field nobody can change is only noise.
    document.getElementById("api-url-group")?.classList.toggle("hidden", isProduction);
  } else {
    inputApiUrl.readOnly = false;
    apiUrlHelp.textContent = "For local development.";
  }

  // 3. Inspect stored session
  const tokens = await getStoredTokens();
  if (tokens?.access_token) {
    try {
      showMainScreen();
      await loadHiringGoals();
    } catch (err: any) {
      showAuthScreen();
      if (err instanceof AuthenticationError) {
        showAlert("Your session ended. Sign in again.");
      } else if (err instanceof NetworkError) {
        showAlert("Couldn't reach Recruiter AI. Check your connection and try again.");
      } else {
        showAlert(err.message || "Couldn't sign you in. Try again.");
      }
    }
  } else {
    showAuthScreen();
  }
}

// ── Authentication ───────────────────────────────────────────────────────

formLogin.addEventListener("submit", async (e) => {
  e.preventDefault();
  hideAlert();
  btnLogin.disabled = true;
  btnLogin.textContent = "Signing in…";

  try {
    const rawUrl = inputApiUrl.value.trim();
    const validation = validateApiUrl(rawUrl, config.mode);
    if (!validation.valid || !validation.normalizedUrl) {
      showAlert(validation.error || "That server address isn't valid.");
      btnLogin.disabled = false;
      btnLogin.textContent = "Sign in";
      return;
    }

    const effectiveUrl = await setStoredBaseUrl(validation.normalizedUrl);
    api.setBaseUrl(effectiveUrl);

    await api.login(inputEmail.value.trim(), inputPassword.value);
    showMainScreen();
    await loadHiringGoals();
  } catch (err: any) {
    if (err instanceof AuthenticationError) {
      showAlert(err.message || "Invalid email or password.");
    } else if (err instanceof NetworkError) {
      showAlert("Couldn't reach Recruiter AI. Check your connection and try again.");
    } else {
      showAlert(err.message || "Couldn't sign you in. Try again.");
    }
  } finally {
    btnLogin.disabled = false;
    btnLogin.textContent = "Sign in";
  }
});

btnLogout.addEventListener("click", async () => {
  try {
    await api.logout();
  } finally {
    showAuthScreen();
  }
});

// ── Hiring Goals & Sourcing Runs ─────────────────────────────────────────

async function loadHiringGoals(): Promise<void> {
  selectGoal.innerHTML = '<option value="">Loading roles…</option>';
  try {
    const goals: HiringGoalSummary[] = await api.listHiringGoals();
    selectGoal.innerHTML = '<option value="">Choose a role…</option>';

    if (goals.length === 0) {
      selectGoal.innerHTML = '<option value="">No open roles yet</option>';
      return;
    }

    goals.forEach((g) => {
      const opt = document.createElement("option");
      opt.value = g.id;
      opt.textContent = g.title;
      selectGoal.appendChild(opt);
    });

    const storedGoalId = await getStoredActiveGoalId();
    if (storedGoalId && goals.some((g) => g.id === storedGoalId)) {
      selectGoal.value = storedGoalId;
      await loadSourcingRuns(storedGoalId);
    } else if (goals.length > 0) {
      selectGoal.value = goals[0].id;
      await setStoredActiveGoalId(goals[0].id);
      await loadSourcingRuns(goals[0].id);
    }
  } catch (err: any) {
    if (err instanceof AuthenticationError) {
      showAuthScreen();
      showAlert("Your session ended. Sign in again.");
    } else {
      showAlert(err.message || "Couldn't load your roles. Try Refresh.");
    }
  }
}

btnRefreshGoals.addEventListener("click", loadHiringGoals);

selectGoal.addEventListener("change", async () => {
  const goalId = selectGoal.value;
  await setStoredActiveGoalId(goalId || null);
  if (goalId) {
    await loadSourcingRuns(goalId);
  } else {
    selectRun.innerHTML = '<option value="">Choose a run…</option>';
    updateRunStatusState(null);
  }
});

function updateRunStatusState(run: SourcingRunSummary | null): void {
  if (!run) {
    runWarning.classList.add("hidden");
    btnImport.disabled = false;
    btnImport.textContent = "Add to Recruiter AI";
    return;
  }

  const isInactive = run.status === "completed" || run.status === "cancelled";
  if (isInactive) {
    runWarningText.textContent = "This sourcing run is closed. Choose an open run or start a new one.";
    runWarning.classList.remove("hidden");
    btnImport.disabled = true;
    btnImport.textContent = "Run closed";
  } else {
    runWarning.classList.add("hidden");
    btnImport.disabled = false;
    btnImport.textContent = "Add to Recruiter AI";
  }
}

async function loadSourcingRuns(goalId: string): Promise<void> {
  selectRun.innerHTML = '<option value="">Loading runs…</option>';
  try {
    currentRuns = await api.listSourcingRuns(goalId);
    selectRun.innerHTML = '<option value="">Choose a run…</option>';

    if (currentRuns.length === 0) {
      const opt = document.createElement("option");
      opt.value = "create_new";
      opt.textContent = "No runs yet. Start one";
      selectRun.appendChild(opt);
      updateRunStatusState(null);
      return;
    }

    currentRuns.forEach((r, idx) => {
      const opt = document.createElement("option");
      opt.value = r.id;
      const srcText = r.sources.map(siteName).join(", ");
      const closed = r.status === "completed" || r.status === "cancelled";
      opt.textContent = `Run ${currentRuns.length - idx}${srcText ? ` · ${srcText}` : ""} · ${r.imported_count} added${closed ? " · closed" : ""}`;
      selectRun.appendChild(opt);
    });

    const storedRunId = await getStoredActiveRunId();
    let selectedRun: SourcingRunSummary | null = null;
    if (storedRunId && currentRuns.some((r) => r.id === storedRunId)) {
      selectRun.value = storedRunId;
      selectedRun = currentRuns.find((r) => r.id === storedRunId) || null;
    } else {
      // Prefer an active run if available
      const activeRun = currentRuns.find((r) => r.status === "active") || currentRuns[0];
      selectRun.value = activeRun.id;
      await setStoredActiveRunId(activeRun.id);
      selectedRun = activeRun;
    }

    updateRunStatusState(selectedRun);
  } catch (err: any) {
    if (err instanceof AuthenticationError) {
      showAuthScreen();
      showAlert("Your session ended. Sign in again.");
    } else {
      showAlert(err.message || "Couldn't load sourcing runs. Try Refresh.");
    }
  }
}

btnNewRun.addEventListener("click", async () => {
  const goalId = selectGoal.value;
  if (!goalId) {
    showAlert("Choose a role first.");
    return;
  }
  try {
    const newRun = await api.createSourcingRun(goalId);
    await loadSourcingRuns(goalId);
    selectRun.value = newRun.id;
    await setStoredActiveRunId(newRun.id);
    const selected = currentRuns.find((r) => r.id === newRun.id) || null;
    updateRunStatusState(selected);
  } catch (err: any) {
    showAlert(err.message || "Couldn't start a new run. Try again.");
  }
});

selectRun.addEventListener("change", async () => {
  if (selectRun.value === "create_new") {
    btnNewRun.dispatchEvent(new Event("click"));
  } else {
    const runId = selectRun.value || null;
    await setStoredActiveRunId(runId);
    const selected = currentRuns.find((r) => r.id === runId) || null;
    updateRunStatusState(selected);
  }
});

function resetCandidateForm(): void {
  formImport.reset();
  dropzone.classList.remove("has-file");
  fileLabel.textContent = "Choose a PDF or Word file, up to 10 MB";
}

// ── Resume File Dropzone & Validation ──────────────────────────────────────

const MAX_RESUME_SIZE = 10 * 1024 * 1024; // 10MB

inputResume.addEventListener("change", () => {
  hideAlert();
  const file = inputResume.files?.[0];

  if (!file) {
    fileLabel.textContent = "Choose a PDF or Word file, up to 10 MB";
    dropzone.classList.remove("has-file");
    return;
  }

  // File format validation
  const nameLower = file.name.toLowerCase();
  if (!nameLower.endsWith(".pdf") && !nameLower.endsWith(".docx")) {
    showAlert("Only PDF and Word (.docx) resumes can be added.");
    inputResume.value = "";
    fileLabel.textContent = "Choose a PDF or Word file, up to 10 MB";
    dropzone.classList.remove("has-file");
    return;
  }

  // File size validation
  if (file.size > MAX_RESUME_SIZE) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    showAlert(`Resume must be 10 MB or smaller. This one is ${sizeMb} MB.`);
    inputResume.value = "";
    fileLabel.textContent = "Choose a PDF or Word file, up to 10 MB";
    dropzone.classList.remove("has-file");
    return;
  }

  // Valid file selected
  dropzone.classList.add("has-file");
  fileLabel.textContent = `${file.name} · ${(file.size / 1024).toFixed(0)} KB`;
});

// ── Candidate Import Form Submission ─────────────────────────────────────

let isImportInProgress = false;

formImport.addEventListener("submit", async (e) => {
  e.preventDefault();
  hideAlert();

  if (isImportInProgress) return;

  const goalId = selectGoal.value;
  if (!goalId) {
    showAlert("Choose a role first.");
    return;
  }

  let runId = selectRun.value;
  if (!runId || runId === "create_new") {
    try {
      const newRun = await api.createSourcingRun(goalId);
      runId = newRun.id;
      await loadSourcingRuns(goalId);
      selectRun.value = runId;
      await setStoredActiveRunId(runId);
    } catch (err: any) {
      showAlert(err.message || "Couldn't start a sourcing run. Try again.");
      return;
    }
  }

  // Check run status
  const targetRun = currentRuns.find((r) => r.id === runId);
  if (targetRun && (targetRun.status === "completed" || targetRun.status === "cancelled")) {
    showAlert("This sourcing run is closed. Choose an open run or start a new one.");
    return;
  }

  // Validate candidate input: require candidate name, profile URL, or resume
  const candidateName = inputCandName.value.trim();
  const profileUrl = inputProfileUrl.value.trim();
  const resumeFile = inputResume.files?.[0];

  if (!candidateName && !profileUrl && !resumeFile) {
    showAlert("Add a name, a profile link or a resume first.");
    return;
  }

  isImportInProgress = true;
  btnImport.disabled = true;
  btnImport.textContent = "Adding…";

  try {
    const result = await api.importCandidate(goalId, runId, candidatePayload({
      source: selectPlatform.value,
      name: candidateName,
      email: inputCandEmail.value,
      phone: inputCandPhone.value,
      title: inputCandTitle.value,
      company: inputCandCompany.value,
      profileUrl,
      skills: inputSkills.value,
      about: inputCandAbout.value,
      notes: inputRecruiterNotes.value,
      resume: resumeFile,
    }));

    // Render outcome card
    formImport.classList.add("hidden");
    importResultCard.classList.remove("hidden");

    if (result.status === "processing") {
      importResultCard.className = "result-card";
      resultStatusTitle.textContent = "Added";
      resultMessage.textContent =
        result.message ||
        "I'm reading their resume against the role now.";
    } else if (result.status === "already_exists") {
      importResultCard.className = "result-card status-duplicate";
      resultStatusTitle.textContent = "Already on this role";
      resultMessage.textContent =
        result.message ||
        "They were already on this role, so nothing was duplicated. This run now counts them too.";
    } else {
      importResultCard.className = "result-card";
      resultStatusTitle.textContent = "Added";
      resultMessage.textContent =
        result.message || "I'm reading their profile now.";
    }

    // Only the assistant's own work is led by the assistant glyph.
    resultLine.classList.toggle("assistant-line", result.status !== "already_exists");

    // Derive Search Room web URL safely without hardcoded replacements
    const baseUrl = await getStoredBaseUrl();
    const webUrl = deriveWebUrl(baseUrl, config.webUrl);
    linkSearchRoom.href = `${webUrl}/goals/${goalId}`;
  } catch (err: any) {
    if (err instanceof InactiveRunError) {
      showAlert("That sourcing run just closed. Choose an open run or start a new one.", true);
      await loadSourcingRuns(goalId);
    } else if (err instanceof AuthenticationError) {
      showAuthScreen();
      showAlert("Your session ended. Sign in again.");
    } else if (err instanceof ValidationError) {
      showAlert(err.message || "Some details aren't valid. Check the form.");
    } else if (err instanceof PayloadTooLargeError) {
      showAlert(err.message || "Resume must be 10 MB or smaller.");
    } else if (err instanceof UnsupportedFileError) {
      showAlert(err.message || "That resume file couldn't be opened. Try a PDF.");
    } else if (err instanceof NetworkError) {
      showAlert("Couldn't reach Recruiter AI. Check your connection and try again.");
    } else {
      showAlert(err.message || "Couldn't add them. Try again.");
    }
  } finally {
    isImportInProgress = false;
    // Restore button if form is still visible
    if (!formImport.classList.contains("hidden")) {
      btnImport.disabled = false;
      btnImport.textContent = "Add to Recruiter AI";
    }
  }
});

btnResetImport.addEventListener("click", () => {
  resetCandidateForm();
  importResultCard.classList.add("hidden");
  formImport.classList.remove("hidden");
  btnImport.disabled = false;
  btnImport.textContent = "Add to Recruiter AI";
});

document.addEventListener("DOMContentLoaded", init);

function siteName(source: string): string {
  const names: Record<string, string> = { linkedin: "LinkedIn", naukri: "Naukri", github: "GitHub", custom: "Other" };
  return names[source.toLowerCase()] ?? source;
}
