/**
 * frontend/src/lib/theme.ts
 * 统一管理 Dark Obsidian (#0B0F17) 与 Warm Paper Light (#F8FAFC) 主题切换
 */
import { useEffect, useState } from "react";

export type ThemeMode = "light" | "dark" | "system";

const THEME_KEY = "iw-theme";
const THEME_EVENT = "iw-theme-change";

export function resolveIsDark(mode: ThemeMode): boolean {
  if (mode === "dark") return true;
  if (mode === "light") return false;
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  }
  return false;
}

export function getStoredTheme(): ThemeMode {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch {
    /* ignore */
  }
  return "system";
}

export function applyThemeMode(mode: ThemeMode): boolean {
  try {
    localStorage.setItem(THEME_KEY, mode);
  } catch {
    /* ignore */
  }
  const dark = resolveIsDark(mode);
  if (typeof document !== "undefined") {
    document.documentElement.classList.toggle("dark", dark);
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: { mode, dark } }));
  }
  return dark;
}

export function useThemeMode() {
  const [mode, setMode] = useState<ThemeMode>(() => getStoredTheme());
  const [isDark, setIsDark] = useState<boolean>(() => resolveIsDark(getStoredTheme()));

  useEffect(() => {
    // 挂载时立即将 HTML 根节点 class 与初始主题状态严格同步，防止亮暗类名失步
    const initialDark = resolveIsDark(getStoredTheme());
    document.documentElement.classList.toggle("dark", initialDark);
    setIsDark(initialDark);

    const sync = () => {
      const m = getStoredTheme();
      const dark = resolveIsDark(m);
      document.documentElement.classList.toggle("dark", dark);
      setMode(m);
      setIsDark(dark);
    };
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    const onSystemChange = () => {
      if (getStoredTheme() === "system") {
        const dark = applyThemeMode("system");
        setIsDark(dark);
      }
    };
    window.addEventListener(THEME_EVENT, sync);
    window.addEventListener("storage", sync);
    mq?.addEventListener?.("change", onSystemChange);
    return () => {
      window.removeEventListener(THEME_EVENT, sync);
      window.removeEventListener("storage", sync);
      mq?.removeEventListener?.("change", onSystemChange);
    };
  }, []);

  const setTheme = (next: ThemeMode) => {
    const dark = applyThemeMode(next);
    setMode(next);
    setIsDark(dark);
  };

  const toggleDarkLight = () => {
    setTheme(isDark ? "light" : "dark");
  };

  return { mode, isDark, setTheme, toggleDarkLight };
}
