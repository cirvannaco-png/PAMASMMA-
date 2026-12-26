import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { Toaster } from "react-hot-toast";
import "./globals.css";
import { InstallPwaButton, PwaRuntime } from "./PwaRuntime";

const inter = Inter({ subsets: ["latin"], display: "swap" });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  title: "PAMASMMA — Personal AI Companion",
  description:
    "A refined personal AI companion and executive intelligence workspace.",
  robots: { index: true, follow: true },
  applicationName: "PAMASMMA",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: [
      { url: "/brand/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/brand/icon-512.png", sizes: "512x512", type: "image/png" },
      { url: "/brand/pamasmma-symbol.svg", type: "image/svg+xml" }
    ],
    apple: [{ url: "/brand/apple-touch-icon.png", sizes: "180x180", type: "image/png" }]
  },
  appleWebApp: { capable: true, statusBarStyle: "black-translucent", title: "PAMASMMA" },
  formatDetection: { telephone: false },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className={`${inter.className} ${jetbrainsMono.className}`}>
      <head>
        <meta name="mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="theme-color" content="#09090F" />
        <meta name="color-scheme" content="dark" />
        <link rel="icon" type="image/png" sizes="192x192" href="/brand/icon-192.png" />
        <link rel="icon" type="image/svg+xml" href="/brand/pamasmma-symbol.svg" />
        <link rel="apple-touch-icon" sizes="180x180" href="/brand/apple-touch-icon.png" />
      </head>
      <body className="min-h-screen overflow-x-hidden bg-[#09090F]">
        <PwaRuntime />
        {children}
        <div className="fixed bottom-4 right-4 z-50 rounded-xl border border-white/10 bg-[#11111B]/90 p-3 shadow-2xl backdrop-blur-xl">
          <InstallPwaButton />
        </div>
        <Toaster
          position="bottom-right"
          toastOptions={{
            style: {
              background: "#15151F",
              color: "#F5F0E8",
              border: "1px solid rgba(216,183,106,.24)",
              fontFamily: "Inter, sans-serif",
              fontSize: "13px",
            },
          }}
        />
      </body>
    </html>
  );
}
