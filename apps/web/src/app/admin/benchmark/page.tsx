"use client";

import AppShell from "@/components/app-shell";
import BenchmarkView from "@/components/admin/benchmark-view";
import { AdminGate } from "../admin-gate";

/** D65: the Hire Benchmark Lab. Recruiter AI staff only; reached from the admin page, never from recruiter navigation. */
export default function AdminBenchmarkPage() {
  return (
    <AppShell>
      <AdminGate>
        <BenchmarkView />
      </AdminGate>
    </AppShell>
  );
}
