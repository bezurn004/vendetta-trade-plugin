import {
  flexRender,
  getCoreRowModel,
  getExpandedRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type ExpandedState,
  type Row,
  type SortingState,
} from "@tanstack/react-table";
import { useEffect, useState, type KeyboardEvent, type MouseEvent } from "react";

const STORE = "evo.tree.";

/** What is open in a tree, by row id, kept in local storage per page. */
export function useStoredExpanded(storageKey: string) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE + storageKey) ?? "{}");
      return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
    } catch {
      return {};
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(STORE + storageKey, JSON.stringify(expanded));
    } catch {
      // Storage full or blocked: the tree still works, it just forgets.
    }
  }, [storageKey, expanded]);
  return [expanded, setExpanded] as const;
}

/**
 * A sortable table whose rows can hold child rows (docs/specs/shared-filters.md,
 * part 2). Groups start collapsed; click a group row, or press Enter or Space
 * on it, to open it. What is open is remembered per page (storageKey), also
 * across reloads and live updates, as long as getRowId gives stable ids.
 */
export function TreeTable<T>({
  data,
  columns,
  getSubRows,
  getRowId,
  storageKey,
  label,
  countLabel = (n) => `+ ${n} more`,
  initialSort = [],
  expandAll = false,
}: {
  data: T[];
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  columns: ColumnDef<T, any>[];
  getSubRows: (row: T) => T[] | undefined;
  getRowId: (row: T, index: number, parent?: Row<T>) => string;
  storageKey: string;
  label?: string;
  /** The note beside a closed group, from its number of child rows; null for none. */
  countLabel?: ((n: number) => string) | null;
  initialSort?: SortingState;
  /** Show every group open (for example while a search is typed), without
   * changing what is remembered. */
  expandAll?: boolean;
}) {
  const [sorting, setSorting] = useState<SortingState>(initialSort);
  const [expanded, setExpanded] = useStoredExpanded(storageKey);
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data,
    columns,
    state: { sorting, expanded: expandAll ? true : expanded },
    onSortingChange: setSorting,
    onExpandedChange: (u) =>
      setExpanded((old) => {
        const next: ExpandedState = typeof u === "function" ? u(old) : u;
        return next === true ? {} : next;
      }),
    getSubRows,
    getRowId,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getExpandedRowModel: getExpandedRowModel(),
  });
  // Every row that can open, at any depth, for Expand all.
  const groups: Row<T>[] = [];
  const walk = (rows: Row<T>[]) =>
    rows.forEach((r) => {
      if (r.getCanExpand()) groups.push(r);
      walk(r.subRows);
    });
  walk(table.getCoreRowModel().rows);

  const toggle = (row: Row<T>) => (e: MouseEvent | KeyboardEvent) => {
    if (expandAll) return;
    // Links and buttons inside a row keep their own meaning.
    if ((e.target as HTMLElement).closest("a, button, input, select")) return;
    if ("key" in e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
    }
    row.toggleExpanded();
  };

  return (
    <>
      {groups.length > 0 && !expandAll && (
        <p className="tree-tools small">
          <button
            type="button"
            className="link"
            onClick={() => setExpanded(Object.fromEntries(groups.map((r) => [r.id, true])))}
          >
            Expand all
          </button>{" "}
          ·{" "}
          <button type="button" className="link" onClick={() => setExpanded({})}>
            Collapse all
          </button>
        </p>
      )}
      <div className="table-wrap">
        <table aria-label={label} className="tree">
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sorted = h.column.getIsSorted();
                  return (
                    <th
                      key={h.id}
                      onClick={
                        h.column.getCanSort() ? h.column.getToggleSortingHandler() : undefined
                      }
                      className={h.column.getCanSort() ? "sortable" : undefined}
                      aria-sort={
                        sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined
                      }
                    >
                      {flexRender(h.column.columnDef.header, h.getContext())}
                      {sorted === "asc" ? " ▲" : sorted === "desc" ? " ▼" : ""}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => {
              const canExpand = row.getCanExpand();
              const open = row.getIsExpanded();
              const more = row.subRows.length;
              return (
                <tr
                  key={row.id}
                  className={
                    [row.depth > 0 && "tree-child", canExpand && "tree-group"]
                      .filter(Boolean)
                      .join(" ") || undefined
                  }
                  aria-expanded={canExpand ? open : undefined}
                  tabIndex={canExpand && !expandAll ? 0 : undefined}
                  onClick={canExpand ? toggle(row) : undefined}
                  onKeyDown={canExpand ? toggle(row) : undefined}
                >
                  {row.getVisibleCells().map((cell, i) => (
                    <td
                      key={cell.id}
                      style={i === 0 && row.depth > 0 ? { paddingLeft: 8 + row.depth * 20 } : undefined}
                    >
                      {i === 0 && (
                        <span className="tree-toggle" aria-hidden="true">
                          {canExpand ? (open ? "−" : "+") : ""}
                        </span>
                      )}
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      {i === 0 && canExpand && countLabel && (
                        <span className="tree-count muted small">
                          {open ? `${more + 1} in all` : countLabel(more)}
                        </span>
                      )}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
