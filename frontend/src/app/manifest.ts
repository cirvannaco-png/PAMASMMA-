import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "PAMASMMA Prime — Intelligence, in command",
    short_name: "PAMASMMA",
    description: "Your governed personal intelligence command centre.",
    start_url: "/auth",
    scope: "/",
    display: "standalone",
    orientation: "portrait-primary",
    background_color: "#09090F",
    theme_color: "#09090F",
    categories: ["productivity", "utilities"],
    icons: [
      { src: "/brand/pamasmma-mark.webp", sizes: "256x256", type: "image/webp", purpose: "any" },
      { src: "/brand/pamasmma-mark.webp", sizes: "256x256", type: "image/webp", purpose: "maskable" }
    ]
  };
}
