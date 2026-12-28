"use client";

import { useEffect, useState } from "react";

export function LaunchSplash() {
  const [visible, setVisible] = useState(true);
  const [fading, setFading] = useState(false);

  useEffect(() => {
    const fadeTimer = window.setTimeout(() => setFading(true), 1450);
    const hideTimer = window.setTimeout(() => setVisible(false), 2050);
    return () => {
      window.clearTimeout(fadeTimer);
      window.clearTimeout(hideTimer);
    };
  }, []);

  if (!visible) return null;

  return (
    <div
      role="status"
      aria-label="PAMASMMA is launching"
      className={`fixed inset-0 z-[100] grid h-[100dvh] w-screen place-items-center overflow-hidden bg-[#070914] transition-opacity duration-[600ms] ease-out motion-reduce:transition-none ${fading ? "pointer-events-none opacity-0" : "opacity-100"}`}
    >
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgba(85,226,220,.09),transparent_48%),radial-gradient(ellipse_at_78%_18%,rgba(168,140,255,.12),transparent_42%)]" />
      <img
        src="/brand/pamasmma-mark.webp"
        alt="PAMASMMA official logo"
        fetchPriority="high"
        draggable={false}
        className="relative block h-full w-full object-contain p-[1.5vmin] drop-shadow-[0_0_55px_rgba(168,140,255,.18)]"
      />
    </div>
  );
}
