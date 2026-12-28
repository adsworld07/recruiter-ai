"use client";

/**
 * The email exactly as it will arrive, header and footer included (D89). The HTML
 * comes from the server's own renderer, the one the sender uses, so an approval
 * screen can't show one thing while another is sent.
 */

import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";

const box: React.CSSProperties = { border: "1px solid var(--color-border)", borderRadius: "var(--radius-lg)", overflow: "hidden", background: "var(--color-surface)" };
/** Following a link here would leave the approval screen. The frame may not open windows, so this makes links do nothing. */
const STILL = '<base target="_blank">';

export function EmailPreview({ html, subject, previewLine, label = "The email they'll get", maxHeight }: {
  html: string;
  subject: string;
  /** The line an inbox shows beside the subject. */
  previewLine?: string;
  label?: string;
  /** Scrolls beyond this. Otherwise the whole email shows. */
  maxHeight?: string;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState(360);
  const fit = () => {
    const doc = frame.current?.contentDocument;
    if (doc?.body) setHeight(Math.max(120, doc.body.scrollHeight));
  };
  useEffect(() => {
    const el = frame.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    // A narrower panel wraps more lines.
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  return (
    <section aria-label={label} style={box}>
      <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--color-border-subtle)", fontSize: "13px" }}>
        <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>{label}</div>
        <div style={{ fontWeight: 500, overflowWrap: "anywhere", marginTop: "2px" }}>{subject}</div>
        {previewLine && <div style={{ color: "var(--color-text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{previewLine}</div>}
      </div>
      <div style={maxHeight ? { maxHeight, overflowY: "auto" } : undefined}>
        {/* No scripts, forms or windows: recruiter-written words can only be read here. */}
        <iframe
          ref={frame} title={label} sandbox="allow-same-origin" srcDoc={html.replace("<head>", `<head>${STILL}`)}
          onLoad={() => { fit(); void frame.current?.contentDocument?.fonts?.ready.then(fit); }}
          style={{ display: "block", width: "100%", height, border: "none" }}
        />
      </div>
    </section>
  );
}

/** The same, for words still being edited: it follows the typing. If the server can't
 * draw it, `children` (the plain words) stand in, so there is always something to read. */
export function LiveEmailPreview({ draft, label, maxHeight, children }: {
  draft: api.RenderMessageIn;
  label?: string;
  maxHeight?: string;
  children?: React.ReactNode;
}) {
  const [shown, setShown] = useState<api.RenderedEmail | null>(null);
  const [failed, setFailed] = useState(false);
  const first = useRef(true);
  const asked = JSON.stringify(draft);

  useEffect(() => {
    let live = true;
    const draw = async () => {
      first.current = false;
      try {
        const email = await api.renderMessage(JSON.parse(asked) as api.RenderMessageIn);
        if (live) { setShown(email); setFailed(false); }
      } catch (e) {
        // 404: the website is newer than the server (between two releases, or after a rollback). The plain words are enough.
        if (live) { setShown(null); setFailed((e as { status?: number })?.status !== 404); }
      }
    };
    const t = setTimeout(() => void draw(), first.current ? 0 : 400);
    return () => { live = false; clearTimeout(t); };
  }, [asked]);

  if (shown) return <EmailPreview html={shown.html} subject={shown.subject} previewLine={shown.preview_line} label={label} maxHeight={maxHeight} />;
  return (
    <>
      {children}
      {failed && <p style={{ fontSize: "12px", color: "var(--color-text-tertiary)", margin: "6px 0 0" }}>The full preview couldn&apos;t load. The words here are the ones that will be sent.</p>}
    </>
  );
}
