import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { SAMPLE_MODE } from "@shared/api/client";
import { ThemeButton } from "./theme";

const LINKS = [
  ["/center", "Command Center", "What needs a person now"], ["/incidents", "Incidents", "Everything HOLMES looked at"], ["/lab", "MORIARTY Lab", "Break something on purpose"],
  ["/memory", "Incident Memory", "Similar problems from before"], ["/reliability", "Reliability", "How often HOLMES is right"],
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
        <NavLink to="/" className="brand" end>HOLMES</NavLink>
        <ul className="plain">{LINKS.map(([to, text, about]) => <li key={to}><NavLink to={to}><span>{text}</span><span className="about">{about}</span></NavLink></li>)}</ul>
        <NavLink to="/demo" className="to-demo">See the short demo</NavLink>
        <ThemeButton />
      </nav>
      <main id="main" ref={main} tabIndex={-1}>
        {SAMPLE_MODE && <div className="sample">Sample data, saved from earlier runs</div>}
        <Outlet />
      </main>
    </div>
  );
}
