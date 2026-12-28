"use client";

/**
 * Settings → Calendar (D28): each person connects their own Google or
 * Microsoft calendar. Recruiter AI then suggests free times from it when scheduling
 * interviews and adds confirmed interviews to it. It reads busy times only,
 * never the titles or guests of other events.
 */

import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Loader2 } from "lucide-react";
import { BrandLabel, BrandLogo } from "@/components/ui/brand-logo";
import { brandByName } from "@/lib/brands";

/** The calendar providers Recruiter AI connects to, by the API's provider id. */
const CALENDAR_BRAND = { google: "google_calendar", microsoft: "microsoft_outlook" } as const;
import * as api from "@/lib/api";
import { useToast } from "@/components/ui/toast";
import { browserZone, zones } from "@/components/journey/interviews-panel";
import styles from "./settings.module.css";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function WorkingHoursForm({ connection, onSaved }: { connection: api.CalendarConnectionOut; onSaved: (c: api.CalendarConnectionOut) => void }) {
  const { showToast } = useToast();
  const [days, setDays] = useState<number[]>(connection.working_hours.days);
  const [start, setStart] = useState(connection.working_hours.start);
  const [end, setEnd] = useState(connection.working_hours.end);
  const [tz, setTz] = useState(connection.timezone);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const allZones = zones();

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateCalendarConnection({ timezone: tz, working_hours: { days, start, end } });
      onSaved(updated);
      showToast("Working hours saved", "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save working hours.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} aria-label="Working hours" style={{ marginTop: "20px" }}>
      <h3 className={styles.label} style={{ fontSize: "14px" }}>Working hours</h3>
      <p className={styles.labelHint} style={{ marginBottom: "10px" }}>
        Free times are suggested only inside these hours, in this time zone.
      </p>
      <fieldset style={{ border: "none", padding: 0, margin: "0 0 12px", display: "flex", gap: "6px", flexWrap: "wrap" }}>
        <legend className={styles.label}>Days</legend>
        {DAYS.map((d, i) => {
          const on = days.includes(i);
          return (
            <button
              key={d}
              type="button"
              aria-pressed={on}
              className={on ? styles.buttonPrimary : styles.buttonGhost}
              style={{ minWidth: "52px" }}
              onClick={() => setDays((cur) => (on ? cur.filter((x) => x !== i) : [...cur, i].sort()))}
            >
              {d}
            </button>
          );
        })}
      </fieldset>
      <div className={styles.inputRow}>
        <div className={styles.formGroup}>
          <label className={styles.label} htmlFor="wh-start">From</label>
          <input id="wh-start" type="time" className={styles.input} value={start} onChange={(e) => setStart(e.target.value)} required />
        </div>
        <div className={styles.formGroup}>
          <label className={styles.label} htmlFor="wh-end">Until</label>
          <input id="wh-end" type="time" className={styles.input} value={end} onChange={(e) => setEnd(e.target.value)} required />
        </div>
      </div>
      <div className={styles.formGroup}>
        <label className={styles.label} htmlFor="wh-tz">Time zone</label>
        <select id="wh-tz" className={styles.select} value={tz} onChange={(e) => setTz(e.target.value)}>
          {(allZones.includes(tz) ? allZones : [tz, ...allZones]).map((z) => <option key={z} value={z}>{z}</option>)}
        </select>
      </div>
      {error && <div className={`${styles.alert} ${styles.alertError}`} role="alert">{error}</div>}
      <div className={styles.formActions}>
        <button type="submit" className={styles.buttonPrimary} disabled={saving || days.length === 0}>
          {saving ? "Saving…" : "Save working hours"}
        </button>
      </div>
    </form>
  );
}

