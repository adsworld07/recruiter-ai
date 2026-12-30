"use client";

import { AttentionPill, RoleStatusBadge, roleMeta } from "@/components/role-status";
import type { RoleSignals } from "@/lib/api";
import type { deriveRolesList } from "@/lib/home-tasks";
import Link from "next/link";
import { useRouter } from "next/navigation";

type Role = ReturnType<typeof deriveRolesList>[number];

/** The roles, one per row, the same table on Overview and on Roles. `heading` keeps the page's outline in order. */
export function RolesTable({ roles, signals, heading: Heading, updated }: {
  roles: Role[];
  signals: Record<string, RoleSignals>;
  heading: "h2" | "h3";
  /** The last column on the full list: when the role last changed. */
  updated?: (role: Role) => string | null;
}) {
  const router = useRouter();
  return (
    <div className="list-card">
      <table className="roles-table">
        <thead>
          <tr>
            <th scope="col">Role</th>
            <th scope="col">Candidates</th>
            {updated && <th scope="col">Updated</th>}
            <th scope="col">Needs you</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {roles.map((role) => {
            const note = signals[role.id]?.health ?? signals[role.id]?.suggestion;
            return (
              <tr key={role.id} onClick={() => router.push(role.actionHref)}>
                <td>
                  <Heading>
                    <Link href={role.actionHref} className="list-row-title" onClick={(e) => e.stopPropagation()}>{role.title}</Link>
                  </Heading>
                  {note && <span className="list-row-meta">{note.text}</span>}
                </td>
                <td>
                  <span className="list-row-meta">
                    {roleMeta(role).map((part, i) => (
                      <span key={part} className={i > 0 ? "dot" : undefined}>{part}</span>
                    ))}
                  </span>
                </td>
                {updated && <td className="roles-table-updated">{updated(role)}</td>}
                <td><AttentionPill count={role.attentionCount} /></td>
                <td><RoleStatusBadge role={role} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
