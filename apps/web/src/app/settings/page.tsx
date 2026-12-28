"use client";

import { Suspense } from "react";
import AppShell from "@/components/app-shell";
import SettingsView from "@/components/settings/settings-view";
import { Loader2 } from "lucide-react";

export default function SettingsPage() {
  return (
    <AppShell>
      <Suspense
        fallback={
          <div style={{ display: "flex", justifyContent: "center", alignItems: "center", padding: "100px 0" }}>
            <Loader2 size={24} style={{ animation: "spin 1s linear infinite", color: "var(--color-text-tertiary)" }} />
          </div>
        }
      >
        <SettingsView />
      </Suspense>
    </AppShell>
  );
}
