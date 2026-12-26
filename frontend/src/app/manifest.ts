import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "PAMASMMA — Personal AI Companion",
    short_name: "PAMASMMA",
    description: "Your refined personal AI companion and executive intelligence workspace.",
    start_url: "/auth",
    scope: "/",
    display: "standalone",
    orientation: "portrait-primary",
    background_color: "#09090F",
    theme_color: "#09090F",
    categories: ["productivity", "utilities"],
    icons: [
      { src: "/brand/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/brand/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/brand/icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
      { src: "/brand/pamasmma-symbol.svg", sizes: "any", type: "image/svg+xml", purpose: "any" }
    ]
  };
}
