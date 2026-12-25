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
    background_color: "#04040D",
    theme_color: "#07071A",
    categories: ["productivity", "utilities"],
    icons: [
      { src: "/icons/pamasmma-192.svg", sizes: "192x192", type: "image/svg+xml", purpose: "any" },
      { src: "/icons/pamasmma-512.svg", sizes: "512x512", type: "image/svg+xml", purpose: "any" },
      { src: "/icons/pamasmma-maskable.svg", sizes: "512x512", type: "image/svg+xml", purpose: "maskable" }
    ]
  };
}
