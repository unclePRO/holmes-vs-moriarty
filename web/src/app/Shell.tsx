import { useEffect, useRef, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { SAMPLE_MODE } from "@shared/api/client";
import { Logo } from "./Logo";
import { useMode, type Mode } from "./mode";
import { ThemeButton } from "./theme";

const LINKS = [["/center", "Dashboard"], ["/incidents", "Incidents"], ["/lab", "MORIARTY Lab"], ["/memory", "Memory"], ["/reliability", "Reliability"]];

/** The same bar on the landing page and in the app. */
export const TopBar = ({ mode = "holmes", children }: { mode?: Mode; children?: ReactNode }) => (
  <div className="bar"><div className="wide"><Link to="/" className="brand"><Logo mode={mode} />{mode === "moriarty" ? "MORIARTY" : "HOLMES"}</Link>{children}<div className="tools"><ThemeButton /></div></div></div>
);

export function Shell() {
  const { pathname } = useLocation(), main = useRef<HTMLElement>(null), first = useRef(true), mode = useMode(pathname === "/lab" ? "moriarty" : "holmes");
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <>
      <a className="skip" href="#main">Skip to the page</a>
      <header className="top"><TopBar mode={mode}><nav aria-label="Main"><ul className="plain">{LINKS.map(([to, text]) => <li key={to}><NavLink to={to} data-text={text}>{text}</NavLink></li>)}</ul></nav></TopBar></header>
      {SAMPLE_MODE && <div className="sample">Sample data, saved from earlier runs</div>}
      <main id="main" ref={main} tabIndex={-1}><Outlet /></main>
    </>
  );
}
