import { describe, expect, it } from "vitest";
import { deliveryNote } from "./delivery-note";

describe("deliveryNote", () => {
  it("never shows a code or an exception name", () => {
    for (const raw of [
      "Email provider rejected the request (HTTP 422)",
      "scripted failure",
      "Delivery unconfirmed: No definite response from the email provider (ReadTimeout). Confirm with the candidate before resending.",
      "Delivery unconfirmed: unexpected error (KeyError).",
      "Email provider is not configured",
    ]) {
      const note = deliveryNote(raw)!;
      expect(note).not.toMatch(/HTTP|\d{3}|Error|Timeout|configured|scripted/);
    }
  });
  it("says a bounce never arrived and what to check", () => {
    expect(deliveryNote("Bounced: the address doesn't accept mail.")).toBe(
      "It bounced: the address doesn't accept mail. Check their email address before writing again.",
    );
  });
  it("shows nothing for the in-flight marker or no detail, and keeps a plain sentence", () => {
    expect(deliveryNote("Sending started at 2026-12-20T10:00:00Z")).toBeNull();
    expect(deliveryNote(null)).toBeNull();
    expect(deliveryNote("Approved, but it could not be queued.")).toBe("Approved, but it could not be queued.");
  });
});
