/**
 * The working line (D59): a 3px line that sweeps Twin Light while the Twin is
 * really working, and only then. Pass the same real source the words use
 * (open reading jobs for "Now:", a reply being written in chat); when it is
 * false the line is not rendered at all, so it stops the moment the work ends.
 * Under reduced motion it is a still line while the work runs.
 *
 * Decorative (the words say what is happening). One of the three components
 * allowed to use Twin Light (colour-rule.test.ts).
 */
export function TwinWorkingLine({ working, className }: { working: boolean; className?: string }) {
  if (!working) return null;
  return <span className={`twin-working-line${className ? ` ${className}` : ""}`} aria-hidden="true" data-twin-working="" />;
}
