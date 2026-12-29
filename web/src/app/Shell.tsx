import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { SAMPLE_MODE } from "@shared/api/client";

const LINKS = [
  ["/", "Command Center"], ["/incidents", "Incidents"], ["/lab", "MORIARTY Lab"], ["/memory", "Incident Memory"], ["/reliability", "Reliability"],
] as const;

export function Shell() {
  const { pathname } = useLocation(), main = useRef<HTMLElement>(null), first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <div className="shell">
      <a className="skip" href="#main">Skip to the page</a>
      <nav className="side" aria-label="Main">
        <NavLink to="/" className="brand">HOLMES</NavLink>
        <ul className="plain">{LINKS.map(([to, text]) => <li key={to}><NavLink to={to} end={to === "/"}>{text}</NavLink></li>)}</ul>
        <p className="small">Runs on this computer. HOLMES only reads evidence and never applies a fix.</p>
      </nav>
      <main id="main" ref={main} tabIndex={-1}>
        {SAMPLE_MODE && <div className="sample">Sample data, saved from earlier runs</div>}
        <Outlet />
      </main>
    </div>
  );
}