export default function CalendarSection() {
  const { showToast } = useToast();
  const params = useSearchParams();
  const [status, setStatus] = useState<api.CalendarStatusOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setError(null);
      setStatus(await api.getCalendarStatus());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load your calendar settings.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // The provider sends people back here with the outcome.
  const outcome = params.get("calendar");
  const detail = params.get("detail");

  const connect = async (provider: "google" | "microsoft") => {
    setBusy(true);
    try {
      const { authorize_url } = await api.startCalendarConnect(provider, browserZone());
      window.location.assign(authorize_url);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not start connecting.", "error");
      setBusy(false);
    }
  };

  const disconnect = async () => {
    if (!window.confirm("Disconnect your calendar? Interviews already on it stay there, and Recruiter AI stops adding new ones.")) return;
    setBusy(true);
    try {
      const res = await api.disconnectCalendar();
      showToast(res.message, "success");
      await load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not disconnect.", "error");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className={styles.panel} style={{ textAlign: "center", padding: "48px" }}>
        <Loader2 size={24} style={{ animation: "spin 1s linear infinite" }} />
        <p style={{ marginTop: "12px", color: "var(--color-text-secondary)" }}>Loading calendar settings…</p>
      </div>
    );
  }

  const conn = status?.connection ?? null;
  const connectedMembers = (status?.members ?? []).filter((m) => m.calendar);

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>Calendar</h2>
        <p className={styles.panelDescription}>
          Connect your calendar so Recruiter AI can suggest times you&apos;re free when you schedule an interview, and add
          confirmed interviews to it. Recruiter AI reads only when you&apos;re busy, never what your other meetings are. The
          candidate is never added to your calendar event; they get the time from Recruiter AI.
        </p>
      </div>

      {outcome === "connected" && <div className={`${styles.alert} ${styles.alertInfo}`} role="status">Your calendar is connected.</div>}
      {outcome && outcome !== "connected" && (
        <div className={`${styles.alert} ${styles.alertError}`} role="alert">{detail || "The calendar was not connected."}</div>
      )}
      {error && <div className={`${styles.alert} ${styles.alertError}`} role="alert">{error}</div>}

      {status?.setup_needed ? (
        <div className={`${styles.alert} ${styles.alertInfo}`} role="note">
          Calendar connection isn&apos;t set up for this workspace yet. Your Recruiter AI contact switches it on; until then,
          offer interview times by hand and use the calendar file on each confirmed interview.
        </div>
      ) : conn ? (
        <>
          <div className={styles.infoCard} style={{ display: "flex", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
            {/* The provider's mark, in full colour whatever the state: the badge says whether it works. */}
            <BrandLogo brand={CALENDAR_BRAND[conn.provider]} size={24} />
            <div style={{ flex: 1, minWidth: "200px" }}>
              <div className={styles.infoCardValue}>{conn.provider_label}</div>
              <div className={styles.labelHint}>{conn.account_email}</div>
            </div>
            {conn.status === "active" ? (
              <span className={`${styles.badge} ${styles.badgeSuccess}`}>Connected</span>
            ) : (
              <span className={`${styles.badge} ${styles.badgeWarning}`}>Needs reconnecting</span>
            )}
          </div>
          {conn.status !== "active" && (
            <div className={`${styles.alert} ${styles.alertError}`} role="alert" style={{ marginTop: "12px" }}>
              The connection stopped working{conn.status_detail ? ` (${conn.status_detail})` : ""}. Interviews waiting to
              be added go in as soon as you reconnect.
            </div>
          )}
          <div className={styles.formActions} style={{ justifyContent: "flex-start", gap: "8px", flexWrap: "wrap" }}>
            {conn.status !== "active" && (
              <button type="button" className={styles.buttonPrimary} disabled={busy} onClick={() => void connect(conn.provider)}>
                Reconnect {conn.provider_label}
              </button>
            )}
            <button type="button" className={styles.buttonDanger} disabled={busy} onClick={() => void disconnect()}>
              Disconnect
            </button>
          </div>
          <WorkingHoursForm key={conn.account_email} connection={conn} onSaved={(c) => setStatus((s) => (s ? { ...s, connection: c } : s))} />
        </>
      ) : (
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
          {(status?.providers ?? []).map((p) => (
            <button key={p.id} type="button" className={styles.buttonGhost} disabled={busy} onClick={() => void connect(p.id)}>
              <BrandLabel brand={CALENDAR_BRAND[p.id]}>Connect {p.label}</BrandLabel>
            </button>
          ))}
        </div>
      )}

      {(conn?.provider === "google" || (!conn && status?.providers.some((p) => p.id === "google"))) && (
        <p className={styles.labelHint} style={{ marginTop: "16px" }}>Google Calendar is a trademark of Google LLC.</p>
      )}

      {connectedMembers.length > 0 && (
        <div style={{ marginTop: "28px" }}>
          <h3 className={styles.label} style={{ fontSize: "14px" }}>Your team</h3>
          <p className={styles.labelHint} style={{ marginBottom: "8px" }}>
            Teammates whose free times you can see when scheduling. Each person connects their own calendar.
          </p>
          <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {(status?.members ?? []).map((m) => (
              <li key={m.user_id} style={{ display: "flex", justifyContent: "space-between", gap: "8px", padding: "6px 0", fontSize: "14px", borderBottom: "1px solid var(--color-border-subtle)" }}>
                <span>{m.name}</span>
                <span style={{ color: m.calendar?.status === "active" ? "var(--color-success)" : "var(--color-text-tertiary)" }}>
                  {m.calendar ? (
                    m.calendar.status === "active" ? (
                      brandByName(m.calendar.provider_label) ? (
                        <BrandLabel brand={brandByName(m.calendar.provider_label)!}>{m.calendar.provider_label}</BrandLabel>
                      ) : (
                        m.calendar.provider_label
                      )
                    ) : (
                      "Needs reconnecting"
                    )
                  ) : (
                    "Not connected"
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
