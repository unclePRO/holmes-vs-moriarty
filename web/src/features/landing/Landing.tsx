import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useMode } from "../../app/mode";
import { TopBar } from "../../app/Shell";
import { Report, type Sales } from "../attack/Report";
import "./landing.css";

// The real week from the demo shop, before and after MORIARTY changes the sum to an average. A test compares it with the engine.
const DAYS = [["Wed", 9498.82], ["Thu", 15477.8], ["Fri", 12129.52], ["Sat", 10908.62], ["Sun", 15472.91], ["Mon", 9866.27]] as const;
const REAL = 13852.4, SHOWN = 206.75, ORDERS = 67;
const week = (total: number): Sales => ({ days: DAYS.map(([name, value]) => ({ name, total: value })), today: { total, orders: ORDERS }, looks: total === REAL ? "normal" : "wrong" });

const STEPS = [
  ["It looks for the cause", "HOLMES reads the logs, tables, settings and code, the way a detective reads clues."],
  ["It shows its proof", "Every answer comes with the evidence behind it. If it is not sure, it says so."],
  ["You decide", "HOLMES suggests a fix and never applies it. A person approves it or says no."],
];

export function Landing() {
  const [broken, setBroken] = useState(false), mode = useMode("holmes");
  useEffect(() => {
    document.title = "HOLMES finds out why your data broke";
    const timer = setTimeout(() => setBroken(true), matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 1200);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div className="landing">
      <header><TopBar mode={mode} /></header>
      <section className="hero">
        <main className="wide">
          <div>
            <h1><span>One wrong number.</span> <span>HOLMES finds out why.</span></h1>
            <p>This shop’s sales report just broke. HOLMES is a detective for broken data: it finds the cause and suggests a fix.</p>
            <div className="row"><Link className="see" to="/lab">Attack it yourself</Link><Link className="see second" to="/center">Open the dashboard</Link></div>
          </div>
          <div data-theme="light"><Report sales={week(broken ? SHOWN : REAL)} /></div>
        </main>
      </section>
      <section className="steps wide" aria-label="How it works"><ul className="plain">{STEPS.map(([title, text]) => <li key={title}><h2>{title}</h2><p>{text}</p></li>)}</ul></section>
      <footer className="wide"><p>HOLMES is tested by MORIARTY, its rival, who breaks things on purpose. Everything here runs on this computer with made-up data.</p></footer>
    </div>
  );
}
