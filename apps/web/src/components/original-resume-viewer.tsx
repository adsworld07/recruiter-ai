"use client";

import { displaySource } from "@/lib/canonical-state";
import { BrandLabel } from "@/components/ui/brand-logo";
import { brandForSource } from "@/lib/brands";
import React, { useEffect, useState, useCallback } from "react";
import * as api from "@/lib/api";
import { ResumeUploadButton } from "@/components/resume-upload-button";
import {
  FileText,
  Download,
  ExternalLink,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  AlertCircle,
  FileWarning,
  Loader2,
  Sparkles,
  ChevronDown,
  ChevronUp,
} from "lucide-react";

interface OriginalResumeViewerProps {
  applicationId: string;
  candidateName?: string | null;
  candidateEmail?: string | null;
  parsedSummary?: string | null;
  source?: string | null;
}

export function OriginalResumeViewer({
  applicationId,
  candidateName,
  candidateEmail,
  parsedSummary,
  source,
}: OriginalResumeViewerProps) {
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [metadata, setMetadata] = useState<api.ResumeMetadataOut | null>(null);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number>(100);
  const [showSummaryDrawer, setShowSummaryDrawer] = useState<boolean>(false);
  const [downloading, setDownloading] = useState<boolean>(false);

  const loadResume = useCallback(async () => {
    setLoading(true);
    setError(null);
    if (pdfBlobUrl) {
      URL.revokeObjectURL(pdfBlobUrl);
      setPdfBlobUrl(null);
    }

    try {
      const meta = await api.getApplicationResume(applicationId);
      setMetadata(meta);

      if (meta.has_resume && meta.preview_type === "pdf") {
        try {
          const blob = await api.fetchResumeBlob(applicationId);
          const url = URL.createObjectURL(blob);
          setPdfBlobUrl(url);
        } catch (fileErr: any) {
          console.error("Failed to load PDF blob:", fileErr);
          // If blob fetch failed, still show the metadata and allow direct download/retry
          setError(fileErr?.message || "Failed to load PDF document bytes");
        }
      }
    } catch (err: any) {
      console.error("Failed to fetch resume metadata:", err);
      setError(err?.message || "Couldn't load the resume. Try again in a moment.");
    } finally {
      setLoading(false);
    }
  }, [applicationId]);

  useEffect(() => {
    loadResume();
    return () => {
      if (pdfBlobUrl) {
        URL.revokeObjectURL(pdfBlobUrl);
      }
    };
  }, [applicationId]);

  const handleDownload = async () => {
    if (!metadata) return;
    setDownloading(true);
    try {
      if (pdfBlobUrl) {
        const a = document.createElement("a");
        a.href = pdfBlobUrl;
        a.download = metadata.filename || "Resume.pdf";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      } else {
        const downloadUrl = api.getResumeDownloadUrl(applicationId);
        const a = document.createElement("a");
        a.href = downloadUrl;
        a.download = metadata.filename || "Resume";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
    } catch (e: any) {
      console.error("Download failed:", e);
    } finally {
      setDownloading(false);
    }
  };

  const handleOpenInNewTab = () => {
    if (pdfBlobUrl) {
      window.open(pdfBlobUrl, "_blank");
    } else {
      window.open(api.getResumeFileUrl(applicationId), "_blank");
    }
  };

  const formatFileSize = (bytes?: number | null) => {
    if (!bytes || bytes <= 0) return null;
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  // 1. Loading State
  if (loading) {
    return (
      <div
        className="resume-viewer-container"
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          minHeight: "560px",
          padding: "48px 24px",
          color: "var(--color-text-tertiary)",
        }}
      >
        <Loader2
          size={36}
          className="animate-spin"
          style={{ color: "var(--color-text-tertiary)", marginBottom: "16px" }}
        />
        <div style={{ fontSize: "16px", fontWeight: 500, color: "var(--color-text-primary)" }}>
          Loading the resume…
        </div>
        <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", marginTop: "4px" }}>
          Accessing verified file from secure storage...
        </div>
      </div>
    );
  }

  // 2. Error State
  if (error && (!metadata || !metadata.has_resume)) {
    return (
      <div
        className="resume-viewer-container"
        style={{
          maxWidth: "680px",
          margin: "48px auto",
          padding: "32px",
          background: "var(--color-surface)",
          borderRadius: "var(--radius-lg)",
          border: "1px solid var(--color-danger-subtle)",
          boxShadow: "var(--shadow-sm)",
          textAlign: "center",
        }}
      >
        <div
          style={{
            width: "48px",
            height: "48px",
            borderRadius: "50%",
            background: "var(--color-danger-subtle)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            margin: "0 auto 16px auto",
            color: "var(--color-danger)",
          }}
        >
          <AlertCircle size={24} />
        </div>
        <h3
          style={{
            fontSize: "16px",
            fontWeight: 600,
            color: "var(--color-danger)",
            margin: "0 0 8px 0",
          }}
        >
          Couldn't load the resume
        </h3>
        <p style={{ color: "var(--color-text-tertiary)", fontSize: "14px", margin: "0 0 20px 0" }}>
          {error}
        </p>
        <button
          type="button"
          onClick={loadResume}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "8px",
            padding: "8px 16px",
            fontSize: "14px",
            fontWeight: 500,
            borderRadius: "var(--radius-md)",
            background: "var(--color-accent)",
            color: "var(--color-accent-foreground)",
            border: "none",
            cursor: "pointer",
          }}
        >
          Retry
        </button>
      </div>
    );
  }

  // 3. Missing Resume State (Candidate has no uploaded file)
  if (!metadata || !metadata.has_resume) {
    return (
      <div
        className="resume-viewer-container"
        style={{
          maxWidth: "680px",
          margin: "48px auto",
          padding: "40px 32px",
          background: "var(--color-surface)",
          borderRadius: "var(--radius-lg)",
          border: "1px solid var(--color-border-subtle)",
          boxShadow: "var(--shadow-sm)",
          textAlign: "center",
        }}
      >
        <div
          style={{
            width: "52px",
            height: "52px",
            borderRadius: "50%",
            background: "var(--color-surface-sunken)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            margin: "0 auto 16px auto",
            color: "var(--color-text-tertiary)",
          }}
        >
          <FileWarning size={28} />
        </div>
        <h3
          style={{
            fontSize: "16px",
            fontWeight: 600,
            color: "var(--color-text-primary)",
            margin: "0 0 8px 0",
          }}
        >
          No resume yet
        </h3>
        <p
          style={{
            color: "var(--color-text-tertiary)",
            fontSize: "14px",
            maxWidth: "460px",
            margin: "0 auto 20px auto",
            lineHeight: 1.5,
          }}
        >
          There is no resume for me to read yet. Upload one (PDF or DOCX)
          and I&apos;ll read it like any other; nothing is sent to the candidate.
        </p>

        <div style={{ marginBottom: "20px" }}>
          <ResumeUploadButton applicationId={applicationId} prominent onUploaded={loadResume} />
        </div>

        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "8px",
            background: "var(--color-surface-muted)",
            border: "1px solid var(--color-border-subtle)",
            padding: "6px 14px",
            borderRadius: "9999px",
            fontSize: "13px",
            color: "var(--color-text-secondary)",
          }}
        >
          <span>Candidate: {candidateName || "Candidate"}</span>
          <span>•</span>
          {brandForSource(source) ? (
            <BrandLabel brand={brandForSource(source)!}>{displaySource(source)}</BrandLabel>
          ) : (
            <span>{displaySource(source)}</span>
          )}
        </div>
      </div>
    );
  }

  const isPdf = metadata.preview_type === "pdf";
  const isDocx = metadata.preview_type === "docx";
  const isOldWord = metadata.mime_type === "application/msword" || /\.doc$/i.test(metadata.filename ?? "");
  // S2: a self-reported profile (no resume was attached), shown as written.
  const isText = metadata.preview_type === "text" && typeof metadata.text_content === "string";
  const isFallback =
    metadata.preview_type === "unsupported" ||
    metadata.preview_type === "missing_file" ||
    (!isPdf && !isDocx && !isText);

  return (
    <div
      className="resume-viewer-root"
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        minHeight: "720px",
        background: "var(--color-surface-muted)",
        border: "1px solid var(--color-border)",
        borderRadius: "var(--radius-lg)",
        overflow: "hidden",
      }}
    >
      {/* ── TOOLBAR ────────────────────────────────────────────── */}
      <div
        className="resume-viewer-toolbar"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: "12px",
          padding: "12px 16px",
          background: "var(--color-surface)",
          borderBottom: "1px solid var(--color-border-subtle)",
          position: "sticky",
          top: 0,
          zIndex: 10,
        }}
      >
        {/* Left: File metadata info */}
        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          <div
            style={{
              width: "36px",
              height: "36px",
              borderRadius: "var(--radius-lg)",
              background: "var(--paper-2)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--color-text-secondary)",
            }}
          >
            <FileText size={20} />
          </div>

          <div>
            <div
              style={{
                fontSize: "15px",
                fontWeight: 500,
                color: "var(--color-text-primary)",
                lineHeight: 1.2,
                display: "flex",
                alignItems: "center",
                gap: "8px",
              }}
            >
              <span>{metadata.filename || "Resume"}</span>
            </div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "8px",
                fontSize: "12px",
                color: "var(--color-text-tertiary)",
                marginTop: "2px",
              }}
            >
              <span
                style={{
                  fontWeight: 500,
                  fontSize: "12px",
                  letterSpacing: "0",
                  padding: "1px 6px",
                  borderRadius: "var(--radius-md)",
                  background: "var(--paper-2)",
                  color: "var(--color-text-secondary)",
                }}
              >
                {isPdf ? "PDF" : isDocx ? "DOCX" : isText ? "Self-reported profile" : isOldWord ? "Older Word file" : "File"}
              </span>
              {metadata.file_size && (
                <>
                  <span>•</span>
                  <span>{formatFileSize(metadata.file_size)}</span>
                </>
              )}
              {source && (
                <>
                  <span>•</span>
                  {brandForSource(source) ? (
            <BrandLabel brand={brandForSource(source)!}>{displaySource(source)}</BrandLabel>
          ) : (
            <span>{displaySource(source)}</span>
          )}
                </>
              )}
            </div>
          </div>
        </div>

        {/* Right: Actions */}
        <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          {/* Collapsible Twin Parsed Summary cross-reference toggle */}
          {parsedSummary && (
            <button
              type="button"
              onClick={() => setShowSummaryDrawer(!showSummaryDrawer)}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                padding: "0 12px",
                minHeight: "32px",
                fontSize: "14px",
                fontWeight: 500,
                borderRadius: "var(--radius-md)",
                background: showSummaryDrawer ? "var(--color-accent-subtle)" : "var(--color-surface-muted)",
                color: showSummaryDrawer ? "var(--color-text-primary)" : "var(--color-text-secondary)",
                border: "1px solid",
                borderColor: showSummaryDrawer ? "var(--color-accent-border)" : "var(--color-border-subtle)",
                cursor: "pointer",
                              }}
              title="Show my summary alongside"
            >
              <Sparkles size={14} className="twin-icon" aria-hidden="true" />
              <span>Twin's summary</span>
              {showSummaryDrawer ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          )}

          {/* Zoom controls for DOCX / PDF */}
          {(isPdf || isDocx) && (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                background: "var(--color-surface-sunken)",
                borderRadius: "var(--radius-md)",
                padding: "2px",
                border: "1px solid var(--color-border-subtle)",
              }}
            >
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(50, z - 15))}
                aria-label="Zoom out"
                className="rv-zoom-btn"
                disabled={zoom <= 50}
                style={{
                  background: "transparent",
                  border: "none",
                  padding: "4px 8px",
                  borderRadius: "var(--radius-md)",
                  cursor: zoom <= 50 ? "not-allowed" : "pointer",
                  color: zoom <= 50 ? "var(--color-text-disabled)" : "var(--color-text-secondary)",
                  display: "flex",
                  alignItems: "center",
                }}
                title="Zoom out"
              >
                <ZoomOut size={15} />
              </button>
              <span
                style={{
                  fontSize: "12px",
                  fontWeight: 500,
                  minWidth: "42px",
                  textAlign: "center",
                  color: "var(--color-text-secondary)",
                }}
              >
                {zoom}%
              </span>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(175, z + 15))}
                aria-label="Zoom in"
                className="rv-zoom-btn"
                disabled={zoom >= 175}
                style={{
                  background: "transparent",
                  border: "none",
                  padding: "4px 8px",
                  borderRadius: "var(--radius-md)",
                  cursor: zoom >= 175 ? "not-allowed" : "pointer",
                  color: zoom >= 175 ? "var(--color-text-disabled)" : "var(--color-text-secondary)",
                  display: "flex",
                  alignItems: "center",
                }}
                title="Zoom in"
              >
                <ZoomIn size={15} />
              </button>
              {zoom !== 100 && (
                <button
                  type="button"
                  onClick={() => setZoom(100)}
                  aria-label="Reset zoom to 100%"
                  className="rv-zoom-btn"
                  style={{
                    background: "transparent",
                    border: "none",
                    padding: "4px 6px",
                    borderRadius: "var(--radius-md)",
                    cursor: "pointer",
                    color: "var(--color-text-tertiary)",
                    display: "flex",
                    alignItems: "center",
                  }}
                  title="Reset zoom"
                >
                  <RotateCcw size={13} />
                </button>
              )}
            </div>
          )}

          {/* Open Original in New Window */}
          {isPdf && (
            <button
              type="button"
              onClick={handleOpenInNewTab}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                padding: "0 12px",
                minHeight: "32px",
                fontSize: "14px",
                fontWeight: 500,
                borderRadius: "var(--radius-md)",
                background: "var(--color-surface)",
                color: "var(--color-text-secondary)",
                border: "1px solid var(--color-border)",
                cursor: "pointer",
              }}
              title="Open document in a separate browser tab"
            >
              <ExternalLink size={14} />
              <span>Open</span>
            </button>
          )}

          <ResumeUploadButton applicationId={applicationId} label="Upload a newer resume" onUploaded={loadResume} />

          {/* Download Original File */}
          <button
            type="button"
            onClick={handleDownload}
            disabled={downloading}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "6px 14px",
              fontSize: "13px",
              fontWeight: 500,
              borderRadius: "var(--radius-md)",
              background: "var(--color-surface)",
              color: "var(--color-text-primary)",
              border: "1px solid var(--color-border)",
              cursor: downloading ? "wait" : "pointer",
            }}
            title="Download original uploaded file"
          >
            {downloading ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Download size={14} />
            )}
            <span>Download</span>
          </button>
        </div>
      </div>

      {/* ── OPTIONAL PARSED SUMMARY BANNER (Keeps summary available in context) ── */}
      {showSummaryDrawer && parsedSummary && (
        <div
          style={{
            background: "var(--color-success-subtle)",
            borderBottom: "1px solid var(--color-success-border)",
            padding: "16px 24px",
            animation: "fadeIn 0.2s ease-out",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "8px",
              fontSize: "12px",
              fontWeight: 600,
              color: "var(--color-success)",
              letterSpacing: "0",
              marginBottom: "4px",
            }}
          >
            <Sparkles size={14} color="var(--color-success)" />
            <span>My summary of this resume</span>
          </div>
          <p
            style={{
              margin: 0,
              color: "var(--color-success)",
              fontSize: "14px",
              lineHeight: 1.5,
              maxWidth: "1000px",
            }}
          >
            {parsedSummary}
          </p>
        </div>
      )}

      {/* ── VIEWER BODY ────────────────────────────────────────── */}
      <div
        className="resume-viewer-body"
        role="group"
        tabIndex={0}
        aria-label="Resume"
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          position: "relative",
          overflowY: "auto",
        }}
      >
        {/* PDF VIEW */}
        {isPdf && pdfBlobUrl && (
          <div
            style={{
              flex: 1,
              width: "100%",
              height: "calc(100vh - 220px)",
              minHeight: "680px",
              position: "relative",
            }}
          >
            {/* Filled edge to edge: a percentage height never reached it, so only a strip showed. */}
            <object
              key={zoom}
              aria-label="Resume, original file"
              data={`${pdfBlobUrl}#toolbar=0&navpanes=0&zoom=${zoom}`}
              type="application/pdf"
              width="100%"
              height="100%"
              style={{
                position: "absolute",
                inset: 0,
                display: "block",
                border: "none",
                width: "100%",
                height: "100%",
              }}
            >
              <iframe
                src={`${pdfBlobUrl}#toolbar=1&navpanes=1&scrollbar=1&zoom=${zoom}`}
                width="100%"
                height="100%"
                style={{
                  border: "none",
                  display: "block",
                  width: "100%",
                  height: "100%",
                }}
                title="Candidate's resume"
              />
            </object>
          </div>
        )}

        {/* DOCX VIEW */}
        {isDocx && metadata.docx_html && (
          <div
            style={{
              padding: "36px 20px 80px 20px",
              display: "flex",
              justifyContent: "center",
              alignItems: "flex-start",
              minHeight: "100%",
              background: "var(--color-surface-sunken)",
            }}
          >
            <div
              className="docx-page-sheet cw-resume-sheet"
              style={{
                width: "100%",
                maxWidth: "840px",
                background: "var(--color-surface)",
                borderRadius: "var(--radius-lg)",
                border: "1px solid var(--color-border-subtle)",
                boxShadow: "var(--shadow-lg)",
                padding: "52px 64px",
                transform: zoom !== 100 ? `scale(${zoom / 100})` : undefined,
                transformOrigin: "top center",
                transition: "transform 0.15s ease-out",
              }}
              dangerouslySetInnerHTML={{ __html: metadata.docx_html }}
            />
          </div>
        )}

        {isText && (
          <div style={{ padding: "36px 20px 80px 20px", display: "flex", justifyContent: "center", background: "var(--color-surface-sunken)" }}>
            <div
              className="cw-resume-sheet"
              style={{
                width: "100%",
                maxWidth: "840px",
                background: "var(--color-surface)",
                borderRadius: "var(--radius-lg)",
                border: "1px solid var(--color-border-subtle)",
                padding: "40px 48px",
              }}
            >
              <p style={{ margin: "0 0 16px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
                No resume was attached. This is the profile as imported: the candidate&apos;s own description, which
                I read in place of a resume.
              </p>
              <pre style={{ whiteSpace: "pre-wrap", fontFamily: "var(--font-sans)", fontSize: "14px", lineHeight: 1.6, margin: 0 }}>
                {metadata.text_content}
              </pre>
            </div>
          </div>
        )}

        {/* FALLBACK / UNSUPPORTED FORMAT VIEW */}
        {isFallback && (
          <div
            style={{
              maxWidth: "680px",
              margin: "64px auto",
              padding: "40px",
              background: "var(--color-surface)",
              borderRadius: "var(--radius-lg)",
              border: "1px solid var(--color-border-subtle)",
              boxShadow: "var(--shadow-sm)",
              textAlign: "center",
            }}
          >
            <div
              style={{
                width: "60px",
                height: "60px",
                borderRadius: "var(--radius-lg)",
                background: "var(--color-surface-sunken)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                margin: "0 auto 20px auto",
                color: "var(--color-text-secondary)",
              }}
            >
              <FileText size={32} />
            </div>

            <h3
              style={{
                fontSize: "16px",
                fontWeight: 600,
                color: "var(--color-text-primary)",
                margin: "0 0 8px 0",
              }}
            >
              {metadata.filename || "Candidate's resume"}
            </h3>

            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: "8px",
                marginBottom: "18px",
              }}
            >
              <span
                style={{
                  fontSize: "12px",
                  fontWeight: 500,
                  padding: "2px 8px",
                  borderRadius: "var(--radius-md)",
                  background: "var(--color-border-subtle)",
                  color: "var(--color-text-secondary)",
                }}
              >
                {isOldWord ? "Older Word file" : "Can't be shown here"}
              </span>
              {metadata.file_size && (
                <span style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}>
                  {formatFileSize(metadata.file_size)}
                </span>
              )}
            </div>

            <p
              style={{
                color: "var(--color-text-tertiary)",
                fontSize: "14px",
                lineHeight: 1.6,
                maxWidth: "480px",
                margin: "0 auto 24px auto",
              }}
            >
              {metadata.preview_type === "missing_file"
                ? "The resume file is missing from storage. Upload it again to read it here."
                : isOldWord
                  ? "Older Word (.doc) files can't be previewed here. Download the original to open it in Word."
                  : "I couldn't open this file to show it here. Ask for another copy, or upload one."}
            </p>

            <button
              type="button"
              onClick={handleDownload}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
                padding: "10px 22px",
                fontSize: "14px",
                fontWeight: 500,
                borderRadius: "var(--radius-lg)",
                background: "var(--color-accent)",
                color: "var(--color-accent-foreground)",
                border: "none",
                cursor: "pointer",
                boxShadow: "var(--shadow-sm)",
              }}
            >
              <Download size={16} />
              <span>Download original</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
