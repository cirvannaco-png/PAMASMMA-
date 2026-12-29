import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import { Toaster } from "react-hot-toast";
import "./globals.css";\nimport "./persona/persona.css";
import { InstallPwaButton, PwaRuntime } from "./PwaRuntime";
import { LaunchSplash } from "./LaunchSplash";\nimport { ThemeRuntime } from "@/components/theme/ThemeRuntime";

const inter = Inter({ subsets: ["latin"], display: "swap" });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  title: "PAMASMMA Prime — Intelligence, in command",
  description: "A governed personal intelligence command centre for reasoning, memory, research and action.",
  robots: { index: true, follow: true },
  applicationName: "PAMASMMA Prime",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: [{ url: "/brand/pamasmma-mark.webp", type: "image/webp" }],
    apple: [{ url: "/brand/pamasmma-mark.webp", type: "image/webp" }]
  },
  appleWebApp: { capable: true, statusBarStyle: "black-translucent", title: "PAMASMMA" },
  formatDetection: { telephone: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.className} ${jetbrainsMono.className}`}>
      <head>
        <meta name="mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-capable" content="yes" />
        <meta name="theme-color" content="#0b1010" />
        <meta name="color-scheme" content="dark" />
        <link rel="icon" type="image/webp" href="/brand/pamasmma-mark.webp" />
        <link rel="apple-touch-icon" type="image/webp" href="/brand/pamasmma-mark.webp" />
      </head>
      <body className="min-h-screen overflow-x-hidden bg-[#0b1010]">
        <PwaRuntime />\n        <ThemeRuntime />
        <LaunchSplash />
        {children}
        <div className="fixed bottom-4 right-4 z-50"><InstallPwaButton /></div>
        <Toaster position="bottom-right" toastOptions={{ style: {
          background: "#17211e", color: "#edf1ed", border: "1px solid rgba(211,224,216,.12)",
          fontFamily: "Inter, sans-serif", fontSize: "13px"
        } }} />
      </body>
    </html>
  );
}
