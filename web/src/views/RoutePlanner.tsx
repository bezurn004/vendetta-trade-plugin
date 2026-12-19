import { createColumnHelper, type Row } from "@tanstack/react-table";
import { useMemo } from "react";
import { ApiError, useApi, type S } from "../api/client";
import { Price } from "../components/Age";
import { TreeTable } from "../components/TreeTable";
import { Station } from "../components/Station";
import { Empty, ErrorBox, Loading } from "../components/Status";
import { credits } from "../lib/format";
import { buildHash, useHash } from "../lib/router";

const col = createColumnHelper<S["Route"]>();

export const routeColumns = [
  col.accessor("item_name", {
    header: "Item",
    // Child rows are more routes for the same item: the name is on the group row.
    cell: (c) =>
      c.row.depth > 0 ? null : (
        <a href={buildHash("history", { item: String(c.row.original.item_type_id) })}>
          {c.getValue()}
        </a>
      ),
  }),
  col.accessor("profit_per_hold", {
    header: "Per hold",
    cell: (c) => <strong>{credits(c.getValue())}</strong>,
  }),
  col.accessor((r) => r.buy_at.name, {
    id: "buy_at",
    header: "Buy at",
    cell: (c) => <Station s={c.row.original.buy_at} />,
  }),
  col.accessor("buy_price", {
    header: "Buy",
    cell: (c) => (
      <Price
        value={c.getValue()}
        hours={c.row.original.buy_at.price_age_hours}
        source={c.row.original.buy_at.price_source}
      />
    ),
  }),
  col.accessor((r) => r.sell_at.name, {
    id: "sell_at",
    header: "Sell at",
    cell: (c) => <Station s={c.row.original.sell_at} />,
  }),
  col.accessor("sell_price", {
    header: "Sell",
    cell: (c) => (
      <Price
        value={c.getValue()}
        hours={c.row.original.sell_at.price_age_hours}
        source={c.row.original.sell_at.price_source}
      />
    ),
  }),
  col.accessor("profit_per_unit", { header: "Per unit", cell: (c) => credits(c.getValue()) }),
  col.accessor("units", { header: "Units" }),
  col.accessor("capital", { header: "Capital", cell: (c) => credits(c.getValue()) }),
  col.accessor("jumps", {
    header: "Jumps",
    cell: (c) => c.getValue() ?? <span title="no recorded path">?</span>,
    sortUndefined: "last",
  }),
  col.accessor("systems", {
    header: "Systems",
    cell: (c) => c.getValue() ?? <span title="no recorded path">?</span>,
    sortUndefined: "last",
  }),
];

type Route = S["Route"];

const routeKey = (r: Route) => `${r.buy_at.station_id}>${r.sell_at.station_id}`;

/** Routes grouped by item (/routes?group=item): one row per item, its best
 * route, opening to the item's other routes. Falls back to a flat list. */
export function RouteTree({
  data,
  storageKey,
  label,
}: {
  data: S["RoutesResponse"];
  storageKey: string;
  label: string;
}) {
  const { rows, children } = useMemo(() => {
    const children = new Map<Route, Route[]>();
    const rows = data.items
      ? data.items.map((g) => {
          children.set(g.best, g.routes.slice(1));
          return g.best;
        })
      : data.routes;
    return { rows, children };
  }, [data]);
  return (
    <TreeTable
      data={rows}
      columns={routeColumns}
      getSubRows={(r) => children.get(r)}
      getRowId={(r: Route, _i: number, parent?: Row<Route>) =>
        parent ? `${parent.id}:${routeKey(r)}` : `${r.item_type_id}`
      }
      storageKey={storageKey}
      label={label}
      countLabel={(n) => `+ ${n} more route${n === 1 ? "" : "s"}`}
    />
  );
}

/** The in-game -t codes the page offers (sc, ship components, comes with the Phase 4 probe). */
const TYPES = [
  ["tg", "Trade goods"],
  ["or", "Ores"],
] as const;

const FIELDS = [
  ["cargo_cu", "Cargo (cu)", "your ship"],
  ["credits", "Credits", "no limit"],
  ["max_jumps", "Max jumps", "any"],
  ["max_systems", "Max systems", "any"],
  ["max_age_days", "Price age (days)", "7"],
  ["limit", "Items shown", "20"],
] as const;

