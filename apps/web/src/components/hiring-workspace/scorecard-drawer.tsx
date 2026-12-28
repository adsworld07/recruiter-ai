"use client";

import * as api from "@/lib/api";
import { useState } from "react";
import { RoleFunctionPicker } from "@/components/role-function-picker";
import { CriteriaEditor } from "./criteria-editor";

interface ScorecardDrawerProps {
  goal: api.HiringGoalOut;
  isOpen: boolean;
  /** Called after the recruiter changes the role's function. */
  onGoalUpdated?: (goal: api.HiringGoalOut) => void;
}

export function ScorecardDrawer({ goal, isOpen, onGoalUpdated }: ScorecardDrawerProps) {
  const [editing, setEditing] = useState(false);
  if (!isOpen) return null;
  const canEdit = goal.status === "published" && Boolean(onGoalUpdated);
  if (editing && canEdit) {
    return (
      <CriteriaEditor
        goal={goal}
        onCancel={() => setEditing(false)}
        onSaved={(updated) => {
          setEditing(false);
          onGoalUpdated?.(updated);
        }}
      />
    );
  }

  const mustHaves = (goal.requirements || []).filter(
    (r) => r.importance === "must_have"
  );
  const niceToHaves = (goal.requirements || []).filter(
    (r) => r.importance !== "must_have"
  );

  return (
    <div className="hw-scorecard-drawer" role="region" aria-label="Role scorecard requirements">
      <div>
        <div className="hw-scorecard-col-title">Function</div>
        {!(goal.role && onGoalUpdated && goal.status === "published") && (
          <div style={{ fontWeight: 500, fontSize: "14px", color: "var(--color-text-primary)" }}>
            {goal.role?.function_label || (goal.role?.function_decided ? "No single function" : "Not set")}
          </div>
        )}
        {goal.role?.seniority && (
          <div style={{ fontSize: "12px", color: "var(--color-text-secondary)", marginTop: "4px" }}>
            Seniority: {goal.role.seniority}
          </div>
        )}
        {goal.role && onGoalUpdated && goal.status === "published" && (
          <div>
            <RoleFunctionPicker goal={goal} compact onSaved={onGoalUpdated} />
          </div>
        )}
      </div>

      <div>
        <div className="hw-scorecard-col-title">
          Must-haves · {mustHaves.length}
        </div>
        {mustHaves.length === 0 ? (
          <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", }}>
            None for this role
          </div>
        ) : (
          <ul className="hw-scorecard-list">
            {mustHaves.map((r) => (
              <li key={r.id}>
                <span style={{ color: "var(--color-text-tertiary)" }}>•</span>
                <span>{r.name}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <div className="hw-scorecard-col-title">
          Nice-to-haves · {niceToHaves.length}
        </div>
        {niceToHaves.length === 0 ? (
          <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", }}>
            None for this role
          </div>
        ) : (
          <ul className="hw-scorecard-list">
            {niceToHaves.map((r) => (
              <li key={r.id}>
                <span style={{ color: "var(--color-text-tertiary)" }}>•</span>
                <span>{r.name}</span>
              </li>
            ))}
          </ul>
        )}
        {canEdit && (
          <button type="button" className="hw-btn-secondary" style={{ marginTop: "14px" }} onClick={() => setEditing(true)}>
            Edit requirements
          </button>
        )}
      </div>
    </div>
  );
}
