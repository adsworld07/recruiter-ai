import { BrandMark } from "./brand-mark";

/**
 * The Twin glyph (D59): the Recruiter AI mark at 14 or 16px. It sits at
 * the start of every line that says what the Twin did, so the words can stay
 * ink. Decorative: the words carry the meaning, so it is hidden from screen
 * readers.
 *
 * One of the three components allowed to use Twin Light (colour-rule.test.ts).
 */
export function TwinGlyph({ size = 14, className }: { size?: 14 | 16; className?: string }) {
  return (
    <span className={`twin-glyph${size === 16 ? " twin-glyph--16" : ""}${className ? ` ${className}` : ""}`} aria-hidden="true">
      <BrandMark size={size} className="twin-glyph-mark" />
    </span>
  );
}
