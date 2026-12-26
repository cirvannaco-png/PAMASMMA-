import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "PAMASMMA — Personal AI Companion",
    short_name: "PAMASMMA",
    description: "Your governed personal AI companion and executive intelligence workspace.",
    start_url: "/auth",
    scope: "/",
    display: "standalone",
    orientation: "portrait-primary",
    background_color: "#090b1b",
    theme_color: "#10152b",
    categories: ["productivity", "utilities"],
    icons: [
      { src: "/brand/pamasmma-app-icon.svg", sizes: "192x192", type: "image/svg+xml", purpose: "any" },
      { src: "/brand/pamasmma-app-icon.svg", sizes: "512x512", type: "image/svg+xml", purpose: "any" },
      { src: "/brand/pamasmma-app-icon.svg", sizes: "512x512", type: "image/svg+xml", purpose: "maskable" }
    ]
  };
}
