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
      { src: "/brand/pamasmma-symbol.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/brand/pamasmma-symbol.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" }
    ]
  };
}
