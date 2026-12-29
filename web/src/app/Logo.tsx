import type { Mode } from "./mode";

/** Two rivals cut from the same block: an H with a keyhole, and an M with horns. */
const MARK: Record<Mode, string> = {
  holmes: "M12 8h12v17h16V8h12a4 4 0 0 1 4 4v40a4 4 0 0 1-4 4H37l-2.2-11.2a7 7 0 1 0-5.6 0L27 56H12a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4Z",
  moriarty: "M8 26C3 17 5 8 12 3C11 10 13 15 19 17L32 33 45 17C51 15 53 10 52 3C59 8 61 17 56 26V52a4 4 0 0 1-4 4H44V32L32 47.5 20 32V56H12a4 4 0 0 1-4-4Z",
};
export const Logo = ({ mode, size = 32 }: { mode: Mode; size?: number }) =>
  <svg className="logo" width={size} height={size} viewBox="0 0 64 64" fill="currentColor" aria-hidden="true"><path fillRule="evenodd" d={MARK[mode]} /></svg>;
