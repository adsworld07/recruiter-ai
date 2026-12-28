"use client";

/**
 * Recruiter control over screening emails (T4, G-04).
 *
 * Nothing reaches a candidate until a recruiter approves the exact question
 * and recipient shown here. The panel also surfaces emails that were approved
 * but not sent, and sends whose delivery could not be confirmed.
 */

import { useCallback, useEffect, useState, useRef } from "react";

/** States that change without recruiter action; the panel refreshes while any is shown. */
const TRANSIENT_STATES: api.ScreeningDeliveryState[] = ["queued", "sending"];
export const SCREENING_REFRESH_MS = 5000;
/** Not with the candidate yet, so the email can still be shown as the one they'll get. */
const UNSENT_STATES: api.ScreeningDeliveryState[] = ["awaiting_approval", "queued", "approved_not_sent", "not_sent"];
import * as api from "@/lib/api";
import { deliveryNote } from "@/lib/delivery-note";
import { EDIT_EMAIL_EVENT } from "./journey/email-line";
import { EmailPreview } from "@/components/email-preview";
import { TwinGlyph } from "@/components/twin-glyph";

const STATE_COPY: Record<api.ScreeningDeliveryState, { label: string; tone: string }> = {
  awaiting_approval: { label: "Waiting for your approval. Nothing has been sent.", tone: "var(--color-warning)" },
  queued: { label: "Approved and queued for sending.", tone: "var(--color-text-secondary)" },
  approved_not_sent: { label: "Approved, not sent yet.", tone: "var(--color-warning)" },
  sending: { label: "Sending…", tone: "var(--color-text-secondary)" },
  unconfirmed: {
    label: "Delivery unconfirmed. It is not known whether the candidate received this email.",
    tone: "var(--color-danger)",
  },
  sent: { label: "Sent to the candidate.", tone: "var(--color-success)" },
  not_sent: { label: "Not sent.", tone: "var(--color-danger)" },
  bounced: { label: "Bounced. It never reached them.", tone: "var(--color-danger)" },
  declined: { label: "Not used. This question was never sent.", tone: "var(--color-text-secondary)" },
  legacy: { label: "Prepared before approvals existed. It will not be sent.", tone: "var(--color-text-secondary)" },
};

function Field({ label, value }: { label: string; value: string | null }) {
  return (
    <div style={{ marginBottom: "10px" }}>
      <div
        style={{
          fontSize: "12px",
          fontWeight: 500,
          letterSpacing: "0",
          color: "var(--color-text-tertiary)",
        }}
      >
        {label}
      </div>
      <div style={{ fontSize: "14px", color: "var(--color-text-primary)", whiteSpace: "pre-wrap" }}>{value || "—"}</div>
    </div>
  );
}

const buttonStyle = (primary: boolean): React.CSSProperties => ({
  padding: "8px 14px",
  borderRadius: "var(--radius-md)",
  fontSize: "13px",
  fontWeight: 500,
  cursor: "pointer",
  border: primary ? "1px solid var(--color-accent)" : "1px solid var(--color-border)",
  background: primary ? "var(--color-accent)" : "var(--color-surface)",
  color: primary ? "var(--color-accent-foreground)" : "var(--color-text-primary)",
});

