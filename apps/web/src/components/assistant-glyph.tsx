/**
 * The assistant's tag: "AI" in a hairline box before a line the assistant wrote.
 * The letters are drawn by the stylesheet, so copying the line copies only the words.
 * Decorative: the words beside it already say whose they are, so screen readers skip it.
 */
export function AssistantGlyph({ className }: { className?: string }) {
  return <span className={`assistant-glyph${className ? ` ${className}` : ""}`} aria-hidden="true" />;
}
