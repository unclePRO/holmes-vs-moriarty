import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link } from "react-router";
import type { ApiError } from "../api/client";
import type { Tone } from "../words";

/** Every page starts with this. Say in one plain sentence what the page is for. */
export function Page({ title, about, actions, children }: { title: string; about?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  useEffect(() => { document.title = `${title} | HOLMES`; }, [title]);
  return (
    <div className="page">
      <header className="page-head">
        <div><h1>{title}</h1>{about && <p>{about}</p>}</div>
        {actions && <div className="row">{actions}</div>}
      </header>
      {children}
    </div>
  );
}

export const Panel = ({ title, children }: { title?: string; children: ReactNode }) => <section className="panel">{title && <h2>{title}</h2>}{children}</section>;

type Look = "main" | "danger" | "approve" | "";
export const Button = ({ look = "", className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { look?: Look }) =>
  <button type="button" {...rest} className={`button ${look} ${className}`} />;
export const LinkButton = ({ to, look = "", children }: { to: string; look?: Look; children: ReactNode }) => <Link to={to} className={`button ${look}`}>{children}</Link>;

/** Pass one of the labels from shared/words.ts, so the same state has the same words and colour everywhere. */
export const Status = ({ label }: { label: { text: string; tone: Tone } }) => <span className={`status ${label.tone}`}>{label.text}</span>;

/** Unknown values are shown as "Unknown". */
export function Facts({ items }: { items: [string, ReactNode][] }) {
  return <dl className="facts">{items.map(([name, value]) => <div key={name} style={{ display: "contents" }}><dt>{name}</dt><dd className="wrap">{value ?? "Unknown"}</dd></div>)}</dl>;
}

export const Loading = ({ what = "Loading" }: { what?: string }) => <p className="soft" role="status">{what}…</p>;
export const Notice = ({ tone, children }: { tone?: "bad" | "wait"; children: ReactNode }) => <div className={`notice ${tone ?? ""}`} role={tone === "bad" ? "alert" : undefined}>{children}</div>;

export function ErrorBox({ error, retry }: { error: ApiError; retry?: () => void }) {
  return <Notice tone="bad"><div className="row spread"><span>{error.message}</span>{retry && <Button onClick={retry}>Try again</Button>}</div></Notice>;
}

export const Empty = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) =>
  <section className="panel empty"><h2>{title}</h2>{children}{action}</section>;

/** Text from logs, code or patches. Set diff to colour added and removed lines. */
export function Code({ text, diff, label }: { text: string; diff?: boolean; label: string }) {
  return (
    <pre className="code" tabIndex={0} role="region" aria-label={label}>
      {diff ? text.split("\n").map((row, index) => <span key={index} className={/^\+(?!\+\+)/.test(row) ? "added" : /^-(?!--)/.test(row) ? "removed" : ""}>{row + "\n"}</span>) : text}
    </pre>
  );
}

/** For a step that cannot be undone. Escape and Cancel both close it. */
export function Dialog({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open) box.current?.showModal(); else box.current?.close(); }, [open]);
  return <dialog ref={box} onClose={onClose} aria-label={title}><div className="stack"><h2>{title}</h2>{open && children}</div></dialog>;
}
