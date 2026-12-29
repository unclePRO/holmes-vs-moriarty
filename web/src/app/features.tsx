import { Component, lazy, Suspense, type ComponentType, type ReactNode } from "react";
import { Empty, LinkButton, Loading, Page as Frame } from "@shared/ui";

// A feature is a folder with an index.tsx whose default export is the page. It is found by its folder name.
const found = import.meta.glob<{ default: ComponentType }>("../features/*/index.tsx");
export type Feature = "moriarty" | "reliability" | "investigation" | "memory" | "remediation" | "trust";
const pages = Object.fromEntries(Object.entries(found).map(([path, load]) => [path.split("/").at(-2)!, lazy(load)]));

class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div className="page"><Empty title="This page stopped working"><p className="soft">The rest of the app still works. Reload to try again.</p></Empty></div> : this.props.children;
  }
}

/** Shows the page of a feature folder. Without one it shows the built-in page (children), or says what is coming.
    One broken page must not take the whole app down. */
export function FeaturePage({ name, title, soon, children }: { name: Feature; title: string; soon?: string[]; children?: ReactNode }) {
  const Page = pages[name];
  if (!Page && children) return <Guard key={name}>{children}</Guard>;
  if (!Page) {
    return (
      <Frame title={title} about={soon?.[0]}>
        <Empty title="This page is being built"><p>When it is ready, you can:</p><ul className="dots">{soon?.slice(1).map(text => <li key={text}>{text}</li>)}</ul><LinkButton to="/attack" look="danger">Attack in the meantime</LinkButton></Empty>
      </Frame>
    );
  }
  return <Guard key={name}><Suspense fallback={<div className="page"><Loading /></div>}><Page /></Suspense></Guard>;
}
