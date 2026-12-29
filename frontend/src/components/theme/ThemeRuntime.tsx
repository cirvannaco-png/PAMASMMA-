"use client";

import { useEffect } from "react";

const THEMES = ["obsidian", "pearl", "studio"] as const;
export type PamasmmaTheme = (typeof THEMES)[number];

export function ThemeRuntime() {
  useEffect(() => {
    const apply = () => {
      const stored = window.localStorage.getItem("pamasmma_theme") || "obsidian";
      const theme = THEMES.includes(stored as PamasmmaTheme) ? stored : "obsidian";
      document.documentElement.dataset.pmTheme = theme;
      document.documentElement.style.colorScheme = theme === "pearl" ? "light" : "dark";
      const accent = window.localStorage.getItem("pamasmma_accent");
      if (accent && /^#[0-9a-fA-F]{6}$/.test(accent)) {
        document.documentElement.style.setProperty("--pm-user-accent", accent);
      }
    };
    apply();
    window.addEventListener("storage", apply);
    return () => window.removeEventListener("storage", apply);
  }, []);
  return null;
}
