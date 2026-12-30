import type { ReactNode } from "react";

/** A person's own words, quoted as evidence, on the marker. Nothing else in the product is marked. */
export function Cited({ children }: { children: ReactNode }) {
  return <blockquote className="cited"><span>{children}</span></blockquote>;
}