export function ScreeningApprovalPanel({ applicationId, onChanged, refreshKey = 0 }: {
  applicationId: string;
  /** An approval, a refusal or a delivery changed what is next for them. */
  onChanged?: () => void;
  /** Changes when something elsewhere in the panel changed these emails (e.g. a corrected address). */
  refreshKey?: number;
}) {
  const [items, setItems] = useState<api.ScreeningCommunicationOut[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await api.listScreeningCommunications(applicationId));
    } catch {
      setItems([]);
    }
  }, [applicationId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const hasTransient = items.some((i) => TRANSIENT_STATES.includes(i.delivery_state));
  useEffect(() => {
    if (!hasTransient) return;
    // From here the card says where the email is; "Approved and queued" would outlive the answer.
    const timer = setInterval(() => void load().then(() => setMessage(null)), SCREENING_REFRESH_MS);
    return () => clearInterval(timer);
  }, [hasTransient, load]);

  const states = items.map((i) => `${i.communication_id}:${i.delivery_state}`).join();
  const seen = useRef("");
  const notify = useRef(onChanged);
  useEffect(() => { notify.current = onChanged; }, [onChanged]);
  useEffect(() => {
    if (!states) return;
    const before = seen.current;
    seen.current = states;
    if (before && before !== states) notify.current?.();
  }, [states]);

  const act = async (id: string, action: () => Promise<api.ScreeningActionOut>) => {
    setBusy(id);
    setMessage(null);
    try {
      const result = await action();
      setMessage(result.message);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "The action failed.");
    } finally {
      setBusy(null);
      await load();
    }
  };

  if (items.length === 0) return null;

  return (
    <section aria-label="Screening questions" style={{ marginBottom: "32px" }}>
      {items.map((item) => {
        const copy = STATE_COPY[item.delivery_state] ?? STATE_COPY.legacy;
        const disabled = busy === item.communication_id;
        return (
          <div
            key={item.communication_id}
            data-testid="screening-approval"
            style={{
              border: "1px solid var(--color-border-subtle)",
              borderRadius: "var(--radius-lg)",
              padding: "16px 20px",
              marginBottom: "16px",
              background: "var(--color-surface)",
            }}
          >
            <div style={{ fontSize: "15px", fontWeight: 500, color: "var(--color-text-primary)", marginBottom: "4px" }}>
              Screening question
            </div>
            <div style={{ fontSize: "13px", color: copy.tone, marginBottom: "14px" }}>{copy.label}</div>
            {item.delivery_state === "awaiting_approval" && (
              <p className="twin-line twin-did" style={{ fontSize: "14px", margin: "0 0 12px" }}>
                <TwinGlyph />
                <span>I drafted one question that checks {item.requirement_name ? `“${item.requirement_name}”` : "a must-have I couldn't confirm"}. Approve it and I&apos;ll send it to {item.approved_recipient_email ?? item.recipient_email ?? "the candidate"}.</span>
              </p>
            )}

            <Field
              label="Sends to"
              value={item.approved_recipient_email ?? item.recipient_email}
            />
            {item.email_html && item.email_subject && UNSENT_STATES.includes(item.delivery_state) ? (
              <div style={{ marginBottom: "14px" }}>
                <EmailPreview html={item.email_html} subject={item.email_subject} />
              </div>
            ) : (
              <>
                {item.email_subject && <Field label="Subject" value={item.email_subject} />}
                {item.email_body && <Field label="Email" value={item.email_body} />}
              </>
            )}
            <Field label="Question on the page the link opens" value={item.question} />
            <Field label="Checks" value={item.requirement_name} />
            <Field label="Why ask" value={item.reason} />
            {deliveryNote(item.error_detail) && <Field label="Details" value={deliveryNote(item.error_detail)!} />}

            <div style={{ display: "flex", gap: "8px", marginTop: "12px", flexWrap: "wrap" }}>
              {item.delivery_state === "awaiting_approval" && (
                <>
                  <button
                    type="button"
                    data-approve
                    style={buttonStyle(true)}
                    disabled={disabled || !item.recipient_email || !item.question_id}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.approveScreeningCommunication(applicationId, item.communication_id, {
                          recipient_email: item.recipient_email ?? "",
                          question_id: item.question_id ?? "",
                        }),
                      )
                    }
                  >
                    Approve and send to {item.recipient_email ?? "the candidate"}
                  </button>
                  <button
                    type="button"
                    style={buttonStyle(false)}
                    disabled={disabled}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.declineScreeningCommunication(applicationId, item.communication_id),
                      )
                    }
                  >
                    Don&apos;t send
                  </button>
                </>
              )}
              {item.delivery_state === "bounced" && (
                // Sending again would bounce again: the address is what to fix. Saving it brings
                // the question back here for approval to the new address.
                <button type="button" style={buttonStyle(true)} onClick={() => window.dispatchEvent(new Event(EDIT_EMAIL_EVENT))}>
                  Change their email
                </button>
              )}
              {(item.delivery_state === "approved_not_sent" || item.delivery_state === "not_sent") && (
                <>
                  <button
                    type="button"
                    style={buttonStyle(true)}
                    disabled={disabled}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.retryScreeningCommunication(applicationId, item.communication_id),
                      )
                    }
                  >
                    Retry sending
                  </button>
                  <button
                    type="button"
                    style={buttonStyle(false)}
                    disabled={disabled}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.declineScreeningCommunication(applicationId, item.communication_id),
                      )
                    }
                  >
                    Don&apos;t send
                  </button>
                </>
              )}
              {item.delivery_state === "unconfirmed" && (
                <>
                  <button
                    type="button"
                    style={buttonStyle(false)}
                    disabled={disabled}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.confirmScreeningDelivery(applicationId, item.communication_id, "sent"),
                      )
                    }
                  >
                    It was delivered
                  </button>
                  <button
                    type="button"
                    style={buttonStyle(false)}
                    disabled={disabled}
                    onClick={() =>
                      act(item.communication_id, () =>
                        api.confirmScreeningDelivery(applicationId, item.communication_id, "not_sent"),
                      )
                    }
                  >
                    It was not delivered
                  </button>
                </>
              )}
            </div>
          </div>
        );
      })}
      {message && (
        <div role="status" style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {message}
        </div>
      )}
    </section>
  );
}
