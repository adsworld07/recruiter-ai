"use client";

/** Two lines of "Where this job is posted": the address resumes can be forwarded
 * to (B-16), and whether people who apply hear back (B-08). */

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { when } from "@/components/journey/message-card";
import { AcknowledgementDialog } from "./acknowledgement-dialog";
import { CopyButton, Row } from "./posting-row";

function happened(r: api.RoleInbox["recent"][number]): string {
  if (r.status === "received") return "being read";
  return r.detail ?? `${r.resumes_added} ${r.resumes_added === 1 ? "resume" : "resumes"} added`;
}

export function ForwardResumesRow({ hiringGoalId }: { hiringGoalId: string }) {
  const [inbox, setInbox] = useState<api.RoleInbox | null>(null);
  useEffect(() => {
    let live = true;
    api.getRoleInbox(hiringGoalId).then((i) => live && setInbox(i), () => undefined);
    return () => { live = false; };
  }, [hiringGoalId]);
  if (!inbox?.address) return null; // this server can't receive email yet
  return (
    <>
      <Row name="Forward resumes by email" state="Forward an email with PDF or Word resumes and they are added to this role. Works for your team and the senders allowed in Settings.">
        <code style={{ fontSize: "12px", alignSelf: "center", overflowWrap: "anywhere" }}>{inbox.address}</code>
        <CopyButton text={inbox.address} label="Copy address" />
      </Row>
      {inbox.recent.length > 0 && (
        <li>
          <ul aria-label="Recently forwarded" style={{ listStyle: "none", margin: 0, padding: "0 0 8px", fontSize: "12px", color: "var(--color-text-secondary)" }}>
            {inbox.recent.slice(0, 5).map((r) => <li key={r.id}>{`${r.sender}, ${when(r.at)}: ${happened(r)}`}</li>)}
          </ul>
        </li>
      )}
    </>
  );
}

export function ApplicantReplyRow({ hiringGoalId }: { hiringGoalId: string }) {
  const [ack, setAck] = useState<api.Acknowledgement | null>(null);
  const [open, setOpen] = useState(false);
  const load = useCallback(() => api.getAcknowledgement(hiringGoalId).then(setAck, () => undefined), [hiringGoalId]);
  useEffect(() => { void load(); }, [load]);
  if (!ack) return null;
  return (
    <>
      <Row name="Reply to applicants" state={ack.enabled ? "Everyone who applies on the job page gets the email you approved." : "People who apply on the job page don't get a reply yet."}>
        <button type="button" className="hw-btn-secondary" style={{ padding: "4px 10px", fontSize: "12px" }} onClick={() => setOpen(true)}>
          {ack.enabled ? "See or change it" : "Write the reply"}
        </button>
      </Row>
      {open && <li><AcknowledgementDialog hiringGoalId={hiringGoalId} onClose={() => { setOpen(false); void load(); }} /></li>}
    </>
  );
}
