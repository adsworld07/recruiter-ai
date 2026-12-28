"use client";

/**
 * The role's function (J2 closed list). The Twin compares every candidate's
 * background with it, so a role without one can never recommend anyone. The
 * Twin proposes it while reading the role; the recruiter can always correct it,
 * and must decide it before publishing if the Twin could not.
 */

import { useId, useState } from "react";
import * as api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";

const NO_SINGLE_FUNCTION = "__none__";

export function RoleFunctionPicker({
  goal,
  onSaved,
  tone = "neutral",
  compact = false,
}: {
  goal: api.HiringGoalOut;
  onSaved: (goal: api.HiringGoalOut) => void;
  /** "attention" when a decision is required before anything else can happen. */
  tone?: "neutral" | "attention";
  compact?: boolean;
}) {
  const role = goal.role;
  const options = role?.function_options ?? [];
  const decided = !!role?.function_decided;
  const current = role?.function_label ?? (decided ? NO_SINGLE_FUNCTION : "");
  const [value, setValue] = useState<string>(current);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selectId = useId();
  const hintId = useId();

  if (!role) return null;

  const dirty = value !== current && value !== "";
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.setRoleFunction(goal.id, value === NO_SINGLE_FUNCTION ? null : value);
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the role's function.");
    } finally {
      setSaving(false);
    }
  };

  const who =
    role.function_set_by === "recruiter"
      ? "You set this."
      : role.function_label
        ? `I read this from your description${role.function_confidence === "uncertain" ? ", but I'm not sure" : ""}. Change it if it's wrong.`
        : "I couldn't tell from your description.";

  if (compact && tone !== "attention") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
        <label htmlFor={selectId} className="sr-only">
          What kind of work is this role?
        </label>
        <Select
          id={selectId}
          aria-describedby={hintId}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          disabled={saving}
          style={{ width: "100%" }}
        >
          <option value="" disabled>
            Choose a function…
          </option>
          {options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
          <option value={NO_SINGLE_FUNCTION}>No single function (I&apos;ll judge backgrounds myself)</option>
        </Select>
        <p id={hintId} style={{ margin: 0, fontSize: "13px", color: "var(--color-text-tertiary)", lineHeight: 1.5 }}>
          {decided ? who : "Choose one before publishing."} A different background never rules anyone out.
        </p>
        {dirty && (
          <div>
            <Button type="button" size="small" onClick={save} disabled={saving}>
              {saving ? "Saving…" : "Save"}
            </Button>
          </div>
        )}
        {error && (
          <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-danger)" }}>
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div
      role={tone === "attention" ? "alert" : undefined}
      style={{
        border: `1px solid ${tone === "attention" ? "var(--color-warning-border)" : "var(--color-border)"}`,
        background: tone === "attention" ? "var(--color-warning-subtle)" : "var(--color-surface)",
        borderRadius: "var(--radius-lg)",
        padding: compact ? "10px 12px" : "14px 16px",
        display: "flex",
        flexDirection: "column",
        gap: "8px",
      }}
    >
      <label htmlFor={selectId} style={{ fontWeight: 500, fontSize: "14px", color: "var(--color-text-primary)" }}>
        What kind of work is this role?
      </label>
      <p id={hintId} style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
        {decided ? who : "Choose one before publishing."} I compare each candidate&apos;s background with it. A
        different background never rules anyone out; it sends them to you to decide.
      </p>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
        <Select
          id={selectId}
          aria-describedby={hintId}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          disabled={saving}
          style={{ minWidth: "240px", flex: "1 1 240px", maxWidth: "360px" }}
        >
          <option value="" disabled>
            Choose a function…
          </option>
          {options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
          <option value={NO_SINGLE_FUNCTION}>No single function (I&apos;ll judge backgrounds myself)</option>
        </Select>
        {(dirty || !decided) && (
          <Button type="button" size="small" onClick={save} disabled={!dirty || saving}>
            {saving ? "Saving…" : "Save"}
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-danger)" }}>
          {error}
        </p>
      )}
    </div>
  );
}