export function RoutePlanner() {
  const { query, set } = useHash();
  const q = (k: string) => query.get(k) ?? undefined;
  // TanStack Query compares these by value, so a new object each render is fine.
  const params = {
    cargo_cu: q("cargo_cu"),
    credits: q("credits"),
    max_jumps: q("max_jumps"),
    max_systems: q("max_systems"),
    max_age_days: q("max_age_days"),
    limit: q("limit"),
    sort: q("sort") ?? "hold",
    group: "item",
    allow_grayspace: q("allow_grayspace"),
    allow_serco: q("allow_serco"),
    from_station: q("from_station"),
    this_system: q("this_system"),
    buy_here: q("buy_here"),
    types: q("types"),
  };
  // Item types as the in-game -t flag; none ticked means every type.
  const types = new Set((q("types") ?? "").split(",").filter(Boolean));
  const toggleType = (code: string, on: boolean) => {
    const next = new Set(types);
    if (on) next.add(code);
    else next.delete(code);
    set({ types: [...TYPES.map(([c]) => c)].filter((c) => next.has(c)).join(",") || undefined });
  };
  const res = useApi<S["RoutesResponse"]>("/routes", params);
  const needsCargo =
    res.error instanceof ApiError &&
    res.error.status === 422 &&
    res.error.detail.includes("cargo_cu");
  const skipped = res.data
    ? Object.entries(res.data.skipped).filter(([, n]) => n > 0)
    : [];

  return (
    <section>
      <h1>Route planner</h1>
      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        {FIELDS.map(([key, label, placeholder]) => (
          <label key={key}>
            {label}
            <input
              type="number"
              min={0}
              name={key}
              value={q(key) ?? ""}
              placeholder={placeholder}
              onChange={(e) => set({ [key]: e.target.value || undefined })}
            />
          </label>
        ))}
        <label>
          Sort by
          <select value={params.sort} onChange={(e) => set({ sort: e.target.value })}>
            <option value="hold">profit per hold</option>
            <option value="unit">profit per unit</option>
            <option value="cu">profit per cu</option>
            <option value="jump">profit per jump</option>
          </select>
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={q("allow_grayspace") === "true"}
            onChange={(e) => set({ allow_grayspace: e.target.checked ? "true" : undefined })}
          />
          Grayspace
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={q("allow_serco") === "true"}
            onChange={(e) => set({ allow_serco: e.target.checked ? "true" : undefined })}
          />
          Serco space
        </label>
      </form>
      <form className="filters" onSubmit={(e) => e.preventDefault()} aria-label="like the command">
        <label className="check" title="Like /evot routes -l">
          <input
            type="checkbox"
            checked={q("this_system") === "true"}
            onChange={(e) => set({ this_system: e.target.checked ? "true" : undefined })}
          />
          This system only
        </label>
        <label className="check" title="Like /evot routes -bl">
          <input
            type="checkbox"
            checked={q("buy_here") === "true"}
            onChange={(e) => set({ buy_here: e.target.checked ? "true" : undefined })}
          />
          Buy at the station I'm docked at
        </label>
        {TYPES.map(([code, label]) => (
          <label key={code} className="check" title={`Like /evot routes -t ${code}`}>
            <input
              type="checkbox"
              checked={types.has(code)}
              onChange={(e) => toggleType(code, e.target.checked)}
            />
            {label}
          </label>
        ))}
        <span className="muted small">
          {types.size === 0 ? "all item types" : ""} (as <code>-l</code>, <code>-bl</code>,{" "}
          <code>-t</code>)
        </span>
      </form>

      {params.from_station && (
        <p className="small">
          Buying at station {params.from_station} only.{" "}
          <button type="button" className="link" onClick={() => set({ from_station: undefined })}>
            Show all
          </button>
        </p>
      )}
      {needsCargo ? (
        <Empty>
          Enter your cargo space above, or dock once with the plugin running so your ship's
          size is recorded.
        </Empty>
      ) : (
        <ErrorBox error={res.error} />
      )}
      {res.isLoading && <Loading />}
      {res.data && (
        <>
          <p className="muted small">
            {res.data.params.cargo_cu} cu hold
            {res.data.params.credits != null
              ? `, ${credits(res.data.params.credits)} cr`
              : ", no credit limit"}
            {skipped.length > 0 &&
              ` · left out: ${skipped.map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ")}`}
          </p>
          {res.data.routes.length === 0 ? (
            <Empty>
              No profitable routes with these filters. Dock at more stations to record their
              prices, or widen the filters.
            </Empty>
          ) : (
            <RouteTree data={res.data} storageKey="routes" label="routes" />
          )}
        </>
      )}
    </section>
  );
}
