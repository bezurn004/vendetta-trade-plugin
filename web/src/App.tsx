import { useApi, type S } from "./api/client";
import { useLive, type LiveStatus } from "./lib/live";
import { buildHash, useHash } from "./lib/router";
import { DockPanel } from "./views/DockPanel";
import { Ledger } from "./views/Ledger";
import { MarketBoard } from "./views/MarketBoard";
import { PriceHistory } from "./views/PriceHistory";
import { ProducerMap } from "./views/ProducerMap";
import { RoutePlanner } from "./views/RoutePlanner";
import { Stockpile } from "./views/Stockpile";

export const PAGES = [
  ["", "Dock", DockPanel],
  ["routes", "Routes", RoutePlanner],
  ["market", "Market", MarketBoard],
  ["history", "History", PriceHistory],
  ["producers", "Producers", ProducerMap],
  ["stock", "Stock", Stockpile],
  ["ledger", "Ledger", Ledger],
] as const;

const LIVE_TEXT: Record<LiveStatus, string> = {
  connecting: "connecting",
  live: "live",
  offline: "offline",
};

export function App() {
  const { page } = useHash();
  const live = useLive();
  const health = useApi<S["Health"]>("/health");
  const current = PAGES.find(([p]) => p === page) ?? PAGES[0];
  const View = current[2];

  return (
    <>
      <header>
        <a className="brand" href="#/" title="Erum's Virtual Organizer">
          EVO
        </a>
        <nav>
          {PAGES.map(([p, label]) => (
            <a key={p} href={buildHash(p)} aria-current={p === current[0] ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <span
          className={`live live-${live}`}
          title={
            live === "live"
              ? "Updates arrive as you play"
              : "Not receiving live updates; pages refresh when you reload"
          }
        >
          ● {LIVE_TEXT[live]}
        </span>
      </header>
      <main>
        <View />
      </main>
      <footer className="muted small">
        {health.data ? `back end ${health.data.version}` : "back end not reachable"} ·{" "}
        <a href="/docs">API docs</a>
      </footer>
    </>
  );
}
