/**
 * A thin progress line, shown only while the assistant is really working. Pass the same
 * source the words use (open reading jobs, a reply being written): when it is false nothing
 * is rendered, so the line stops when the work does. Still under reduced motion.
 */
export function AssistantWorkingLine({ working, className }: { working: boolean; className?: string }) {
  if (!working) return null;
  return <span className={`assistant-working-line${className ? ` ${className}` : ""}`} aria-hidden="true" data-assistant-working="" />;
}
