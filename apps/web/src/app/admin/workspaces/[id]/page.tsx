"use client";

import { useParams } from "next/navigation";
import AppShell from "@/components/app-shell";
import WorkspaceDetail from "@/components/admin/workspace-detail";
import { useAuth } from "@/lib/auth-context";
import { AdminGate } from "../../admin-gate";

export default function AdminWorkspacePage() {
  const params = useParams();
  const { user } = useAuth();
  return (
    <AppShell>
      <AdminGate>
        <WorkspaceDetail id={params.id as string} isOwner={user?.platform_role === "owner"} selfId={user?.user_id || ""} />
      </AdminGate>
    </AppShell>
  );
}
