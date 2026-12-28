/**
 * What the recruiter reads under an email that didn't go out. The server keeps
 * the provider's own words (codes, exception names) for the record; the screen
 * shows what happened and what to do, never "HTTP 422".
 */
const TECHNICAL = /HTTP\s*\d{3}|\b[A-Z][A-Za-z]*(Error|Exception|Timeout)\b|not configured|scripted|status:|unexpected error/i;

export function deliveryNote(detail: string | null | undefined): string | null {
  const text = (detail ?? "").trim();
  if (!text || text.startsWith("Sending started at ")) return null;
  if (text.startsWith("Bounced:")) {
    const why = text.slice("Bounced:".length).trim().replace(/\.$/, "");
    return `It bounced: ${why}. Check their email address before writing again.`;
  }
  if (text.startsWith("Delivery unconfirmed")) {
    return "The email provider didn't confirm whether it went out. Check with the candidate before sending it again.";
  }
  if (TECHNICAL.test(text)) return "The email provider didn't send it, so it hasn't reached the candidate. You can try again.";
  return text;
}
