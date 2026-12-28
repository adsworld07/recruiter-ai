"use client";

import { CanonicalCandidate, displayLabel, displaySource, initialsOf, statusLabel } from "@/lib/canonical-state";
import { asView, countIn, inView, VIEW_LABELS, VIEWS, type ViewKey } from "@/lib/candidate-views";
import * as api from "@/lib/api";
import { inOrder, strongestFirst } from "@/lib/candidate-order";
import { NeedsYouFor, StepWords, candidateWords } from "@/components/step-words";
import { useUiPreferences } from "@/lib/ui-preferences";
import { BulkDecide } from "@/components/hiring-workspace/bulk-decide";
import { ComparePeople } from "@/components/journey/compare-people";
import { csvDate, toCsv } from "@/lib/csv";
import { PAY_FIELDS, PayCell } from "@/components/journey/pay-line";
import { Search, Plus, Download, AlertTriangle, X, FileText, UploadCloud, ChevronRight, ChevronLeft, SlidersHorizontal, ExternalLink, Clock, Users } from "lucide-react";
import { useState, useMemo, useEffect, useRef } from "react";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import CandidateWorkspace from "@/components/candidate-workspace";
import { NeedsYouPanel } from "@/components/hiring-workspace/needs-you-panel";
import { RejectionsPanel } from "@/components/hiring-workspace/rejections-panel";
import { RediscoveryPanel } from "@/components/hiring-workspace/rediscovery-panel";
import { CsvImportPanel } from "@/components/hiring-workspace/csv-import-panel";
import { GreenhouseImportPanel } from "@/components/hiring-workspace/greenhouse-import-panel";
import { PostingPanel } from "@/components/hiring-workspace/posting-panel";
import { HoverDetail } from "@/components/ui/hover-detail";
import { mustHaveWords, requirementWord } from "@/lib/must-haves";
import { PHONE_QUERY, useMediaQuery } from "@/hooks/use-media-query";
import { BrandLabel, BrandLogo } from "@/components/ui/brand-logo";
import { brandForSource, sourceDisplayName } from "@/lib/brands";

interface CandidatesTabProps {
  goal: api.HiringGoalOut;
  candidates: CanonicalCandidate[];
  selectedCandidateId?: string | null;
  onSelectCandidate: (candidateId: string | null) => void;
  onRefreshCandidates: () => Promise<void>;
  initialFilter?: string;
  /** The header's "Add candidates" was pressed: open the window once. */
  addRequested?: boolean;
  onAddHandled?: () => void;
}

type SortOption = "strongest" | "date_desc" | "date_asc" | "name_asc" | "name_desc";

