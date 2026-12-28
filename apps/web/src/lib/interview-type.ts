/** Interview types are free text ("Technical", "Phone screen", "Final"). Name them as an interview
 * without ever saying "interview interview" or "phone screen interview". */
export function interviewName(type: string | null | undefined): string {
  const t = (type || "").trim();
  if (!t) return "Interview";
  return /\b(interview|screen|call|chat)$/i.test(t) ? t : `${t} interview`;
}
