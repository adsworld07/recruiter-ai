/** (the message, its closing sign-off), split as the email is: the details Recruiter AI adds go in between
 *  (domain/candidate_messages.py `_around_sign_off`). */
export function aroundSignOff(body: string): [string, string] {
  const text = body.trimEnd();
  const at = text.lastIndexOf("\n\n");
  return at >= 0 && text.slice(at + 2).startsWith("Kind regards,") ? [text.slice(0, at), text.slice(at + 2)] : [body, ""];
}