function formatDate(dateStr: string): string {
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return "Recently";
    return d.toLocaleDateString(undefined, {
      day: "numeric",
      month: "short",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return "Recently";
  }
}

/** Past the Twin's read: shortlisted, interviewing, offer, or out. */
function inHiring(c: CanonicalCandidate): boolean {
  return !!c.nextStep && c.nextStep.phase !== "new" && c.nextStep.phase !== "not_applied";
}

/** The colour of the Twin's read: a kind of view, never a grade. */
function recClass(c: CanonicalCandidate): string {
  return c.judgment === "Strongly Recommended" ? "hw-rec-badge--promising"
    : c.judgment === "Not a match" ? "hw-rec-badge--notmatch"
    : c.judgment === "Hold / Stalled" ? "hw-rec-badge--hold"
    : c.judgment === "Recruiter Review" ? "hw-rec-badge--review"
    : c.judgment === "Needs Investigation" ? "hw-rec-badge--investigating"
    : "hw-rec-badge--processing";
}

/** What the must-haves cell says when there is nothing to count yet. */
function unreadWords(c: CanonicalCandidate): string | null {
  if (c.processingStatus === "failed") return "Couldn't read";
  if (c.processingStatus === "retry_wait" && c.processingError) return "Read after today's AI limit resets";
  if (!(c.criteria ?? []).length) return c.processingStatus === "queued" || c.processingStatus === "running" ? "Reading…" : "Not read yet";
  return null;
}

const isSpreadsheet = (f: File) => /\.(csv|xlsx|xls)$/i.test(f.name);

/** G-13: which files were not added and why, in a sentence, never "file(s)". */
export function notAddedLine(added: number, rejected: { filename: string; message: string }[]): string {
  const lead = added > 0 ? `${added} added; I'm reading ${added === 1 ? "it" : "them"} now. ` : "";
  const why = (m: string) => m.replace(/^\(|\)$/g, "").replace(/\.?$/, "");
  if (rejected.length === 1) return `${lead}${rejected[0].filename} wasn't added: ${why(rejected[0].message)}.`;
  return `${lead}${rejected.length} files weren't added: ` + rejected.map((r) => `${r.filename} (${why(r.message)})`).join("; ") + ".";
}

export function CandidatesTab({
  goal,
  candidates,
  selectedCandidateId,
  onSelectCandidate,
  onRefreshCandidates,
  initialFilter = "all",
  addRequested = false,
  onAddHandled,
}: CandidatesTabProps) {
  // Filters & Search
  const [activeView, setActiveView] = useState<ViewKey>(asView(initialFilter));
  const [searchQuery, setSearchQuery] = useState("");
  const [sortOption, setSortOption] = useState<SortOption>("strongest");
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [sourcingRunFilter, setSourcingRunFilter] = useState<string>("all");
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);

  const { candidate_display_mode: density } = useUiPreferences();
  const [comparing, setComparing] = useState<string[] | null>(null);

  // Selection for bulk actions
  // A phone gets cards; a wider screen gets the table. Only one is rendered.
  const phone = useMediaQuery(PHONE_QUERY);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  // S1 (D19): people the workspace already holds
  const [showRediscovery, setShowRediscovery] = useState(false);

  // Add candidate modal state
  const [showAddModal, setShowAddModal] = useState(false);
  const [addMode, setAddMode] = useState<"resumes" | "csv" | "greenhouse" | "extension">("resumes");
  const [uploadFiles, setUploadFiles] = useState<FileList | File[] | null>(null);
  // A spreadsheet chosen with the resumes: its columns are checked right after they upload.
  const [sheetFile, setSheetFile] = useState<File | null>(null);
  const pickFiles = (files: FileList | File[] | null) => {
    const all = Array.from(files ?? []);
    setUploadFiles(all.filter((f) => !isSpreadsheet(f)));
    setSheetFile(all.find(isSpreadsheet) ?? null);
    setUploadNote(null);
  };
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<{ sent: number; total: number } | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadNote, setUploadNote] = useState<string | null>(null);
  useEffect(() => {
    if (!addRequested) return;
    setUploadNote(null);
    setShowAddModal(true);
    onAddHandled?.();
  }, [addRequested, onAddHandled]);

  // Dynamically resolve custom application input questions from public_job application_form and candidates' custom answers
  const customFormColumns = useMemo(() => {
    const cols: { id: string; label: string }[] = [];
    const seenIds = new Set<string>();

    const form = goal.public_job?.application_form;
    if (Array.isArray(form)) {
      for (const field of form) {
        if (field && field.id && !seenIds.has(field.id)) {
          seenIds.add(field.id);
          cols.push({
            id: field.id,
            label: field.label || field.id,
          });
        }
      }
    }

    for (const c of candidates) {
      if (c.customAnswers && typeof c.customAnswers === "object") {
        for (const key of Object.keys(c.customAnswers)) {
          if (!seenIds.has(key)) {
            seenIds.add(key);
            cols.push({
              id: key,
              label: key.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase()),
            });
          }
        }
      }
    }

    return cols;
  }, [goal.public_job?.application_form, candidates]);

  // Five columns: who (and where they are in hiring), what is next, the Twin's view,
  // must-haves in words, pay and notice. Everything else is under "Columns", on
  // hover, or in the candidate's panel.
  const SHOWN_AT_FIRST = ["candidate", "next", "recommendation", "evaluation", "pay"];

  interface ColumnDef {
    id: string;
    label: string;
    defaultWidth: number;
    minWidth: number;
    align?: "left" | "right";
  }

  const allColumns: ColumnDef[] = useMemo(() => {
    const customCols: ColumnDef[] = customFormColumns.map((c) => ({
      id: `custom_${c.id}`,
      label: c.label,
      defaultWidth: 150,
      minWidth: 100,
    }));

    return [
      { id: "candidate", label: "Name", defaultWidth: 206, minWidth: 140 },
      { id: "next", label: "Next step", defaultWidth: 250, minWidth: 160 },
      { id: "recommendation", label: "Twin's read", defaultWidth: 150, minWidth: 120 },
      { id: "evaluation", label: "Must-haves", defaultWidth: 124, minWidth: 120 },
      { id: "pay", label: "Pay and notice", defaultWidth: 326, minWidth: 150 },
      { id: "stage", label: "Stage", defaultWidth: 145, minWidth: 110 },
      { id: "role", label: "Function", defaultWidth: 160, minWidth: 120 },
      { id: "email", label: "Email", defaultWidth: 180, minWidth: 130 },
      { id: "phone", label: "Phone", defaultWidth: 135, minWidth: 105 },
      { id: "linkedin", label: "LinkedIn", defaultWidth: 135, minWidth: 105 },
      ...customCols,
      { id: "added", label: "Added", defaultWidth: 125, minWidth: 95 },
      { id: "source", label: "Source", defaultWidth: 110, minWidth: 85 },
      { id: "action", label: "Action", defaultWidth: 90, minWidth: 80, align: "right" },
    ];
  }, [customFormColumns]);

  const [visibleColumns, setVisibleColumns] = useState<Set<string>>(() => {
    return new Set(SHOWN_AT_FIRST);
  });

  const [columnWidths, setColumnWidths] = useState<Record<string, number>>(() => {
    const init: Record<string, number> = { checkbox: 40 };
    allColumns.forEach((c) => {
      init[c.id] = c.defaultWidth;
    });
    return init;
  });

  const resizingRef = useRef<{ colId: string; startX: number; startWidth: number } | null>(null);
  const candidateDialogRef = useRef<HTMLDivElement>(null);
  const addDialogRef = useRef<HTMLDivElement>(null);
  useDialogFocus(candidateDialogRef, Boolean(selectedCandidateId));
  useDialogFocus(addDialogRef, showAddModal, () => setShowAddModal(false));
  const [resizingCol, setResizingCol] = useState<string | null>(null);

  const handleStartResize = (colId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();

    const colDef = allColumns.find((c) => c.id === colId);
    const minW = colDef?.minWidth || 60;
    const currentW = columnWidths[colId] || colDef?.defaultWidth || 140;

    resizingRef.current = { colId, startX: e.clientX, startWidth: currentW };
    setResizingCol(colId);

    const onMouseMove = (moveEvt: MouseEvent) => {
      if (!resizingRef.current) return;
      const deltaX = moveEvt.clientX - resizingRef.current.startX;
      const nextWidth = Math.max(minW, Math.min(800, resizingRef.current.startWidth + deltaX));
      setColumnWidths((prev) => ({
        ...prev,
        [resizingRef.current!.colId]: nextWidth,
      }));
    };

    const onMouseUp = () => {
      resizingRef.current = null;
      setResizingCol(null);
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
    };

    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
  };

  const handleResetColumnWidth = (colId: string, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const colDef = allColumns.find((c) => c.id === colId);
    if (colDef) {
      setColumnWidths((prev) => ({
        ...prev,
        [colId]: colDef.defaultWidth,
      }));
    }
  };

  const toggleColumn = (colId: string) => {
    if (colId === "candidate") return;
    setVisibleColumns((prev) => {
      const next = new Set(prev);
      if (next.has(colId)) {
        if (next.size > 2) next.delete(colId);
      } else {
        next.add(colId);
      }
      return next;
    });
  };

  const showAllColumns = () => {
    setVisibleColumns(new Set(allColumns.map((c) => c.id)));
  };

  const resetAllWidths = () => {
    const init: Record<string, number> = { checkbox: 40 };
    allColumns.forEach((c) => {
      init[c.id] = c.defaultWidth;
    });
    setColumnWidths(init);
  };

  const [showColMenu, setShowColMenu] = useState(false);
  const colMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (colMenuRef.current && !colMenuRef.current.contains(e.target as Node)) {
        setShowColMenu(false);
      }
    };
    if (showColMenu) {
      document.addEventListener("mousedown", handleOutsideClick);
    }
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [showColMenu]);

  // Available Sourcing Runs present on this goal
  const availableSourcingRuns = useMemo(() => {
    const set = new Set<string>();
    candidates.forEach((c) => {
      if (c.sourcingRunId) set.add(c.sourcingRunId);
    });
    return Array.from(set);
  }, [candidates]);

  // Status view counts computed from actual candidate state
  const counts = useMemo(
    () => Object.fromEntries(VIEWS.map((v) => [v, countIn(candidates, v)])) as Record<ViewKey, number>,
    [candidates]
  );

  // Filtered & Sorted Candidates
  const sortedCandidates = useMemo(() => {
    const matching = candidates
      .filter((c) => {
        // Status view filter
        if (!inView(c, activeView)) return false;

        // Sourcing Platform Filter
        if (sourceFilter !== "all") {
          if (sourceFilter === "manual") {
            if (c.sourcePlatform || (c.source && c.source.startsWith("sourcing:"))) return false;
          } else {
            const plat = c.sourcePlatform || (c.source?.startsWith("sourcing:") ? c.source.replace("sourcing:", "") : null);
            if (plat?.toLowerCase() !== sourceFilter.toLowerCase()) return false;
          }
        }

        // Sourcing Run Filter
        if (sourcingRunFilter !== "all") {
          if (c.sourcingRunId !== sourcingRunFilter) return false;
        }

        // Search query filter
        if (searchQuery.trim()) {
          const q = searchQuery.toLowerCase().trim();
          const nameMatch = c.displayName.toLowerCase().includes(q);
          const funcMatch = (c.displayFunction || "").toLowerCase().includes(q);
          const emailMatch = (c.email || "").toLowerCase().includes(q);
          const phoneMatch = (c.phone || "").toLowerCase().includes(q);
          const linkedinMatch = (c.linkedinUrl || "").toLowerCase().includes(q);
          if (!nameMatch && !funcMatch && !emailMatch && !phoneMatch && !linkedinMatch) {
            return false;
          }
        }

        return true;
      });
    if (sortOption === "strongest") return strongestFirst(matching);
    return matching.sort((a, b) => {
        if (sortOption === "date_desc") {
          return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
        }
        if (sortOption === "date_asc") {
          return new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime();
        }
        if (sortOption === "name_asc") {
          return a.displayName.localeCompare(b.displayName);
        }
        if (sortOption === "name_desc") {
          return b.displayName.localeCompare(a.displayName);
        }
        return 0;
      });
  }, [candidates, activeView, searchQuery, sortOption, sourceFilter, sourcingRunFilter]);
  // Resumes finish reading while the recruiter is looking. The rows under the
  // pointer stay where they are, so a click opens the person it was aimed at. "Needs you"
  // waits as well: growing above the list would push the rows out from under the pointer.
  const [held, setHeld] = useState<{ order: string[]; people: CanonicalCandidate[] } | null>(null);
  const filteredCandidates = useMemo(
    () => (held ? inOrder(sortedCandidates, held.order) : sortedCandidates), [sortedCandidates, held]);

  const handleRetryProcessing = async (applicationId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setRetryingId(applicationId);
    setRetryError(null);
    try {
      await api.retryApplicationProcessing(goal.id, applicationId);
      await onRefreshCandidates();
    } catch (err: any) {
      setRetryError(err.message || "Failed to retry processing");
    } finally {
      setRetryingId(null);
    }
  };

  // Selection handlers
  const handleSelectAll = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.checked) {
      setSelectedIds(new Set(filteredCandidates.map((c) => c.id)));
    } else {
      setSelectedIds(new Set());
    }
  };

  const handleToggleRow = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  // Export selected / filtered candidates to CSV with all application input columns
  const [downloaded, setDownloaded] = useState<number | null>(null);
  const [downloadFailed, setDownloadFailed] = useState(false);
  const handleExportCSV = async () => {
    const targets =
      selectedIds.size > 0
        ? candidates.filter((c) => selectedIds.has(c.id))
        : filteredCandidates;

    if (targets.length === 0) return;

    // Numbers written on resumes are read when asked for, so the file has what each page shows.
    setDownloaded(null);
    setDownloadFailed(false);
    let phones: Map<string, string | null | undefined>;
    try {
      phones = new Map((await api.listApplications(goal.id, { phones: true })).map((a) => [a.application_id, a.candidate?.phone]));
    } catch {
      setDownloadFailed(true);
      return;
    }

    const customHeaders = customFormColumns.map((c) => c.label);
    const headers = [
      "Candidate Name",
      "Role / Function",
      "Email",
      "Phone",
      "LinkedIn",
      ...PAY_FIELDS.map((f) => f.label),
      "Pay as Written",
      ...customHeaders,
      "Twin's Read",
      "Your Decision",
      "Your Reason",
      "Stage",
      "Next Step",
      "Needs Attention",
      "Source",
      "Date Added",
      "Criteria Assessments",
    ];

    const rows = targets.map((c) => {
      const critStr = (c.criteria || [])
        .map((cr) => `${cr.name}: ${cr.assessment}`)
        .join("; ");

      const pay = c.raw.candidate?.pay;
      return [
        c.displayName,
        c.displayFunction || "",
        c.email || "",
        c.phone || phones.get(c.id) || "",
        c.linkedinUrl || "",
        ...PAY_FIELDS.map((f) => pay?.[f.key]?.text ?? ""),
        pay?.mentioned?.text ?? "",
        ...customFormColumns.map((col) => String(c.customAnswers?.[col.id] ?? "")),
        displayLabel(c.judgment), c.decision?.label ?? "", c.decision?.reason ?? "", c.nextStep?.phase_label ?? "", c.nextStep?.label ?? "",
        c.needsAttention ? "Yes" : "No",
        displaySource(c.source),
        csvDate(c.createdAt),
        critStr,
      ];
    });

    const blob = new Blob([toCsv([headers, ...rows])], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute(
      "download",
      `${goal.public_job?.public_title || goal.title || "candidates"}-export.csv`
    );
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    setDownloaded(targets.length);
  };

  // Bulk add resumes, then the spreadsheet chosen with them (if any).
  const handleBulkUpload = async () => {
    const resumes = Array.from(uploadFiles ?? []);
    if (resumes.length === 0) {
      if (sheetFile) setAddMode("csv");
      return;
    }
    setIsUploading(true);
    setUploadError(null);
    setUploadNote(null);
    try {
      const result = await api.uploadResumesBulk(goal.id, resumes, (sent, total) =>
        setUploadProgress({ sent, total }),
      );
      await onRefreshCandidates();
      const rejected = result.rejected ?? [];
      const duplicates = result.duplicates ?? [];
      if (duplicates.length > 0) {
        const n = duplicates.length;
        setUploadNote(
          `${result.job_ids.length} added. ${n} ${n === 1 ? "was" : "were"} already on this role, so nothing changed for ${n === 1 ? "that person" : "them"}: ` +
            duplicates.map((d) => d.filename + (d.candidate_name ? ` (${d.candidate_name})` : "")).join("; "),
        );
        setUploadFiles(null);
      }
      if (rejected.length > 0) {
        // G-13: say which files were not added and why, instead of dropping them silently.
        setUploadError(notAddedLine(result.job_ids.length, rejected));
        // The ones that were added are being read; what's left to do is choose other files.
        if (result.job_ids.length > 0) setUploadFiles(null);
      } else if (sheetFile) {
        // Same window, next step: check the spreadsheet's columns.
        if (duplicates.length === 0) {
          const n = result.job_ids.length;
          setUploadNote(`${n} ${n === 1 ? "resume" : "resumes"} added. I'm reading ${n === 1 ? "it" : "them"} now.`);
        }
        setUploadFiles(null);
        setAddMode("csv");
      } else if (duplicates.length === 0) {
        setShowAddModal(false);
        setUploadFiles(null);
      }
    } catch (err: any) {
      setUploadError(err.message || "Couldn't upload those resumes. Try again.");
    } finally {
      setIsUploading(false);
      setUploadProgress(null);
    }
  };

  const isAllSelected =
    filteredCandidates.length > 0 &&
    filteredCandidates.every((c) => selectedIds.has(c.id));
  const isSomeSelected =
    selectedIds.size > 0 && !isAllSelected;

  // Binary modal navigation
  // The order is fixed while someone is open: deciding on them may take them out
  // of this list, and the next person must still be one key away.
  const [openOrder, setOpenOrder] = useState<string[]>([]);
  const listOrder = filteredCandidates.map((c) => c.id).join(",");
  useEffect(() => {
    setOpenOrder((order) => {
      if (!selectedCandidateId) return order.length ? [] : order;
      return order.includes(selectedCandidateId) ? order : listOrder.split(",");
    });
  }, [selectedCandidateId, listOrder]);
  // B-12: people from other roles whose resume names this role's must-haves.
  const [known, setKnown] = useState(0);
  useEffect(() => {
    if (goal.status !== "published") return;
    let live = true;
    api.countKnownPeople(goal.id).then((r) => live && setKnown(r.count), () => undefined);
    return () => { live = false; };
  }, [goal.id, goal.status, goal.requirements_version]);
  // An email sent or feedback written inside someone's page changes what is next
  // for them: re-read the list when leaving them.
  const lastOpen = useRef<string | null>(null);
  const refreshRef = useRef(onRefreshCandidates);
  refreshRef.current = onRefreshCandidates;
  useEffect(() => {
    if (lastOpen.current && lastOpen.current !== selectedCandidateId) void refreshRef.current();
    lastOpen.current = selectedCandidateId ?? null;
  }, [selectedCandidateId]);
  const currentIndex = selectedCandidateId ? openOrder.indexOf(selectedCandidateId) : -1;
  const prevId = currentIndex > 0 ? openOrder[currentIndex - 1] : null;
  const nextId = currentIndex >= 0 ? openOrder[currentIndex + 1] ?? null : null;

  useEffect(() => {
    if (!selectedCandidateId) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        if (e.key === "Escape") {
          onSelectCandidate(null);
        }
        return;
      }

      if (e.key === "Escape") {
        onSelectCandidate(null);
      } else if (e.key === "ArrowLeft") {
        if (prevId) onSelectCandidate(prevId);
      } else if (e.key === "ArrowRight") {
        if (nextId) onSelectCandidate(nextId);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    selectedCandidateId,
    prevId,
    nextId,
    onSelectCandidate,
  ]);

  return (
    <div
      id="tabpanel-candidates"
      role="tabpanel"
      aria-labelledby="tab-candidates"
      className="hw-candidates-workspace"
    >
      {retryError && (
        <div
          role="alert"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            background: "var(--color-danger-subtle)",
            color: "var(--color-danger)",
            border: "1px solid var(--color-danger-border)",
            padding: "8px 14px",
            borderRadius: "var(--radius-md)",
            fontSize: "13px",
            margin: "12px 24px 0 24px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <AlertTriangle size={15} color="var(--color-danger)" />
            <span>{retryError}</span>
          </div>
          <button
            type="button"
            onClick={() => setRetryError(null)}
            style={{ background: "none", border: "none", cursor: "pointer", color: "var(--color-danger)" }}
            aria-label="Dismiss error"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* G-05: open items that need the recruiter for this search */}
      <NeedsYouPanel hiringGoalId={goal.id} candidates={held?.people ?? candidates} onOpen={onSelectCandidate} onChanged={onRefreshCandidates} />
      {/* One line each until opened, so the list stays the page.
          D31: every free place the job is posted, and where candidates came from. */}
      <div className="hw-disclosures">
        <PostingPanel hiringGoalId={goal.id} people={candidates.length} />
        <RejectionsPanel key={goal.status} hiringGoalId={goal.id} />
      </div>
      {/* G-28: assessments made against earlier criteria */}

      {/* ── Toolbar: Title, Search, Filters, Sort, Add Candidate ── */}
      <div className="hw-cand-toolbar">
        <div className="hw-cand-title-block">
          <h2 className="hw-cand-heading">Candidates</h2>
          {/* A count only when a filter or search makes it differ from the tab's own "Candidates N". */}
          {filteredCandidates.length !== candidates.length && (
            <span className="hw-cand-count-badge">
              {filteredCandidates.length} of {candidates.length}
            </span>
          )}
        </div>

        <div className="hw-cand-controls">
          {/* Search Input */}
          <div className="hw-search-input-wrap">
            <Search size={14} className="hw-search-icon" />
            <input
              type="text"
              placeholder="Search name, email, phone"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="hw-search-input"
              aria-label="Search candidates"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery("")}
                style={{
                  position: "absolute",
                  right: "8px",
                  background: "none",
                  border: "none",
                  cursor: "pointer",
                  color: "var(--color-text-disabled)",
                  padding: "2px",
                }}
                aria-label="Clear search"
              >
                <X size={12} />
              </button>
            )}
          </div>

          {/* Sort Dropdown */}
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <select
              value={sortOption}
              onChange={(e) => { setHeld(null); setSortOption(e.target.value as SortOption); }}
              className="hw-select-input"
              aria-label="Sort candidates"
            >
              <option value="strongest">Strongest first</option>
              <option value="date_desc">Newest added</option>
              <option value="date_asc">Oldest added</option>
              <option value="name_asc">Name (A → Z)</option>
              <option value="name_desc">Name (Z → A)</option>
            </select>
          </div>

          {/* Source Platform Filter */}
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <select
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value)}
              className="hw-select-input"
              aria-label="Filter by source platform"
            >
              <option value="all">All sources</option>
              <option value="linkedin">From LinkedIn</option>
              <option value="naukri">From Naukri</option>
              <option value="github">From GitHub</option>
              <option value="manual">Added directly</option>
            </select>
          </div>

          {/* Sourcing Run Filter (if any runs exist) */}
          {availableSourcingRuns.length > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
              <select
                value={sourcingRunFilter}
                onChange={(e) => setSourcingRunFilter(e.target.value)}
                className="hw-select-input"
                aria-label="Filter by sourcing run"
              >
                <option value="all">All sourcing runs</option>
                {availableSourcingRuns.map((rId) => (
                  <option key={rId} value={rId}>
                    Run {rId.slice(0, 8)}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Columns Visibility & Width Customization */}
          {!phone && (<div style={{ position: "relative" }} ref={colMenuRef}>
            <button
              type="button"
              className="hw-btn-secondary hw-btn-icon"
              onClick={() => setShowColMenu((prev) => !prev)}
              title="Columns"
              aria-label="Columns"
              aria-expanded={showColMenu}
            >
              <SlidersHorizontal size={14} aria-hidden="true" />
            <span className="hw-icon-label" aria-hidden="true">Columns</span>
            </button>
            {showColMenu && (
              <div className="hw-col-menu-popover" role="dialog" aria-label="Visible columns menu">
                <div className="hw-col-menu-title">Visible columns</div>
                <div className="hw-col-menu-list">
                  {allColumns.map((col) => {
                    const isChecked = visibleColumns.has(col.id);
                    const isLocked = col.id === "candidate";
                    return (
                      <label key={col.id} className="hw-col-menu-item">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          disabled={isLocked}
                          onChange={() => toggleColumn(col.id)}
                        />
                        <span>{col.label}</span>
                      </label>
                    );
                  })}
                </div>
                <div className="hw-col-menu-actions">
                  <button
                    type="button"
                    className="hw-col-menu-action-btn"
                    onClick={resetAllWidths}
                  >
                    Reset widths
                  </button>
                  <button
                    type="button"
                    className="hw-col-menu-action-btn"
                    onClick={showAllColumns}
                  >
                    Show all
                  </button>
                </div>
              </div>
            )}
          </div>)}

          {/* Export to CSV */}
          <button
            type="button"
            className="hw-btn-secondary hw-btn-icon"
            onClick={handleExportCSV}
            title="Export to CSV"
            aria-label="Export to CSV"
          >
            <Download size={14} aria-hidden="true" />
            <span className="hw-icon-label" aria-hidden="true">Export</span>
          </button>

          {/* S1 (D19): people from other searches */}
          <button
            type="button"
            className="hw-btn-secondary"
            onClick={() => setShowRediscovery(true)}
            title="Find people from your other roles"
          >
            <Users size={14} aria-hidden="true" />
            <span>{known > 0 ? `${known} ${known === 1 ? "person" : "people"} you know may fit` : "People you know"}</span>
          </button>

        </div>
      </div>

      {/* ── Status View Pills Bar (Binary inspired) ──────────── */}
      <div className="hw-status-views-bar" role="group" aria-label="Filter candidates by status">
        {/* Empty lists are noise, except All. "Needs you" is the box above; its list
            opens from a link (?view=needs_review) and then shows here. */}
        {VIEWS.filter((v) => v === "all" || v === activeView || (v !== "needs_review" && counts[v] > 0)).map((v) => (
          <button
            key={v}
            type="button"
            className={`hw-view-pill ${activeView === v ? "hw-view-pill--active" : ""}`}
            aria-pressed={activeView === v}
            onClick={() => setActiveView(v)}
          >
            <span>{VIEW_LABELS[v]}</span>{" "}
            <span className="hw-view-pill-count">{counts[v]}</span>
          </button>
        ))}
      </div>

      {downloaded !== null && (
        <p role="status" style={{ margin: "0 0 8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          Downloaded {downloaded} {downloaded === 1 ? "person" : "people"}.
        </p>
      )}

      {downloadFailed && (
        <p role="alert" style={{ margin: "0 0 8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          Couldn&apos;t prepare the download. Try again.
        </p>
      )}

      {/* ── Bulk Selection Bar ───────────────────────────────── */}
      {selectedIds.size > 0 && (
        <div className="hw-bulk-bar" role="region" aria-label="Decide on the people you ticked">
          <div className="hw-bulk-text">
            {selectedIds.size} {selectedIds.size === 1 ? "candidate" : "candidates"} selected
          </div>
          <div className="hw-bulk-actions">
            <BulkDecide
              hiringGoalId={goal.id}
              people={candidates.filter((c) => selectedIds.has(c.id)).map((c) => ({ id: c.id, name: c.displayName }))}
              onFinished={() => setSelectedIds(new Set())}
              onDone={onRefreshCandidates}
            />
            {selectedIds.size >= 2 && selectedIds.size <= 4 && (
              <button type="button" className="hw-bulk-btn" onClick={() => setComparing([...selectedIds])}>Compare</button>
            )}
            <button
              type="button"
              className="hw-bulk-btn"
              onClick={handleExportCSV}
            >
              <Download size={12} /> Export CSV
            </button>
            <button
              type="button"
              className="hw-bulk-btn--text"
              onClick={() => setSelectedIds(new Set())}
            >
              Deselect all
            </button>
          </div>
        </div>
      )}

      {comparing && (
        <ComparePeople
          hiringGoalId={goal.id}
          ids={comparing}
          onClose={() => setComparing(null)}
          onOpen={(id) => { setComparing(null); onSelectCandidate(id); }}
        />
      )}

      {/* ── Candidate Table Card ─────────────────────────────── */}
      {!phone && (<div className="hw-table-card">
        <div className="hw-table-scroll-wrap">
          <table className={`hw-candidate-table ${density === "compact" ? "hw-candidate-table--compact" : ""}`}>
            <thead>
              <tr>
                <th className="th-checkbox">
                  <input
                    type="checkbox"
                    checked={isAllSelected}
                    ref={(el) => {
                      if (el) el.indeterminate = isSomeSelected;
                    }}
                    onChange={handleSelectAll}
                    aria-label="Select all candidates in this view"
                  />
                </th>
                {allColumns
                  .filter((col) => visibleColumns.has(col.id))
                  .map((col) => (
                    <th
                      key={col.id}
                      className={col.id === "candidate" ? "th-col-candidate" : undefined}
                      style={{
                        width: columnWidths[col.id] ? `${columnWidths[col.id]}px` : `${col.defaultWidth}px`,
                        minWidth: `${col.minWidth}px`,
                        maxWidth: columnWidths[col.id] ? `${columnWidths[col.id]}px` : undefined,
                        textAlign: col.align || "left",
                        paddingRight: col.id === "action" ? "20px" : undefined,
                      }}
                    >
                      <div
                        className="hw-th-content"
                        style={{ justifyContent: col.align === "right" ? "flex-end" : "space-between" }}
                      >
                        <span>{col.label}</span>
                      </div>
                      <div
                        className={`hw-col-resizer ${resizingCol === col.id ? "hw-col-resizer--active" : ""}`}
                        onMouseDown={(e) => handleStartResize(col.id, e)}
                        onDoubleClick={(e) => handleResetColumnWidth(col.id, e)}
                        title="Drag to expand / resize column width. Double-click to reset."
                      />
                    </th>
                  ))}
              </tr>
            </thead>

            <tbody onMouseEnter={() => setHeld({ order: sortedCandidates.map((c) => c.id), people: candidates })} onMouseLeave={() => setHeld(null)}>
              {filteredCandidates.length === 0 ? (
                <tr>
                  <td colSpan={visibleColumns.size + 1}>
                    <div className="hw-table-empty">
                      <div className="hw-table-empty-title">
                        {candidates.length === 0
                          ? "No candidates yet"
                          : "No one matches this view"}
                      </div>
                      <div className="hw-table-empty-desc">
                        {candidates.length === 0
                          ? "Add resumes, or share the job link. Your Twin reads everyone who comes in."
                          : "Try a different search or another view above."}
                      </div>
                      {searchQuery ? (
                        <button
                          type="button"
                          className="hw-btn-secondary"
                          style={{ marginTop: "12px" }}
                          onClick={() => setSearchQuery("")}
                        >
                          Clear search filter
                        </button>
                      ) : candidates.length === 0 ? (
                        <button
                          type="button"
                          className="hw-btn-primary"
                          style={{ marginTop: "12px" }}
                          onClick={() => { setUploadNote(null); setShowAddModal(true); }}
                        >
                          <Plus size={14} /> Add candidates
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ) : (
                filteredCandidates.map((c) => {
                  const isSelected = selectedIds.has(c.id);

                  // Initials for avatar
                  const initials = initialsOf(c.displayName);

                  const recBadgeClass = recClass(c);

                  // Workflow Stage Badge class
                  const stageBadgeClass =
                    inView(c, "out") || inView(c, "withdrew")
                      ? "hw-stage-badge--notmatch"
                      : c.shortlistingStatus === "shortlisted"
                      ? "hw-stage-badge--shortlisted"
                      : c.stageLabel === "Evaluating Candidate"
                      ? "hw-stage-badge--evaluating"
                      : c.stageLabel === "Ready for Shortlisting"
                      ? "hw-stage-badge--ready"
                      : c.stageLabel === "Awaiting Candidate"
                      ? "hw-stage-badge--awaiting-candidate"
                      : c.stageLabel === "Investigating"
                      ? "hw-stage-badge--investigating"
                      : c.stageLabel === "Processing Evidence"
                      ? "hw-stage-badge--processing-evidence"
                      : c.stageLabel === "Needs Review"
                      ? "hw-stage-badge--review"
                      : c.stageLabel === "Processing Issue"
                      ? "hw-stage-badge--issue"
                      : c.stageLabel === "Not Shortlisted"
                      ? "hw-stage-badge--notmatch"
                      : "hw-stage-badge--awaiting-investigation";

                  const criteria = c.criteria || [];

                  return (
                    <tr
                      key={c.id}
                      className={`row-interactive ${isSelected ? "row-selected" : ""}`}
                      onClick={() => onSelectCandidate(c.id)}
                    >
                      {/* Checkbox */}
                      <td className="td-checkbox" onClick={(e) => handleToggleRow(c.id, e)}>
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => {}}
                          aria-label={`Select candidate ${c.displayName}`}
                        />
                      </td>

                      {/* Candidate Name (single-line fixed height) */}
                      {visibleColumns.has("candidate") && (
                        <td
                          className="td-col-candidate"
                          style={{
                            width: columnWidths["candidate"] ? `${columnWidths["candidate"]}px` : "200px",
                            maxWidth: columnWidths["candidate"] ? `${columnWidths["candidate"]}px` : "200px",
                          }}
                        >
                          <div className="hw-cand-identity-single">
                            <div className={`hw-cand-avatar ${c.lane === "1" ? "hw-cand-avatar--active" : ""}`} aria-hidden="true">
                              {initials}
                            </div>
                            <div className="hw-cand-name-stack">
                              <button
                                type="button"
                                className="hw-cand-name-btn"
                                onClick={(e) => { e.stopPropagation(); onSelectCandidate(c.id); }}
                              >
                                {c.displayName}
                              </button>
                              {/* Where they are in hiring, once past the Twin's read (the Stage column, in place) */}
                              {!visibleColumns.has("stage") && (c.processingStatus === "failed" || c.decision || inHiring(c)) && (
                                <span className="hw-cand-stage" style={c.processingStatus === "failed" ? { color: "var(--color-danger)" } : undefined}>
                                  {c.processingStatus === "failed" ? "Couldn't read" : statusLabel(c)}
                                </span>
                              )}
                            </div>
                          </div>
                        </td>
                      )}

                      {/* Stage (single-line badge) */}
                      {visibleColumns.has("stage") && (
                        <td
                          style={{
                            width: columnWidths["stage"] ? `${columnWidths["stage"]}px` : "145px",
                            maxWidth: columnWidths["stage"] ? `${columnWidths["stage"]}px` : "145px",
                          }}
                        >
                          <span
                            className={`hw-stage-badge ${stageBadgeClass}`}
                            style={c.processingStatus === "failed" ? { color: "var(--color-danger)" } : undefined}
                          >
                            {c.processingStatus === "failed" ? "Couldn't read" : c.decision || inHiring(c) ? statusLabel(c) : displayLabel(c.stageLabel || c.stage)}
                          </span>
                        </td>
                      )}

                      {/* What happens next, and so who it waits on (B-01) */}
                      {visibleColumns.has("next") && (
                        <td
                          className="hw-td-wrap"
                          style={{
                            width: `${columnWidths["next"] ?? 420}px`, maxWidth: `${columnWidths["next"] ?? 420}px`,
                            color: c.needsAttention ? "var(--color-text-primary)" : "var(--color-text-secondary)",
                          }}
                        >
                          {/* Who needs the recruiter, said short: the sentence is in the box above and in their panel. */}
                          {c.needsAttention ? <NeedsYouFor action={c.nextStep?.action} /> : <StepWords words={candidateWords(c)} />}
                        </td>
                      )}

                      {/* Twin Recommendation (single-line badge) */}
                      {visibleColumns.has("recommendation") && (
                        <td
                          style={{
                            width: columnWidths["recommendation"] ? `${columnWidths["recommendation"]}px` : "175px",
                            maxWidth: columnWidths["recommendation"] ? `${columnWidths["recommendation"]}px` : "175px",
                          }}
                        >
                          <span className={`hw-rec-badge ${recBadgeClass}`}>
                            {displayLabel(c.judgment)}
                          </span>
                        </td>
                      )}

                      {/* Evaluation (single-line fixed height, chips + popover) */}
                      {visibleColumns.has("evaluation") && (
                        <td
                          style={{
                            width: columnWidths["evaluation"] ? `${columnWidths["evaluation"]}px` : "230px",
                            maxWidth: columnWidths["evaluation"] ? `${columnWidths["evaluation"]}px` : "230px",
                          }}
                        >
                          <div className="hw-eval-cell-single">
                            {c.processingStatus === "failed" ? (
                              <span className="hw-musthaves" style={{ color: "var(--color-danger)" }} title={c.processingError || undefined}>
                                <AlertTriangle size={12} aria-hidden="true" /> Couldn&apos;t read
                                {!visibleColumns.has("action") && (
                                  <button
                                    type="button"
                                    className="hw-retry-link"
                                    onClick={(e) => handleRetryProcessing(c.id, e)}
                                    disabled={retryingId === c.id}
                                  >
                                    {retryingId === c.id ? "Retrying…" : "Retry"}
                                  </button>
                                )}
                              </span>
                            ) : c.processingStatus === "retry_wait" && c.processingError ? (
                              // Daily AI limit: waiting, not failed; it is read automatically after the reset.
                              <span className="hw-musthaves" style={{ color: "var(--color-warning)" }} title={c.processingError}>
                                <Clock size={12} aria-hidden="true" /> Read after today&apos;s AI limit resets
                              </span>
                            ) : criteria.length === 0 ? (
                              <span className="hw-eval-pending">
                                {c.processingStatus === "queued" || c.processingStatus === "running" ? "Reading…" : "Not read yet"}
                              </span>
                            ) : (
                              <HoverDetail
                                className="hw-musthaves"
                                label={`Must-haves: ${mustHaveWords(criteria) ?? "none for this role"}`}
                                detail={
                                  <>
                                    {[["Must-haves", criteria.filter((cr) => cr.is_core)], ["Nice-to-haves", criteria.filter((cr) => !cr.is_core)]].map(([title, list]) =>
                                      (list as typeof criteria).length > 0 && (
                                        <div key={title as string} className="ui-hover-detail-group">
                                          <div className="ui-hover-detail-title">{title as string}</div>
                                          {(list as typeof criteria).map((cr, idx) => (
                                            <div key={idx} className="ui-hover-detail-row">
                                              <span>{cr.name}</span>
                                              <span>{requirementWord(cr.assessment)}</span>
                                            </div>
                                          ))}
                                        </div>
                                      ))}
                                  </>
                                }
                              >
                                {mustHaveWords(criteria) ?? "No must-haves"}
                              </HoverDetail>
                            )}
                          </div>
                        </td>
                      )}

                      {visibleColumns.has("pay") && (
                        <td style={{ width: `${columnWidths["pay"] || 190}px`, maxWidth: `${columnWidths["pay"] || 190}px` }}>
                          <PayCell pay={c.raw.candidate?.pay} unread={unreadWords(c) !== null} />
                        </td>
                      )}

                      {/* Role / Function */}
                      {visibleColumns.has("role") && (
                        <td
                          style={{
                            color: "var(--color-text-secondary)",
                            width: columnWidths["role"] ? `${columnWidths["role"]}px` : "160px",
                            maxWidth: columnWidths["role"] ? `${columnWidths["role"]}px` : "160px",
                          }}
                          title={c.displayFunction || undefined}
                        >
                          {c.displayFunction || <span style={{ color: "var(--color-text-tertiary)" }}>—</span>}
                        </td>
                      )}

                      {/* Email */}
                      {visibleColumns.has("email") && (
                        <td
                          style={{
                            color: "var(--color-text-secondary)",
                            width: columnWidths["email"] ? `${columnWidths["email"]}px` : "180px",
                            maxWidth: columnWidths["email"] ? `${columnWidths["email"]}px` : "180px",
                          }}
                          title={c.email || ""}
                        >
                          {c.email || <span style={{ color: "var(--color-text-disabled)" }}>—</span>}
                        </td>
                      )}

                      {/* Phone [Application Input] */}
                      {visibleColumns.has("phone") && (
                        <td
                          style={{
                            width: columnWidths["phone"] ? `${columnWidths["phone"]}px` : "135px",
                            maxWidth: columnWidths["phone"] ? `${columnWidths["phone"]}px` : "135px",
                          }}
                        >
                          {c.phone ? (
                            <a
                              href={`tel:${c.phone}`}
                              onClick={(e) => e.stopPropagation()}
                              className="hw-phone-link"
                              title={c.phone}
                            >
                              {c.phone}
                            </a>
                          ) : (
                            <span style={{ color: "var(--color-text-disabled)" }}>—</span>
                          )}
                        </td>
                      )}

                      {/* LinkedIn [Application Input] */}
                      {visibleColumns.has("linkedin") && (
                        <td
                          style={{
                            width: columnWidths["linkedin"] ? `${columnWidths["linkedin"]}px` : "135px",
                            maxWidth: columnWidths["linkedin"] ? `${columnWidths["linkedin"]}px` : "135px",
                          }}
                        >
                          {c.linkedinUrl ? (
                            <a
                              href={c.linkedinUrl.startsWith("http") ? c.linkedinUrl : `https://${c.linkedinUrl}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hw-linkedin-link"
                              title={c.linkedinUrl}
                            >
                              <BrandLogo brand="linkedin" />
                              <span className="hw-linkedin-text">
                                {c.linkedinUrl.replace(/^https?:\/\/(www\.)?linkedin\.com\/in\//i, "").replace(/\/$/, "") || "Profile"}
                              </span>
                              <ExternalLink size={10} style={{ opacity: 0.6, flexShrink: 0 }} />
                            </a>
                          ) : (
                            <span style={{ color: "var(--color-text-disabled)" }}>—</span>
                          )}
                        </td>
                      )}

                      {/* Custom Application Form Questions */}
                      {customFormColumns.map((customCol) => {
                        const colKey = `custom_${customCol.id}`;
                        if (!visibleColumns.has(colKey)) return null;
                        const rawAns = c.customAnswers?.[customCol.id];
                        const ansText =
                          rawAns !== undefined && rawAns !== null && String(rawAns).trim() !== ""
                            ? typeof rawAns === "boolean"
                              ? rawAns
                                ? "Yes"
                                : "No"
                              : Array.isArray(rawAns)
                              ? rawAns.join(", ")
                              : String(rawAns)
                            : null;

                        return (
                          <td
                            key={colKey}
                            style={{
                              width: columnWidths[colKey] ? `${columnWidths[colKey]}px` : "150px",
                              maxWidth: columnWidths[colKey] ? `${columnWidths[colKey]}px` : "150px",
                            }}
                            title={ansText || ""}
                          >
                            {ansText ? (
                              <span className="hw-custom-ans-text">{ansText}</span>
                            ) : (
                              <span style={{ color: "var(--color-text-disabled)" }}>—</span>
                            )}
                          </td>
                        );
                      })}

                      {/* Added */}
                      {visibleColumns.has("added") && (
                        <td
                          style={{
                            color: "var(--color-text-secondary)",
                            width: columnWidths["added"] ? `${columnWidths["added"]}px` : "125px",
                            maxWidth: columnWidths["added"] ? `${columnWidths["added"]}px` : "125px",
                          }}
                        >
                          {formatDate(c.createdAt)}
                        </td>
                      )}

                      {/* Source */}
                      {visibleColumns.has("source") && (
                        <td
                          style={{
                            color: "var(--color-text-secondary)",
                            width: columnWidths["source"] ? `${columnWidths["source"]}px` : "110px",
                            maxWidth: columnWidths["source"] ? `${columnWidths["source"]}px` : "110px",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                            {c.sourcePlatform ? (
                              <span
                                style={{
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: "4px",
                                  padding: "2px 6px",
                                  borderRadius: "var(--radius-md)",
                                  fontSize: "12px",
                                  fontWeight: 500,
                                  background:
                                    c.sourcePlatform.toLowerCase() === "linkedin"
                                      ? "var(--source-linkedin-tint)"
                                      : c.sourcePlatform.toLowerCase() === "github"
                                      ? "var(--color-surface-sunken)"
                                      : "var(--color-info-subtle)",
                                  color:
                                    c.sourcePlatform.toLowerCase() === "linkedin"
                                      ? "var(--source-linkedin)"
                                      : c.sourcePlatform.toLowerCase() === "github"
                                      ? "var(--color-text-primary)"
                                      : "var(--color-info)",
                                  // A brand keeps its owner's spelling ("LinkedIn", "GitHub"); anything else is capitalised.
                                  textTransform: brandForSource(c.sourcePlatform) ? "none" : "capitalize",
                                }}
                              >
                                {brandForSource(c.sourcePlatform) && <BrandLogo brand={brandForSource(c.sourcePlatform)!} />}
                                {c.sourcePlatform.toLowerCase() === "internal" ? "From another search" : sourceDisplayName(c.sourcePlatform)}
                                {c.externalProfileUrl && (
                                  <a
                                    href={c.externalProfileUrl}
                                    target="_blank"
                                    rel="noreferrer"
                                    onClick={(e) => e.stopPropagation()}
                                    style={{ color: "inherit", display: "inline-flex" }}
                                    title={`View ${c.sourcePlatform} profile`}
                                  >
                                    <ExternalLink size={10} />
                                  </a>
                                )}
                              </span>
                            ) : (
                              <span style={{ fontSize: "12px", textTransform: "capitalize" }}>
                                {c.source || "Manual"}
                              </span>
                            )}
                          </div>
                        </td>
                      )}

                      {/* Actions */}
                      {visibleColumns.has("action") && (
                        <td
                          style={{
                            textAlign: "right",
                            paddingRight: "20px",
                            width: columnWidths["action"] ? `${columnWidths["action"]}px` : "120px",
                            maxWidth: columnWidths["action"] ? `${columnWidths["action"]}px` : "120px",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: "6px" }}>
                            {c.processingStatus === "failed" && (
                              <button
                                type="button"
                                className="hw-btn-secondary"
                                style={{
                                  padding: "3px 6px",
                                  fontSize: "12px",
                                  borderColor: "var(--color-danger-border)",
                                  color: "var(--color-danger)",
                                  background: "var(--color-danger-subtle)",
                                }}
                                onClick={(e) => handleRetryProcessing(c.id, e)}
                                disabled={retryingId === c.id}
                                title="Retry candidate processing"
                              >
                                {retryingId === c.id ? "Retrying…" : "Retry"}
                              </button>
                            )}
                            <button
                              type="button"
                              className="hw-btn-secondary"
                              style={{ padding: "4px 8px", fontSize: "12px" }}
                              onClick={(e) => {
                                e.stopPropagation();
                                onSelectCandidate(c.id);
                              }}
                            >
                              Details <ChevronRight size={12} />
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>)}

      {/* A phone: the same people as cards, not a squeezed table (problem 4). */}
      {phone && (<ul className="hw-cand-cards" aria-label="Candidates">
        {filteredCandidates.length === 0 ? (
          <li className="hw-cand-card hw-cand-card--empty">
            {candidates.length === 0 ? "No candidates yet. Add resumes, or share the job link." : "No one matches this view."}
          </li>
        ) : filteredCandidates.map((c) => {
          const stage = c.processingStatus === "failed" ? null : c.decision || inHiring(c) ? statusLabel(c) : null;
          return (
            <li key={c.id} className={`hw-cand-card ${selectedIds.has(c.id) ? "hw-cand-card--selected" : ""}`} onClick={() => onSelectCandidate(c.id)}>
              <div className="hw-cand-card-top">
                <input
                  type="checkbox"
                  checked={selectedIds.has(c.id)}
                  onClick={(e) => handleToggleRow(c.id, e)}
                  onChange={() => {}}
                  aria-label={`Select candidate ${c.displayName}`}
                />
                {/* Name and stage on one line, so a card is as short as it can be. */}
                <div className="hw-cand-card-name">
                  <button type="button" className="hw-cand-name-btn" onClick={(e) => { e.stopPropagation(); onSelectCandidate(c.id); }}>
                    {c.displayName}
                  </button>
                  {stage && <span className="hw-cand-stage"> · {stage}</span>}
                </div>
                <span className={`hw-rec-badge ${recClass(c)}`}>{displayLabel(c.judgment)}</span>
              </div>
              <p className="hw-cand-card-next">
                {c.needsAttention ? <NeedsYouFor action={c.nextStep?.action} /> : <StepWords words={candidateWords(c)} />}
              </p>
              <div className="hw-cand-card-meta">
                <span>{unreadWords(c) ?? `Must-haves: ${mustHaveWords(c.criteria) ?? "none"}`}</span>
                <PayCell pay={c.raw.candidate?.pay} inline unread={unreadWords(c) !== null} />
              </div>
              {c.processingStatus === "failed" && (
                <button type="button" className="hw-retry-link" onClick={(e) => handleRetryProcessing(c.id, e)} disabled={retryingId === c.id}>
                  {retryingId === c.id ? "Retrying…" : "Retry reading"}
                </button>
              )}
            </li>
          );
        })}
      </ul>)}

      {/* ── Binary-Style Centered Pop-Up Modal for Candidate Details ── */}
      {selectedCandidateId && (
        <div
          ref={candidateDialogRef}
          className="hw-modal-overlay"
          onClick={() => onSelectCandidate(null)}
          role="dialog"
          aria-modal="true"
          aria-label="Candidate details"
        >
          {prevId && (
            <button
              type="button"
              className="hw-modal-nav-arrow hw-modal-nav-arrow--left"
              onClick={(e) => {
                e.stopPropagation();
                onSelectCandidate(prevId);
              }}
              aria-label="Previous candidate"
              title="Previous candidate (Left arrow)"
            >
              <ChevronLeft size={24} />
            </button>
          )}

          <div
            className="hw-modal-card-binary"
            onClick={(e) => e.stopPropagation()}
          >
            <CandidateWorkspace
              applicationId={selectedCandidateId}
              compact
              onClose={() => onSelectCandidate(null)}
              onChanged={() => void onRefreshCandidates()}
            />
          </div>

          {nextId && (
            <button
              type="button"
              className="hw-modal-nav-arrow hw-modal-nav-arrow--right"
              onClick={(e) => {
                e.stopPropagation();
                onSelectCandidate(nextId);
              }}
              aria-label="Next candidate"
              title="Next candidate (Right arrow)"
            >
              <ChevronRight size={24} />
            </button>
          )}
        </div>
      )}

      {showRediscovery && (
        <RediscoveryPanel
          hiringGoalId={goal.id}
          onClose={() => setShowRediscovery(false)}
          onAdded={onRefreshCandidates}
          onOpenUpload={() => {
            setShowRediscovery(false);
            setShowAddModal(true);
          }}
        />
      )}

      {/* ── Add Candidate Modal ──────────────────────────────── */}
      {showAddModal && (
        <div
          ref={addDialogRef}
          className="hw-modal-backdrop"
          onClick={() => setShowAddModal(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Add candidates"
        >
          <div
            className="hw-modal-card hw-modal-card--wide"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="hw-modal-header">
              <h3 className="hw-modal-title">Add candidates</h3>
              <button
                type="button"
                className="hw-drawer-close-btn"
                onClick={() => setShowAddModal(false)}
                aria-label="Close modal"
              >
                <X size={18} />
              </button>
            </div>

            <div role="tablist" aria-label="How to add candidates" className="hw-add-tabs" style={{ display: "flex", gap: "4px", padding: "0 20px", borderBottom: "1px solid var(--color-border-subtle)" }}>
              {(["resumes", "csv", "greenhouse", "extension"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  role="tab"
                  aria-selected={addMode === mode}
                  onClick={() => setAddMode(mode)}
                  style={{ border: "none", background: "none", padding: "10px 12px", fontSize: "13px", fontWeight: 500, cursor: "pointer", color: addMode === mode ? "var(--color-text-primary)" : "var(--color-text-tertiary)", borderBottom: addMode === mode ? "2px solid var(--color-accent)" : "2px solid transparent" }}
                >
                  {mode === "greenhouse" ? (
                    <BrandLabel brand="greenhouse" />
                  ) : mode === "extension" ? (
                    <BrandLabel brand="chrome">Chrome extension</BrandLabel>
                  ) : (
                    { resumes: "Resumes", csv: "Spreadsheet" }[mode]
                  )}
                </button>
              ))}
            </div>

            {addMode === "csv" ? (
              <div className="hw-modal-body">
                {uploadNote && (
                  <div role="status" style={{ marginBottom: "14px", padding: "10px 12px", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-md)", fontSize: "13px" }}>
                    {uploadNote}
                  </div>
                )}
                <CsvImportPanel
                  hiringGoalId={goal.id}
                  initialFile={sheetFile}
                  onImported={onRefreshCandidates}
                  onDone={() => { setShowAddModal(false); setSheetFile(null); setUploadNote(null); }}
                />
              </div>
            ) : addMode === "greenhouse" ? (
              <div className="hw-modal-body">
                <GreenhouseImportPanel
                  hiringGoalId={goal.id}
                  onImported={onRefreshCandidates}
                  onDone={() => setShowAddModal(false)}
                />
              </div>
            ) : addMode === "extension" ? (
              <div className="hw-modal-body" style={{ fontSize: "14px", display: "flex", flexDirection: "column", gap: "8px" }}>
                <p style={{ margin: 0 }}>
                  Click the Recruiter AI icon in Chrome, choose this role, type the person&apos;s details and attach their
                  resume. Your Twin then reads them like any candidate. Nobody is contacted.
                </p>
                <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
                  Many at once? Export them from Naukri Resdex, LinkedIn Recruiter or your ATS and use Spreadsheet: the
                  columns are matched for you.
                </p>
                <div>
                  <a className="hw-btn-primary" href="/settings?tab=integrations" style={{ textDecoration: "none" }}>
                    <BrandLabel brand="chrome">Get the Chrome extension</BrandLabel>
                  </a>
                </div>
              </div>
            ) : (
            <>
            <div className="hw-modal-body">
              <label
                className="hw-dropzone"
                style={{ display: "block" }}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  if (e.dataTransfer.files) {
                    pickFiles(e.dataTransfer.files);
                  }
                }}
              >
                <UploadCloud
                  size={32}
                  style={{ margin: "0 auto 12px", color: "var(--color-text-tertiary)" }}
                />
                <div style={{ fontWeight: 500, fontSize: "14px", color: "var(--color-text-primary)" }}>
                  {(uploadFiles && uploadFiles.length > 0) || sheetFile
                    ? [
                        uploadFiles && uploadFiles.length > 0 ? `${uploadFiles.length} ${uploadFiles.length === 1 ? "resume" : "resumes"}` : null,
                        sheetFile ? "1 spreadsheet" : null,
                      ].filter(Boolean).join(" and ") + " selected"
                    : "Drop resumes or a spreadsheet here, or choose files"}
                </div>
                <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "4px" }}>
                  PDF or DOCX resumes; CSV or Excel spreadsheets.
                </div>
                <input
                  type="file"
                  multiple
                  accept=".pdf,.docx,.csv,.xlsx,.xls"
                  // Hidden from sight, not from the keyboard: Tab reaches it and Enter opens the file chooser.
                  className="sr-only"
                  onChange={(e) => pickFiles(e.target.files)}
                />
              </label>

              {uploadFiles && uploadFiles.length > 0 && (
                <div style={{ marginTop: "14px", display: "flex", flexDirection: "column", gap: "6px" }}>
                  <div style={{ fontSize: "12px", fontWeight: 500, color: "var(--color-text-tertiary)" }}>
                    Resumes ({uploadFiles.length}):
                  </div>
                  <div style={{ maxHeight: "120px", overflowY: "auto", display: "flex", flexDirection: "column", gap: "4px" }}>
                    {Array.from(uploadFiles).map((f, i) => (
                      <div
                        key={i}
                        style={{
                          fontSize: "12px",
                          display: "flex",
                          alignItems: "center",
                          gap: "6px",
                          color: "var(--color-text-secondary)",
                        }}
                      >
                        <FileText size={12} color="var(--color-text-tertiary)" />
                        <span>{f.name}</span>
                        <span style={{ color: "var(--color-text-disabled)" }}>({Math.round(f.size / 1024)} KB)</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {sheetFile && (
                <div style={{ marginTop: "14px", fontSize: "12px", color: "var(--color-text-secondary)", display: "flex", gap: "6px", alignItems: "center" }}>
                  <FileText size={12} color="var(--color-text-tertiary)" />
                  <span><strong>Spreadsheet:</strong> {sheetFile.name}. You check its columns next; nobody is contacted.</span>
                </div>
              )}

              {uploadNote && (
                <div role="status" style={{ marginTop: "14px", padding: "10px 12px", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-md)", fontSize: "13px" }}>
                  {uploadNote}
                </div>
              )}

              {uploadError && (
                <div
                  role="alert"
                  style={{
                    marginTop: "14px",
                    padding: "10px 12px",
                    background: "var(--color-danger-subtle)",
                    color: "var(--color-danger)",
                    borderRadius: "var(--radius-md)",
                    fontSize: "13px",
                  }}
                >
                  {uploadError}
                </div>
              )}
            </div>

            <div className="hw-modal-footer">
              <button
                type="button"
                className="hw-btn-secondary"
                onClick={() => setShowAddModal(false)}
                disabled={isUploading}
              >
                {/* Once something was added, closing cancels nothing. */}
                {uploadNote ? "Done" : "Cancel"}
              </button>
              <button
                type="button"
                className="hw-btn-primary"
                onClick={handleBulkUpload}
                disabled={isUploading || ((!uploadFiles || uploadFiles.length === 0) && !sheetFile)}
              >
                {isUploading
                  ? uploadProgress && uploadProgress.total > 0
                    ? `Uploading ${uploadProgress.sent} of ${uploadProgress.total}…`
                    : "Uploading…"
                  : sheetFile && !(uploadFiles && uploadFiles.length > 0) ? "Check the columns" : "Add and read"}
              </button>
            </div>
            </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
