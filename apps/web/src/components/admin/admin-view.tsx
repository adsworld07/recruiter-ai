"use client";

import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, Building2, Gauge, KeyRound, LayoutDashboard, LifeBuoy, TrendingUp, UserSearch } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { platform } from "@/lib/platform-api";
import AccessSection from "./access-section";
import GrowthSection from "./growth-section";
import IssuesSection from "./issues-section";
import OperationsSection from "./operations-section";
import OverviewSection from "./overview-section";
import PeopleSection from "./people-section";
import QualitySection from "./quality-section";
import WorkspacesSection from "./workspaces-section";
import styles from "./admin.module.css";

export type AdminTab = "overview" | "growth" | "workspaces" | "people" | "issues" | "quality" | "operations" | "access";

const TABS: { id: AdminTab; label: string; icon: typeof Activity }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "growth", label: "Growth", icon: TrendingUp },
  { id: "workspaces", label: "Workspaces", icon: Building2 },
  { id: "people", label: "People", icon: UserSearch },
  { id: "issues", label: "Reports", icon: LifeBuoy },
  { id: "quality", label: "Quality", icon: Gauge },
  { id: "operations", label: "Operations", icon: Activity },
  { id: "access", label: "Access & audit", icon: KeyRound },
];

/** The staff dashboard: every workspace at a glance, and the controls to run the service. */
export default function AdminView() {
  const { user } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const isOwner = user?.platform_role === "owner";
  const tabs = TABS;
  const requested = params.get("tab") as AdminTab | null;
  const active: AdminTab = tabs.some((t) => t.id === requested) ? (requested as AdminTab) : "overview";
  const [openReports, setOpenReports] = useState<number | null>(null);

  const refreshCount = () => {
    platform.issues("unresolved").then((r) => setOpenReports(r.counts.open + r.counts.in_progress)).catch(() => {});
  };
  useEffect(refreshCount, []);

  return (
    <div className={styles.container}>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>Recruiter AI admin</h1>
          <p className={styles.subtitle}>
            Workspaces, growth, reports and operations across the service. Counts only: candidate data stays with the employer.
          </p>
        </div>
        <span className={styles.roleTag}>
          Signed in as Recruiter AI {user?.platform_role} · <Link href="/admin/benchmark" className={styles.rowLink}>Hire Benchmark Lab</Link>
        </span>
      </header>

      <nav className={styles.tabs} aria-label="Admin sections">
        {tabs.map((t) => {
          const Icon = t.icon;
          const on = t.id === active;
          return (
            <button
              key={t.id}
              type="button"
              className={`${styles.tab} ${on ? styles.tabActive : ""}`}
              aria-current={on ? "page" : undefined}
              onClick={() => router.replace(`/admin?tab=${t.id}`)}
            >
              <Icon size={15} aria-hidden="true" />
              {t.label}
              {t.id === "issues" && !!openReports && <span className={styles.count}>{openReports}</span>}
            </button>
          );
        })}
      </nav>

      {active === "overview" && <OverviewSection isOwner={isOwner} />}
      {active === "growth" && <GrowthSection />}
      {active === "workspaces" && <WorkspacesSection isOwner={isOwner} />}
      {active === "people" && <PeopleSection isOwner={isOwner} selfId={user?.user_id || ""} />}
      {active === "issues" && <IssuesSection onCountChange={refreshCount} />}
      {active === "quality" && <QualitySection />}
      {active === "operations" && <OperationsSection />}
      {active === "access" && <AccessSection isOwner={isOwner} selfId={user?.user_id || ""} />}
    </div>
  );
}
