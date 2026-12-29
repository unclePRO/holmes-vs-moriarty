import type { ReactNode } from "react";
import type { Loaded } from "@shared/api/client";
import type { RunSummary } from "@shared/api/types";
import { Empty, ErrorBox, Loading } from "@shared/ui";
import "./details.css";

/** Every detail page needs a finished run and its data first. */
export function Gate<T>({ run, loaded, children }: { run: RunSummary | null; loaded: Pick<Loaded<T>, "data" | "error" | "reload">; children: (data: T) => ReactNode }) {
  if (run?.state !== "completed") return <div className="page"><Empty title={run?.state === "queued" || run?.state === "running" ? "HOLMES is still working" : "There is no finished run yet"}><p className="soft">The details show up here as soon as HOLMES has finished.</p></Empty></div>;
  if (loaded.data) return <div className="page">{children(loaded.data)}</div>;
  return <div className="page">{loaded.error ? <ErrorBox error={loaded.error} retry={loaded.reload} /> : <Loading />}</div>;
}
export const List = ({ items }: { items: string[] }) => <ul className="dots">{items.map(item => <li key={item}>{item}</li>)}</ul>;
