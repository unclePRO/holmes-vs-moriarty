import { useEffect, useRef, useState } from "react";
import type { Tone } from "../words";

export interface Box { id: string; title: string; note?: string; tone?: Tone; dashed?: boolean; faded?: boolean; lit?: boolean }
export interface Line { from: string; to: string; tone?: "bad" | "calm"; dashed?: boolean }

/** Boxes in columns with lines between them. On a narrow screen the columns become rows, unless `wide` keeps them and lets the picture scroll.
    Every box says its state in words, so colour is never the only sign. */
export function Flow({ label, columns, lines, height = 62, heads, wide, picked, onPick }: { label: string; columns: Box[][]; lines: Line[]; height?: number; heads?: string[]; wide?: number; picked?: string | null; onPick?: (id: string) => void }) {
  const holder = useRef<HTMLDivElement>(null), [room, setRoom] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setRoom(Math.floor(entry.contentRect.width)));
    watch.observe(holder.current!);
    return () => watch.disconnect();
  }, []);
  const count = columns.length, most = Math.max(...columns.map(column => column.length)), width = Math.max(room, wide ?? 0), upright = !wide && room < count * 150;
  const fit = (boxes: number) => Math.floor(upright ? Math.min(210, (width - (boxes - 1) * 8) / boxes) : Math.min(wide ? 270 : 200, (width - (count - 1) * 40) / count)), size = fit(1);
  const tallBox = upright && most > 2 ? height + 14 : height, row = tallBox + (upright ? 34 : 14), top = heads ? 32 : 0;
  const tall = upright ? count * row - 34 : most * row - 14 + top, spots = new Map<string, [number, number, number]>();
  columns.forEach((column, major) => column.forEach((box, minor) => { const own = fit(column.length); spots.set(box.id, upright
    ? [(width - column.length * (own + 8) + 8) / 2 + minor * (own + 8), major * row, own]
    : [count > 1 ? major * (width - size) / (count - 1) : 0, top + (wide ? 0 : (tall - column.length * row + 14) / 2) + minor * row, own]); }));
  const draw = ({ from, to }: Line) => {
    const a = spots.get(from), b = spots.get(to);
    if (!a || !b) return null;
    if (upright) { const x = a[0] + a[2] / 2, y = a[1] + tallBox, u = b[0] + b[2] / 2, v = b[1], half = (v - y) / 2; return [`M${x} ${y}C${x} ${y + half} ${u} ${v - half} ${u} ${v - 6}`, `M${u} ${v}l-4.5 -8h9z`]; }
    if (a[0] === b[0]) { const x = a[0] + size / 2; return [`M${x} ${a[1] + height}V${b[1] - 6}`, `M${x} ${b[1]}l-4.5 -8h9z`]; }
    const x = a[0] + size, y = a[1] + height / 2, u = b[0], v = b[1] + height / 2, half = (u - x) / 2;
    return [`M${x} ${y}C${x + half} ${y} ${u - half} ${v} ${u - 6} ${v}`, `M${u} ${v}l-8 -4.5v9z`];
  };
  return (
    <div className="flow" ref={holder} role="group" aria-label={label} tabIndex={wide && wide > room ? 0 : undefined}>
      {room > 0 && <div style={{ width, height: tall }}>
        <svg width={width} height={tall} aria-hidden="true">{[...lines].sort((a, b) => Number(a.tone === "bad") - Number(b.tone === "bad")).map(line => { const drawn = draw(line); return drawn && <g key={`${line.from} ${line.to}`} className={line.tone ?? "calm"}><path d={drawn[0]} strokeDasharray={line.dashed ? "5 5" : undefined} /><path className="tip" d={drawn[1]} /></g>; })}</svg>
        {heads?.map((text, index) => <h3 key={text} style={{ left: count > 1 ? index * (width - size) / (count - 1) : 0, width: size }}>{text}</h3>)}
        {columns.flat().map(box => {
          const [left, y, own] = spots.get(box.id)!, look = `box ${box.tone ?? ""}${box.dashed ? " dashed" : ""}${box.faded ? " faded" : ""}${box.lit ? " lit" : ""}`, place = { left, top: y, width: own, height: tallBox }, inside = <><strong>{box.title}</strong>{box.note && <span>{box.note}</span>}</>;
          return onPick ? <button type="button" key={box.id} className={look} style={place} aria-pressed={picked === box.id} onClick={() => onPick(box.id)}>{inside}</button> : <div key={box.id} className={look} style={place} title={box.title}>{inside}</div>;
        })}
      </div>}
    </div>
  );
}
