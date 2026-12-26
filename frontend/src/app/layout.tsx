import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { Toaster } from "react-hot-toast";
import "./globals.css";
import { InstallPwaButton, PwaRuntime } from "./PwaRuntime";

const inter = Inter({ subsets: ["latin"], display: "swap" });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  title: "PAMASMMA — Governed Synthetic Executive Intelligence",
  description:
    "Principal cognitive infrastructure for Kelson Mwangi · Cirvanna · Nakuru, Kenya",
  robots: { index: true, follow: true },
  applicationName: "PAMASMMA",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, statusBarStyle: "black-translucent", title: "PAMASMMA" },
  formatDetection: { telephone: false },
  icons: {
    icon: [{ url: "/brand/pamasmma-app-icon.svg", type: "image/svg+xml" }],
    shortcut: ["/brand/pamasmma-app-icon.svg"],
    apple: [{ url: "/brand/pamasmma-app-icon.svg", type: "image/svg+xml" }],
  },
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
        <meta name="theme-color" content="#10152b" />
        <link rel="icon" type="image/svg+xml" href="/brand/pamasmma-app-icon.svg" />
        <link rel="apple-touch-icon" href="/brand/pamasmma-app-icon.svg" />
      </head>
      <body className="min-h-screen overflow-x-hidden bg-[#04040D]">
        <PwaRuntime />
        {children}
        <div className="fixed bottom-4 right-4 z-50 rounded-xl border border-[#29294D] bg-[#08081A]/95 p-3 shadow-2xl backdrop-blur">
          <InstallPwaButton />
        </div>
        <Toaster
          position="bottom-right"
          toastOptions={{
            style: {
              background: "#0C0C22",
              color: "#D0D0EC",
              border: "1px solid #1A1A3A",
              fontFamily: "Inter, sans-serif",
              fontSize: "13px",
            },
          }}
        />
      </body>
    </html>
  );
}
