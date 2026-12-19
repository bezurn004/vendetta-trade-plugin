import { createColumnHelper } from "@tanstack/react-table";
import { useMemo } from "react";
import { useApi, type S } from "../api/client";
import { Age } from "../components/Age";
import { Station } from "../components/Station";
import { Empty, ErrorBox, Loading } from "../components/Status";
import { TreeTable } from "../components/TreeTable";
import { credits } from "../lib/format";
import { useHash } from "../lib/router";

type Item = S["StockItem"];
type GoodsType = Item["type"];

export const TYPE_LABEL: Record<GoodsType, string> = {
  trade_goods: "Trade goods",
  ores: "Ores",
  gear: "Gear (ships, weapons, equipment)",
};

/** A row of the stock tree: a type of goods with totals, or one item. */
type Node = {
  id: string;
  type: GoodsType;
  item?: Item;
  name: string;
  quantity: number | null;
  cost: number | null;
  worth: number | null;
  children?: Node[];
};

/** Every word typed appears somewhere in the name, in any order:
 * "ore prem" finds "Premium Ferric Ore". */
export function nameMatches(name: string | null | undefined, search: string): boolean {
  const n = (name ?? "").toLowerCase();
  return search
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((w) => n.includes(w));
}

const worth = (i: Item) => (i.best_sell_price ?? 0) * (i.quantity ?? 0) || null;
const sum = (xs: (number | null)[]) =>
  xs.some((x) => x != null) ? xs.reduce<number>((a, x) => a + (x ?? 0), 0) : null;

/** Items grouped by type (trade goods, ores, gear), each group with totals. */
export function stockTree(items: Item[]): Node[] {
  return (Object.keys(TYPE_LABEL) as GoodsType[]).flatMap((type) => {
    // Largest quantities first within a group; the groups keep this order.
    const mine = items
      .filter((i) => i.type === type)
      .sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0));
    if (mine.length === 0) return [];
    const children = mine.map(
      (i): Node => ({
        id: `${type}:${i.inventory_id}`,
        type,
        item: i,
        name: i.item_name ?? "?",
        quantity: i.quantity,
        cost: i.unit_cost != null ? i.unit_cost * (i.quantity ?? 0) : null,
        worth: worth(i),
      }),
    );
    return [
      {
        id: type,
        type,
        name: TYPE_LABEL[type],
        quantity: sum(children.map((c) => c.quantity)),
        cost: sum(children.map((c) => c.cost)),
        worth: sum(children.map((c) => c.worth)),
        children,
      },
    ];
  });
}

const col = createColumnHelper<Node>();
const columns = [
  col.accessor("name", {
    header: "Item",
    cell: (c) =>
      c.row.original.item ? (
        c.getValue()
      ) : (
        <strong>
          {c.getValue()}{" "}
          <span className="muted small">({c.row.original.children?.length})</span>
        </strong>
      ),
  }),
  col.accessor("quantity", { header: "Qty", sortUndefined: "last" }),
  col.accessor((n) => n.item?.location.name, {
    id: "where",
    header: "Where",
    cell: (c) => (c.row.original.item ? <Station s={c.row.original.item.location} /> : null),
  }),
  col.accessor((n) => n.item?.unit_cost, {
    id: "paid",
    header: "Paid",
    cell: (c) => (c.row.original.item ? credits(c.getValue()) : null),
    sortUndefined: "last",
  }),
  col.accessor((n) => n.item?.sell_price_here, {
    id: "here",
    header: "Pays there",
    cell: (c) => (c.row.original.item ? credits(c.getValue()) : null),
    sortUndefined: "last",
  }),
  col.accessor((n) => n.item?.best_sell_price, {
    id: "best",
    header: "Best price",
    cell: (c) => (c.row.original.item ? credits(c.getValue()) : null),
    sortUndefined: "last",
  }),
  col.accessor((n) => n.item?.best_sell_at?.name, {
    id: "best_at",
    header: "Best at",
    cell: (c) => (c.row.original.item ? <Station s={c.row.original.item.best_sell_at} /> : null),
  }),
  col.accessor("worth", {
    header: "Worth",
    cell: (c) => credits(c.getValue()),
    sortUndefined: "last",
  }),
];

export function Stockpile() {
  const { query, set } = useHash();
  const search = query.get("q") ?? "";
  const res = useApi<S["StockpileResponse"]>("/stockpile");
  const d = res.data;
  const tree = useMemo(
    () => stockTree((d?.items ?? []).filter((i) => nameMatches(i.item_name, search))),
    [d?.items, search],
  );
  return (
    <section>
      <h1>Stockpile</h1>
      <ErrorBox error={res.error} />
      {res.isLoading && <Loading />}
      {d && !d.taken_at && (
        <Empty>
          No inventory recorded yet. Log in or dock with the plugin running, or type{" "}
          <code>/evo sync</code> in game.
        </Empty>
      )}
      {d?.taken_at && (
        <>
          <div className="tiles">
            <div className="tile">
              <div className="label">Paid</div>
              <div className="value">{credits(d.totals.cost)}</div>
            </div>
            <div className="tile">
              <div className="label">Worth at best prices</div>
              <div className="value">{credits(d.totals.value_at_best_price)}</div>
            </div>
            <div className="tile">
              <div className="label">As of</div>
              <div className="value">
                <Age at={d.taken_at} /> ago
              </div>
            </div>
          </div>
          {d.items.length === 0 ? (
            <Empty>Nothing owned, as of the last inventory.</Empty>
          ) : (
            <>
              <form className="filters" onSubmit={(e) => e.preventDefault()}>
                <label>
                  Search by name
                  <input
                    type="search"
                    value={search}
                    placeholder="for example: ore prem"
                    onChange={(e) => set({ q: e.target.value || undefined })}
                  />
                </label>
              </form>
              {tree.length === 0 ? (
                <Empty>Nothing you own matches "{search}".</Empty>
              ) : (
                <TreeTable
                  data={tree}
                  columns={columns}
                  getSubRows={(n) => n.children}
                  getRowId={(n) => n.id}
                  storageKey="stock"
                  label="stockpile"
                  countLabel={null}
                  expandAll={search.trim() !== ""}
                />
              )}
            </>
          )}
          <p className="muted small">
            Character {d.char}. "Paid" is what you paid per unit, when the game reports it.
          </p>
        </>
      )}
    </section>
  );
}
