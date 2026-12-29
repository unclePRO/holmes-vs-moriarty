import "./report.css";

export interface Sales {
  days: { name: string; total: number }[];
  today: { total: number; orders: number } | null;
  looks: "normal" | "wrong" | "missing";
}
const money = (value: number) => value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** The shop's own report. `after` is what today would be with the proposed fix. */
export function Report({ sales, after, small }: { sales: Sales; after?: number; small?: boolean }) {
  const { today, looks } = sales, fixed = after !== undefined, bad = looks !== "normal" && !fixed, value = after ?? today?.total ?? 0;
  const top = Math.max(...sales.days.map(day => day.total), value);
  return (
    <section className={`report ${fixed ? "fixed" : bad ? "bad" : ""} ${small ? "small-report" : ""}`} aria-label="The shop’s sales report">
      <h2>The shop’s daily sales report</h2>
      <p className="total">{fixed ? money(value) : today ? money(today.total) : "No number"}</p>
      <p className="caption">{fixed ? `what today’s sales would be after the fix (now ${today ? money(today.total) : "missing"})` : !today ? "Today’s sales never reached the report."
        : `sales today, from ${today.orders} orders${bad ? "? That can’t be right." : ""}`}</p>
      <div className="bars" aria-hidden="true">
        {[...sales.days, { name: "Today", total: value }].map((day, index, all) => (
          <div key={day.name} className={index === all.length - 1 ? "day today" : "day"}><div className="slot"><div className="bar" style={{ height: `${(day.total / top) * 100}%` }} /></div><span>{day.name}</span></div>
        ))}
      </div>
    </section>
  );
}
