import type { MetadataRoute } from "next";
import { COLOURS } from "./design-system/tokens";

/** The installed app is called by the product's name. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Recruiter AI",
    short_name: "Recruiter AI",
    description: "Reads every candidate against the role and quotes the evidence behind each assessment. People make the decisions.",
    start_url: "/",
    display: "standalone",
    background_color: COLOURS.panel,
    theme_color: COLOURS.panel,
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-512-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
