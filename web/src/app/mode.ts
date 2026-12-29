import { useEffect, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";

/** Whose side you are on. The Lab belongs to MORIARTY, everything else to HOLMES. */
export type Mode = "holmes" | "moriarty";

let current: Mode = "holmes", started = false, click = { x: 0, y: 0, at: -Infinity };
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
addEventListener("pointerdown", event => { click = { x: event.clientX, y: event.clientY, at: performance.now() }; }, { capture: true, passive: true });

function apply(next: Mode) {
  current = next;
  document.documentElement.dataset.mode = next;
  // A new element, because some browsers ignore a changed address on the old one.
  const old = document.querySelector<HTMLLinkElement>('link[rel="icon"]')!, icon = old.cloneNode() as HTMLLinkElement;
  icon.href = `/tab-${next}.png`;
  if (icon.href !== old.href) old.replaceWith(icon);
  listeners.forEach(listener => listener());
}

function change(next: Mode) {
  if (started && next === current) return;
  const still = !started || !document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches;
  started = true;
  if (still) return apply(next);
  // From the click that caused it. The keyboard and the back button have no click, so those start at the logo.
  const recent = performance.now() - click.at < 3000, x = recent ? click.x : 60, y = recent ? click.y : 32;
  const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  const spread = document.startViewTransition(() => flushSync(() => apply(next)));
  spread.ready.then(() => document.documentElement.animate(
    { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
    { duration: 650, easing: "cubic-bezier(.6, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" },
  )).catch(() => { /* A newer change took over, or the tab is hidden. The colours are right either way. */ });
}

/** Asks for a side and returns the one that is showing now. */
export function useMode(wanted: Mode): Mode {
  useEffect(() => { change(wanted); }, [wanted]);
  return useSyncExternalStore(subscribe, () => current);
}
