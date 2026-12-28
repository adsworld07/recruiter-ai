"use client";

import React, { useState, useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";

function AutoTextArea({
  value,
  onInput,
  style,
  ...props
}: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const ref = useRef<HTMLTextAreaElement>(null);
  
  useEffect(() => {
    if (ref.current) {
      ref.current.style.height = "auto";
      if (value && String(value).trim()) {
        ref.current.style.height = `${Math.min(ref.current.scrollHeight, 160)}px`;
      }
    }
  }, [value]);

  return (
    <textarea 
      {...props}
      value={value}
      ref={ref}
      style={{ ...style }}
      onInput={(e) => {
        const target = e.target as HTMLTextAreaElement;
        target.style.height = "auto";
        if (target.value && target.value.trim()) {
          target.style.height = `${Math.min(target.scrollHeight, 160)}px`;
        }
        if (onInput) onInput(e);
      }}
    />
  );
}

export interface CompactRequirementCardProps {
  req: {
    id: string;
    stable_id: string;
    name: string;
    description: string;
    importance: string;
    [key: string]: any;
  };
  isEditing: boolean;
  onEdit: () => void;
  onCancel: () => void;
  onSave: (updated: any) => void;
  onRemove: () => void;
  onChangeImportance: () => void;
}

export function CompactRequirementCard({
  req,
  isEditing,
  onEdit,
  onCancel,
  onSave,
  onRemove,
  onChangeImportance
}: CompactRequirementCardProps) {
  const [draft, setDraft] = useState<any>(req);
  const [showDiscardConfirm, setShowDiscardConfirm] = useState(false);

  useEffect(() => {
    if (!isEditing) {
      setDraft(req);
      setShowDiscardConfirm(false);
    }
  }, [req, isEditing]);

  const isDirty = draft.name !== req.name || draft.description !== req.description;

  const handleCancel = () => {
    if (isDirty) {
      setShowDiscardConfirm(true);
    } else {
      onCancel();
    }
  };

  const handleSave = () => {
    setShowDiscardConfirm(false);
    onSave(draft);
  };

  if (isEditing) {
    return (
      <div 
        data-testid="compact-requirement-card-editor"
        style={{ 
          padding: "16px", 
          background: "var(--color-surface)", 
          border: "1px solid var(--color-border-focus)", 
          borderRadius: "var(--radius-md, 6px)", 
          boxShadow: "0 0 0 1px var(--color-border-focus)", 
          marginBottom: "12px" 
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            handleCancel();
          }
        }}
      >
        <input 
          data-testid="requirement-name-input"
          value={draft.name}
          autoFocus
          onChange={e => setDraft((p: any) => ({ ...p, name: e.target.value }))}
          onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSave();
            }
          }}
          style={{ 
            width: "100%", 
            padding: "8px", 
            border: "none", 
            borderBottom: "1px solid var(--color-border-subtle)", 
            fontSize: "15px", 
            fontWeight: 500, 
            outline: "none", 
            marginBottom: "8px", 
            color: "var(--color-text-primary)" 
          }}
          placeholder="What they need, e.g. Python"
          aria-label="Requirement"
        />
        <AutoTextArea 
          data-testid="requirement-description-input"
          value={draft.description}
          onChange={e => setDraft((p: any) => ({ ...p, description: e.target.value }))}
          onKeyDown={e => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              handleSave();
            }
          }}
          style={{ 
            width: "100%", 
            padding: "8px", 
            border: "none", 
            resize: "none", 
            overflow: "hidden", 
            lineHeight: 1.5, 
            fontSize: "14px", 
            outline: "none", 
            color: "var(--color-text-secondary)" 
          }}
          placeholder="What it means in a sentence, e.g. Has built and run services in Python"
          aria-label="What it means"
        />

        {showDiscardConfirm ? (
          <div data-testid="discard-confirm-banner" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "12px", padding: "8px 12px", background: "var(--color-warning-subtle)", borderRadius: "var(--radius-md)", border: "1px solid var(--color-warning-border)" }}>
            <span style={{ fontSize: "13px", color: "var(--color-warning)", fontWeight: 500 }}>Unsaved changes. Discard?</span>
            <div style={{ display: "flex", gap: "8px" }}>
              <Button data-testid="keep-editing-btn" variant="ghost" size="small" onClick={() => setShowDiscardConfirm(false)}>Keep editing</Button>
              <Button 
                data-testid="confirm-discard-btn"
                size="small" 
                style={{ background: "var(--color-danger)", color: "var(--white)", borderColor: "var(--color-danger)" }}
                onClick={() => {
                  setDraft(req);
                  setShowDiscardConfirm(false);
                  onCancel();
                }}
              >
                Discard
              </Button>
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "12px" }}>
            <span style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>
              Press Enter or Cmd+Enter to save · Esc to cancel
            </span>
            <div style={{ display: "flex", gap: "8px" }}>
              <Button data-testid="cancel-edit-btn" variant="ghost" size="small" onClick={handleCancel}>Cancel</Button>
              <Button data-testid="save-edit-btn" size="small" onClick={handleSave}>Save</Button>
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div 
      tabIndex={0}
      data-testid="compact-requirement-card-view"
      onKeyDown={(e) => {
        if (!isEditing && (e.key === "Enter" || e.key === "e")) {
          e.preventDefault();
          onEdit();
        }
      }}
      className="requirement-card-row"
    >
      <div className="requirement-name">{req.name || "Untitled requirement"}</div>
      <div className="requirement-actions">
        <button 
          onClick={onEdit} 
          aria-label={`Edit ${req.name}`}
          style={{ minHeight: "36px" }}
        >
          Edit
        </button>
        <button 
          onClick={onChangeImportance} 
          aria-label={`Move ${req.name} to ${req.importance === "must_have" ? "nice-to-haves" : "must-haves"}`}
          style={{ minHeight: "36px" }}
        >
          {req.importance === "must_have" ? "Make nice-to-have" : "Make must-have"}
        </button>
        <button 
          onClick={onRemove} 
          aria-label={`Remove ${req.name}`}
          style={{ minHeight: "36px" }}
        >
          Remove
        </button>
      </div>
      <div className="requirement-text">{req.description}</div>
    </div>
  );
}

