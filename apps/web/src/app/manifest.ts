import type { MetadataRoute } from "next";
import { COLOURS } from "./design-system/tokens";

/** The installed app (D49): it is called by the product's name. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Recruiter AI",
    short_name: "Recruiter AI",
    description: "Your recruiter Twin. Describe the role; your Twin reads every candidate and shows you the evidence.",
    start_url: "/",
    display: "standalone",
    background_color: COLOURS.paper,
    theme_color: COLOURS.paper,
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-512-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
