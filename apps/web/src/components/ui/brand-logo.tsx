/**
 * D60 (proposed): the one way an external product's logo appears in Recruiter AI.
 *
 *   <BrandLabel brand="github" />                    logo + "GitHub" (the usual case)
 *   <BrandLogo brand="github" />                     logo only, beside a name printed elsewhere: aria-hidden
 *   <BrandLogo brand="github" title="GitHub" />      logo standing alone: role img, named
 *
 * The logo goes with the name and never replaces it. A pending brand (lib/brands.ts)
 * shows no mark at all: beside its name it renders nothing, so the name carries it; standing
 * alone (with a title) it prints the name as text. Never a guessed logo, never a placeholder
 * tile. Files are same-origin <img>s,
 * so each SVG keeps its own ids and nothing needs a new CSP origin.
 */
import React from "react";
import { BRANDS, assetUrl, type BrandEntry, type BrandGround, type BrandId, type BrandSize } from "@/lib/brands";
import styles from "./brand-logo.module.css";

type VariantOf<B extends BrandId> = (typeof BRANDS)[B]["variants"][number];

export interface BrandLogoProps<B extends BrandId> {
  brand: B;
  size?: BrandSize;
  /** Only the variants the owner allows for this brand. */
  variant?: VariantOf<B>;
  ground?: BrandGround;
  /** Set when the logo stands alone: it is announced by this name. Leave out when the name is printed beside it. */
  title?: string;
  className?: string;
}

export function BrandLogo<B extends BrandId>({ brand, size = 16, variant, ground = "light", title, className }: BrandLogoProps<B>) {
  const entry: BrandEntry = BRANDS[brand];
  const px = Math.max(size, entry.minSize);
  const v = variant ?? "color";
  const file = entry.status === "approved" ? entry.assets?.[`${v}-${ground}`] : undefined;

  if (file) {
    return (
      // A plain <img>: an untouched SVG file from our own origin, at the size asked for.
      <img
        src={assetUrl(file)}
        width={px}
        height={px}
        alt={title ?? ""}
        aria-hidden={title ? undefined : true}
        className={[styles.logo, className].filter(Boolean).join(" ")}
        data-brand={brand}
        draggable={false}
      />
    );
  }
  // Pending: text only. Beside a printed name there is nothing to add.
  if (!title) return null;
  return (
    <span className={[styles.pendingName, className].filter(Boolean).join(" ")} data-brand={brand} data-brand-pending="">
      {entry.name}
    </span>
  );
}

/** The logo with the product's name beside it. `children` replaces the name when the label says more ("Connect Greenhouse"). */
export function BrandLabel<B extends BrandId>({
  children,
  labelClassName,
  ...logo
}: BrandLogoProps<B> & { children?: React.ReactNode; labelClassName?: string }) {
  return (
    <span className={[styles.label, labelClassName].filter(Boolean).join(" ")}>
      <BrandLogo {...logo} title={undefined} />
      <span>{children ?? BRANDS[logo.brand].name}</span>
    </span>
  );
}
