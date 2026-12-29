import { useState } from "react";

type Theme = "light" | "dark";
const KEY = "holmes-theme";

function saved(): Theme {
  try {
    const value = localStorage.getItem(KEY);
    if (value === "light" || value === "dark") return value;
  } catch { /* Storage can be switched off. Light is fine then. */ }
  return "light";
}
const apply = (theme: Theme) => { document.documentElement.dataset.theme = theme; };
export const applySavedTheme = () => apply(saved());

export function ThemeButton() {
  const [theme, setTheme] = useState(saved), other: Theme = theme === "light" ? "dark" : "light";
  return (
    <button type="button" className="theme" onClick={() => {
      apply(other);
      setTheme(other);
      try { localStorage.setItem(KEY, other); } catch { /* It still works until the page is closed. */ }
    }}>{other === "dark" ? "Dark colours" : "Light colours"}</button>
  );
}
