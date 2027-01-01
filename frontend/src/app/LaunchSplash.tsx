"use client";

import { useEffect, useState } from "react";

export function LaunchSplash() {
  const [visible, setVisible] = useState(true);
  const [fading, setFading] = useState(false);

  useEffect(() => {
    // The splash is brand presentation, not a readiness gate. Keep it brief;
    // the application shell must remain usable while APIs wake independently.
    const fadeTimer = window.setTimeout(() => setFading(true), 350);
    const hideTimer = window.setTimeout(() => setVisible(false), 1050);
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
      className={`pm-launch fixed inset-0 z-[100] grid h-[100dvh] w-screen place-items-center overflow-hidden transition-opacity duration-700 ease-out motion-reduce:transition-none ${fading ? "pointer-events-none opacity-0" : "opacity-100"}`}
    >
      <div className="pm-launch-aurora absolute inset-0" aria-hidden="true" />
      <div className="pm-launch-orbit pm-launch-orbit-one" aria-hidden="true" />
      <div className="pm-launch-orbit pm-launch-orbit-two" aria-hidden="true" />
      <div className="relative z-10 flex flex-col items-center px-5 text-center">
        <div className="pm-launch-mark-wrap grid place-items-center">
          <img
            src="/brand/pamasmma-mark.webp"
            alt="PAMASMMA official logo"
            fetchPriority="high"
            draggable={false}
            className="pm-launch-mark block h-[min(70vw,68vh)] w-[min(70vw,68vh)] max-h-[560px] max-w-[560px] object-contain"
          />
        </div>
        <div className="mt-5 font-mono text-[9px] tracking-[.42em] text-[#F0C987]">P A M A S M M A</div>
        <div className="mt-3 flex items-center gap-2 font-mono text-[8px] tracking-[.22em] text-[#A9B4D1]">
          <span className="pm-launch-pulse h-1.5 w-1.5 rounded-full bg-[#55E2DC]" />
          INTELLIGENCE COMING ONLINE
        </div>
      </div>
    </div>
  );
}
