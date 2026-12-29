import { Component, lazy, Suspense, type ComponentType, type ReactNode } from "react";
import { Empty, Loading } from "@shared/ui";

// A feature is a folder with an index.tsx whose default export is the page. It is found by its folder name.
const found = import.meta.glob<{ default: ComponentType }>("../features/*/index.tsx");
export type Feature = "moriarty" | "reliability" | "investigation" | "memory" | "remediation" | "trust";
const pages = Object.fromEntries(Object.entries(found).map(([path, load]) => [path.split("/").at(-2)!, lazy(load)]));

export const isReady = (name: Feature) => name in pages;

class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div className="page"><Empty title="This page stopped working"><p className="soft">The rest of the app still works. Reload to try again.</p></Empty></div> : this.props.children;
  }
}

/** One broken page must not take the whole app down. */
export function FeaturePage({ name, title }: { name: Feature; title: string }) {
  const Page = pages[name];
  if (!Page) return <div className="page"><Empty title={`${title} is not connected yet`}><p className="soft">{import.meta.env.DEV ? `Add web/src/features/${name}/index.tsx and it appears here.` : "This part of the app is still being built."}</p></Empty></div>;
  return <Guard key={name}><Suspense fallback={<div className="page"><Loading /></div>}><Page /></Suspense></Guard>;
}
