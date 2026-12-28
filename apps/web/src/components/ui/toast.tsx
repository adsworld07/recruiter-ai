"use client";

import React, { createContext, useContext, useState, useCallback } from "react";

export interface Toast {
  id: string;
  message: string;
  type?: "success" | "error" | "info";
}

interface ToastContextValue {
  showToast: (message: string, type?: "success" | "error" | "info") => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const showToast = useCallback((message: string, type: "success" | "error" | "info" = "info") => {
    const id = Math.random().toString(36).substring(2, 9);
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  }, []);

  return (
    <ToastContext.Provider value={{ showToast }}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="true"
        style={{
          position: "fixed",
          bottom: "84px",
          right: "24px",
          display: "flex",
          flexDirection: "column",
          gap: "8px",
          zIndex: 9999,
          pointerEvents: "none",
        }}
      >
        {toasts.map((toast) => {
          let bg = "var(--color-surface)";
          let border = "var(--color-border)";
          let text = "var(--color-text-primary)";
          if (toast.type === "success") {
            bg = "var(--color-success-subtle)";
            border = "var(--color-success-border)";
            text = "var(--color-success)";
          } else if (toast.type === "error") {
            bg = "var(--color-danger-subtle)";
            border = "var(--color-danger-border)";
            text = "var(--color-danger)";
          }

          return (
            <div
              key={toast.id}
              role="status"
              style={{
                pointerEvents: "auto",
                background: bg,
                border: `1px solid ${border}`,
                color: text,
                borderRadius: "var(--radius-md, 6px)",
                padding: "10px 16px",
                fontSize: "14px",
                fontWeight: 500,
                boxShadow: "var(--shadow-md)",
                animation: "fadeIn 0.2s ease-out",
                maxWidth: "360px",
                wordBreak: "break-word",
              }}
            >
              {toast.message}
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    return {
      showToast: (msg: string) => {
        // Fallback if rendered outside provider
        console.log("[Toast]", msg);
      },
    };
  }
  return context;
}
