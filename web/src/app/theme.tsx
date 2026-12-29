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

/** Shows what you get: a moon while it is light, a sun while it is dark. */
export function ThemeButton() {
  const [theme, setTheme] = useState(saved), other: Theme = theme === "light" ? "dark" : "light", text = `Switch to ${other} colours`;
  return (
    <button type="button" className="theme" aria-label={text} title={text} onClick={() => {
      apply(other);
      setTheme(other);
      try { localStorage.setItem(KEY, other); } catch { /* It still works until the page is closed. */ }
    }}>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {other === "dark" ? <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" /> : <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>}
      </svg>
    </button>
  );
}
