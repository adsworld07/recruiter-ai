"use client";

import { Suspense } from "react";
import AppShell from "@/components/app-shell";
import AdminView from "@/components/admin/admin-view";
import { LoadingState } from "@/components/ui/state";
import { AdminGate } from "./admin-gate";

export default function AdminPage() {
  return (
    <AppShell>
      <AdminGate>
        <Suspense fallback={<LoadingState text="Loading…" />}>
          <AdminView />
        </Suspense>
      </AdminGate>
    </AppShell>
  );
}
