# Spec: shared filters and tree layout

- **Epic:** [Core](../epics/core/README.md)
- **Components:** back end (database, API, query answers), web UI, plugin settings
- **Roadmap:** Core Phase 4, first part (see [phase-4.md](../epics/core/phase-4.md))
- **Status:** Proposed in [decision 0016](../decisions/0016-shared-filters-and-tree-layout.md); Blair answered the open questions 2026-12-17
- **Issues:** [#9](https://github.com/bezurn004/erums-virtual-organizer/issues/9) (this spec), [#16](https://github.com/bezurn004/erums-virtual-organizer/issues/16) (global filters), [#19](https://github.com/bezurn004/erums-virtual-organizer/issues/19) (tree layout), [#12](https://github.com/bezurn004/erums-virtual-organizer/issues/12) (routes grouped by item), [#13](https://github.com/bezurn004/erums-virtual-organizer/issues/13) (market stations collapse), [#14](https://github.com/bezurn004/erums-virtual-organizer/issues/14) (producer tree), [#15](https://github.com/bezurn004/erums-virtual-organizer/issues/15) (stock filters), [#17](https://github.com/bezurn004/erums-virtual-organizer/issues/17) (web filters to match `-l`, `-bl`, `-t`)

## Goal

Set once how far to look, which goods count, and which space is safe, and have every web page and every `/evo` command use the same answer. Show long lists as trees that start collapsed, so a page stays readable with 60+ stations and 170 goods in a 600 px window beside the game.

This came out of the [Phase 3 tests](../epics/core/phase-3-testing.md) (Tests 4, 5, 7, 9 and 10).

## Part 1: shared filters

### What can be filtered

| Filter | Meaning | Default | Today |
|---|---|---|---|
| `max_systems` | Only stations within N systems of where you are. Empty: the whole known universe. | empty | `-j N` per command, Max systems box per page |
| `max_jumps` | Only routes whose two stations are at most N recorded jumps apart. | empty | Max jumps box on the Routes page |
| `max_price_age_days` | Ignore prices older than this. | 7 | plugin setting, Price age box |
| `item_types` | Which kinds of goods count: `trade_goods`, `ores`, `gear` (ships, weapons, equipment). Item drops (`drops`: scrap metal, hive parts) join once the Phase 4 item-class probe can tell them apart. | `trade_goods`, `ores` | `-t tg,or`; gear filtered on the dock panel only |
| `spaces` | Which spaces may hold a station you trade at: any of `Itani`, `Serco`, `UIT`, `Grayspace`. "Safe space only" is the three nation spaces without Grayspace. Systems in a space that is switched off are left out of every search. | all four | `allow_grayspace`, `allow_serco` (both off) |
| `exclude_systems` | Systems where you do not trade, by name. Every station in them is left out. Travel through them is not blocked: most systems are joined in a line, so there is usually no way around. | none | none |
| `exclude_stations` | Stations where you do not trade, for example one whose faction would shoot you. | none | none |
| `exclude_items` | Goods never suggested (for example ones you cannot carry). | none | none |

`spaces` replaces `allow_grayspace` and `allow_serco`. All spaces are allowed by default; each character switches off what they want. Once the plugin can read faction standings (Phase 4 probe), stations the character cannot dock at will be left out automatically, on top of these filters. The dock panel's rule from Phase 3 stays: docked in a space that is switched off, routes from here include that space, with a box to leave it out.

How an item's type is decided: `ores` = the seed class `Ores`; `trade_goods` = any other item in the seed list or sold by a station as merch; `gear` = everything else in your inventory (the Phase 3 `trade_good` rule). The probe in Phase 4 replaces this with the game's own item classes.

"Safe for your standings" (`-s`) is not part of this spec: it needs the standings probe and stays a Phase 4 flag on top of these filters.

### Where they are kept

The back end keeps one set of filters per character in a new `preferences` table (Alembic migration): `char` (primary key), the filters as JSON, and `updated_at`. A character with no row uses the defaults above. The filters are a preference, not recorded game data, so this is the first table the API writes to (see the decision record).

- **API:** `GET /preferences?char=` returns the filters (stored or default) and `updated_at`. `PUT /preferences?char=` replaces them, after checking each value. Changes are sent on `WS /live` as `{"type": "preferences"}`, so an open page refreshes.
- **Every analysis endpoint** (`/routes`, `/prices/latest`, `/producer-map`, `/stockpile`, `/items`, `/stations/{id}`) applies the stored filters by default. A query parameter overrides one filter for that request (`max_systems=2`), and `filters=none` turns them all off. Each answer gains `filters`: what was applied, and which values came from the request.
- **In game:** query answers use the stored filters; a command flag overrides one for that command (`-j 2`, `-t or`). The plugin stops keeping `max_price_age_days`, `allow_grayspace` and `allow_serco` itself.

### Changing them

- **Web UI:** a filter bar under the page tabs on every page shows the active filters in one line (`Within 3 systems · trade goods, ores · Itani, UIT · 7 days`). Clicking it opens a panel with every filter, saved with a Save button. A page's own boxes (cargo size, sort order, a one-off Max systems) change only that page and are kept in its address, as now; a "Reset to my filters" link clears them.
- **In game, by command:** `/evo filters` prints the stored filters. `/evo set <filter> <value>` changes one, for example `/evo set max_systems 3`, `/evo set spaces Itani,UIT`, `/evo set exclude_systems +Latos` or `/evo set exclude_stations +"Latos M-7"` (`+` adds, `-` removes). These are query messages (protocol v2, new names `filters` and `set_filter`), answered by the back end like the other queries. Plugin-only settings (`assist_enabled`, `trade_margin_pct` and the like) stay in the plugin.
- **In game, in the settings window:** a Filters section shows the values the back end last sent and changes them through the same query. While the back end is down the section is read-only and says why. Query commands need the back end anyway, so nothing is lost.

### Older plugins

Plugin 0.5.x keeps sending `max_price_age_days`, `allow_grayspace` and `allow_serco` in the query context. The back end accepts and ignores them; the stored filters (or the defaults) decide. With an old plugin, `/evo filters` and `/evo set` are missing, so filters are changed in the web UI.

## Part 2: tree layout

### One component

A shared `TreeTable` component in `web/src/components/`: a table whose rows can hold child rows, built on TanStack Table's row expanding. It is used by every page below, so they look and behave alike. The Market page's children are whole price tables, so it uses the same toggle, Expand/Collapse all and remembered open state (`useStoredExpanded`) on collapsible station sections instead of table rows.

- A group row shows a [+] or [−], its summary columns, and a count (`+ 6 more routes`). Clicking the row or pressing Enter or Space toggles it. It carries `aria-expanded`, so screen readers and the tests can find it.
- Groups start collapsed. "Expand all" and "Collapse all" sit above each tree.
- What is open is kept per page in the browser's local storage, so it stays while browsing and after a reload, but not in the address (the address keeps filters only).
- Live updates (`WS /live`) keep open groups open.

### Pages

| Page | Group row | Children | Issue |
|---|---|---|---|
| **Routes** | One row per item: its best route. | The item's other routes, best first. | [#12](https://github.com/bezurn004/erums-virtual-organizer/issues/12) |
| **Market** (built) | One section per station: name, location, number of prices, age of the newest. | The station's price table, as today. | [#13](https://github.com/bezurn004/erums-virtual-organizer/issues/13) |
| **Producers** (built) | One row per item, with the counts per class (`P 2 · $+ 1 · S 4 · B 9`). | Up to four class groups (produces, sells, pays a premium, buys); opening one lists its stations with their price: what the station charges, or what it pays when it does not make the item. | [#14](https://github.com/bezurn004/erums-virtual-organizer/issues/14) |
| **Stock** (built; in-game `stock -t` waits for the probe) | One row per type of goods (trade goods, ores, gear; drops after the probe), with totals. | The items, as today. A text box above it filters by part of a name, in any order of words (`ore prem` finds "Premium Ferric Ore"). | [#15](https://github.com/bezurn004/erums-virtual-organizer/issues/15) |
| **Dock panel** | Best trades from here: one row per item, as on Routes. Cargo stays flat (it is short). | | |

**Route order ([#12](https://github.com/bezurn004/erums-virtual-organizer/issues/12), built).** Items are ranked by the profit of their best route (per hold, or the page's sort). Within an item, routes are ordered by profit, then by how close the buy station is to you (systems, then jumps), then by how close the sell station is to the buy station. The API returns this order (`group=item` on `/routes` returns `items: [{item, best, routes: [...]}]`), so the page and `/evot routes` agree. Built: `routes` in each group includes the best route first; "close to you" uses `near_sector`, or else where you were last seen; `limit` counts items. `/evot routes` still lists single routes; grouping its answer comes with the in-game filter work.

### Routes page filters to match the commands ([#17](https://github.com/bezurn004/erums-virtual-organizer/issues/17))

The Routes page gains three boxes, equal to the in-game flags: "This system only" (`-l`), "Buy at the station I'm docked at" (`-bl`, uses `from_station`) and the item types (`-t`, from the shared filters). With the same values, page and command list the same routes in the same order. Built as `/routes` parameters `this_system`, `buy_here` (the station you are docked at, from your newest dock) and `types` (in-game codes `tg`, `or`, `sc`; the page offers `tg` and `or` until ship components arrive with the probe). The command fills cargo and credits from the game (free hold, credits on hand); on the page they are the Cargo and Credits boxes, so set those to compare. `tests/test_queries.py` checks that the two agree on the sample data. Until the shared filters exist, no type ticked on the page means every type, while the command defaults to trade goods.

## Acceptance checks

- Saving a filter in the web UI changes the next `/evot routes` answer, and `/evo set` changes an open page within a few seconds, without a reload.
- A command flag or a page box overrides a stored filter only for that answer; `filters=none` and an empty `preferences` table give today's results.
- An old plugin (0.5.0) still gets answers, using the stored filters.
- With the default filters (all spaces, whole universe), Grayspace and Serco stations appear in routes; switching a space off removes its systems at any range.
- Every tree opens and closes with mouse and keyboard, starts collapsed, and remembers what was open after a reload.
- The Producers page fits a 600 px window, and every station for an item is two clicks away.
- The Routes page with `-l`, `-bl` and `-t` set the same way as a command lists the same routes as the command (a back-end test compares the two on the sample data).

## Answered questions

Blair, 2026-12-17:

1. **Per character or per PC?** Per character.
2. **Do excluded systems block travel through them?** No. Most systems are joined in a line, so blocking travel is rarely possible. Excluding only stops trading, at a whole system or a single station (`exclude_stations` added for this). Expected to be a rare edge case.
3. **Default spaces?** All four: Itani, Serco, UIT and Grayspace. The character filters out what they want. When faction standings are tracked, stations the character cannot dock at are left out automatically.
4. **Default range?** The whole known universe. The space filter takes precedence: systems in a switched-off space are left out at any range.
