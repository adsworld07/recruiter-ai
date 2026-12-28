"use client";

/** What a client or hiring manager said about this person through their link, and the
 * recruiter's reply. Their answer is an opinion: nothing here decides anything. */

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { btn, inputStyle, when } from "./message-card";

/** The recruiter's own standing decision, and when they made it. */
type Decision = { label: string; at: string | null } | null | undefined;

const SAID = { yes: "said yes", no: "said no", question: "asked" } as const;

function Reply({ said, decision, nextKind, onSaved }: { said: api.ClientReply; decision: Decision; nextKind?: string; onSaved: (next: api.ClientReply) => void }) {
  const unsent = said.reply_state === "failed";
  const [text, setText] = useState(unsent ? said.reply ?? "" : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<api.ClientReply>) => {
    setBusy(true);
    setError(null);
    try { onSaved(await fn()); } catch (err) {
      setError(err instanceof Error ? err.message : "That didn't work. Try again.");
    } finally { setBusy(false); }
  };
  const answered = said.reply && !unsent;
  const decidedSince = decision?.at && said.at && new Date(decision.at) > new Date(said.at) ? decision.label : null;
  return (
    <div style={{ padding: "10px 0", borderTop: "1px solid var(--color-border-subtle)" }}>
      <div style={{ fontSize: "14px" }}>
        <strong style={{ fontWeight: 500 }}>{said.from}</strong> {SAID[said.verdict]}{said.note ? ":" : "."}
        <span style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}> {when(said.at)}</span>
      </div>
      {said.note && <div style={{ fontSize: "14px", marginTop: "2px", overflowWrap: "anywhere" }}>{said.note}</div>}
      {said.verdict === "no" && (
        <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap", marginTop: "8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {said.kept ? "You're going ahead anyway." : decidedSince ? `After this you decided: ${decidedSince}.` : (<>
            Nothing has changed yet. Decide below, or
            <button type="button" style={btn(false)} disabled={busy} onClick={() => void run(() => api.keepAnyway(said.id))}>Go ahead anyway</button>
          </>)}
        </div>
      )}
      {said.verdict === "yes" && (said.kept || nextKind === "client_yes") && (
        <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap", marginTop: "8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {said.kept ? "You kept the interview." : (<>
            The interview is still arranged. Decide below, or
            <button type="button" style={btn(false)} disabled={busy} onClick={() => void run(() => api.keepAnyway(said.id))}>Keep the interview</button>
          </>)}
        </div>
      )}
      {answered && (
        <div style={{ marginTop: "8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          You replied {when(said.replied_at)}: {said.reply}
          {said.reply_state === "uncertain" && <div>The email may not have arrived. They can also see it on their page.</div>}
        </div>
      )}
      {!answered && (
        <form onSubmit={(e) => { e.preventDefault(); void run(() => api.replyToClient(said.id, text.trim())); }} style={{ marginTop: "8px" }}>
          {unsent && <div style={{ fontSize: "13px", color: "var(--color-danger)", marginBottom: "4px" }}>Your reply wasn&apos;t sent. Send it again.</div>}
          <textarea
            aria-label={`Reply to ${said.from}`} rows={2} maxLength={2000} value={text} placeholder={`Write to ${said.from}`} disabled={busy}
            data-approve={said.verdict === "question" || undefined}
            onChange={(e) => setText(e.target.value)} style={{ ...inputStyle, width: "100%", height: "auto" }}
          />
          <button type="submit" style={{ ...btn(said.verdict === "question"), marginTop: "6px" }} disabled={busy || !text.trim()}>Email reply to {said.from}</button>
        </form>
      )}
      {error && <div role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", marginTop: "6px" }}>{error}</div>}
    </div>
  );
}

export function ClientReplies({ applicationId, refresh, decision, nextKind, onChanged }: {
  applicationId: string; refresh: number; decision?: Decision; nextKind?: string; onChanged: () => void;
}) {
  const [said, setSaid] = useState<api.ClientReply[]>([]);
  const load = useCallback(() => api.listClientReplies(applicationId).then(setSaid).catch(() => undefined), [applicationId]);
  useEffect(() => { void load(); }, [load, refresh]);
  if (said.length === 0) return null;
  return (
    <section aria-label="What the client said" style={{ marginBottom: "16px" }}>
      <h3 className="cw-req-title" style={{ margin: "0 0 8px" }}>What the client said</h3>
      {said.map((x) => (
        <Reply key={`${x.id}:${x.at}:${x.reply_state}`} said={x} decision={decision} nextKind={nextKind} onSaved={(next) => { setSaid((all) => all.map((y) => (y.id === next.id ? next : y))); onChanged(); }} />
      ))}
    </section>
  );
}
