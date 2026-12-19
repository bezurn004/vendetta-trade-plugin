# Spec: in-game commands

- **Epics:** [core](../epics/core/README.md) (query commands, Phases 3 and 4) and [assisted trading](../epics/assisted-trading/README.md) (`/evot choose`, Phases A1 and A2)
- **Decisions:** [0013](../decisions/0013-in-game-query-commands.md) (commands and flags), [0015](../decisions/0015-assisted-trading.md) (rules for plotting and trading), [0017](../decisions/0017-rebrand-to-evo.md) (command names)
- **Status:** Query commands built in Phase 3 round 2 (plugin and back end 0.5.0), awaiting Blair's in-game test ([phase-3-testing.md](../epics/core/phase-3-testing.md#round-2-in-game-query-commands)). `/evot choose` and consignments are not built (assisted-trading epic). Examples show the intended output; numbers are made up. [How the built commands differ from the examples](#as-built-phase-3) is listed below.

## Goal

Answer the questions the web UI answers, from the chat line, without leaving the game: where to trade next, what this station pays, where an item is cheapest, what is stored where, and how much was made. Then, in the assisted-trading epic, turn a chosen answer into a **consignment**: a trade the plugin plots and helps carry out.

## Which command

Commands are split by domain ([decision 0017](../decisions/0017-rebrand-to-evo.md)):

| Command | Domain | Words |
|---|---|---|
| `/evo` | Core: the window, status, settings, connection, and what you own | `help`, `status`, `stock`, `ledger`, `more`, `sync`, `connect`, `disconnect`, `settings`, `set` |
| `/evot` | Trade | `routes`, `here`, `best`; later `choose`, `go`, `plan` |
| `/evom` | Mining | none yet |
| `/evos` | Missions | none yet |
| `/evod` | Debug, for testing and troubleshooting | `dump`, `ping`, `events` |

`/<command> help` lists that command's words. A word typed under the wrong command is not run; the answer names the right one (`/evo routes` says `routes is under /evot: /evot routes`). The old `/vtrade` stays for one release (0.6.x): it runs the word and names its new command. The back end's usage and hint lines use the new names.

## Rules for every command

- **Answers come from the back end.** The plugin sends the query over its connection (protocol v2) and prints the lines the back end sends back. If the back end is not connected, the command says `[EVO] back end not connected; try /evo connect` at once, and nothing else happens.
- **Short answers.** At most 10 lines per answer. When there are more, the last line says `... 14 more: /evo more`. `/evo more` prints the next 10 lines of the last answer.
- **Numbered results.** Lists that can be chosen from are numbered `[1]`, `[2]` and so on, and end with `Enter /evot choose <n> to accept`. The plugin keeps the last numbered list so `choose` can refer to it (see [How long a list stays choosable](#how-long-a-list-stays-choosable)).
- **Prices show their age.** A price older than 1 hour shows its age, for example `(5 h old)`. Prices older than the `max_price_age_days` setting (7 by default) are not used (see [Settings](#settings)).
- **Flags.** Each flag has a short and a long form (`-j 3` or `--jumps 3`). Flags can come in any order. An unknown flag, or a missing or invalid value, prints the command's usage line and does nothing else.
- **Not docked.** Commands that start "from here" use the station you are docked at, or, in space, the sector you are in. `here` needs you to be docked and says so if you are not.

### Flags shared by `routes`, `here` and `best`

| Flag | Meaning | Default | Phase |
|---|---|---|---|
| `-j N`, `--jumps N` | Only stations within N **systems** of here, N 0 or more. `-j 0` means this system only. | Whole known universe | 3 |
| `-l`, `--local` | Same as `-j 0`: this system only. In a system with only one station, the command fails with `-l needs at least two stations in this system; try -j 1`. | Off | 3 |
| `-s`, `--safe` | Leave out stations and sectors where your standing would get you shot, and Grayspace. Without `-s`, Grayspace and Serco space are still left out unless you allow them in settings, as today. | Off | 4 (needs the standings probe) |
| `-t tg`, `-t or`, `-t sc` | Trade goods, ores, or ship components. Several can be given: `-t tg,or`. | `tg` | 3 (`tg`, `or`), 4 (`sc`) |

## Query commands (core epic)

### `/evot routes`

The best trades starting near you for the ship you are flying: what to buy and where, where to sell it, and the profit for a full hold (or for what you have).

Flags: the shared ones, plus `-bl`, `--buy-local`: only goods bought at this station; goods you already own are left out.

What counts as a route:

- **Buy and sell:** buy at a station within range, sell at another. Units are what fits in your hold and what your credits pay for.
- **Goods you already own:** goods in your ship, or stored at this station, sold somewhere else. Their cost is what you paid (`unit_cost`), or 0 for mined ore, and the units are what you have. These are left out with `-bl`.

```
/evot routes -j 3 -t or
Routes within 3 systems (ores), hold 24 cu, 210,400 cr:
[1] Ishik Ore: own 24 here -> Ramarak Hold (Itan E-7), +12,500 (24 cu, 2 sys)
[2] Premium Carbonic Ore: buy Verasi Central 51 -> Kannik Hold 499, +10,750 (24 cu, 0 sys)
[3] Premium Aquean Ore: own 18 here -> Esta Outpost (Eo L-4), +6,500 (18 cu, 1 sys)
Enter /evot choose <n> to accept
```

Edge cases:

- **No data in range:** `No routes within 3 systems. Dock at more stations, or widen with -j.`
- **Hold is full of other cargo:** routes are worked out for the free space, and the header says `free 6 of 24 cu`.
- **No credits:** only routes for goods you own are shown, with a line `Not enough credits to buy; showing goods you own`.
- **Prices for the sell station are older than the limit:** that route is not shown; the last line says how many were skipped and why, as `/routes` does today.

### `/evot here`

What this station pays for the cargo in your ship, and the best place within range to sell each item instead. Needs you to be docked.

Flags: the shared ones, and `-a` (`--all`) to include your ship, weapons and equipment, which are left out by default because they are not trade goods.

```
/evot here
Kannik Hold pays for your cargo (24 cu):
[1] Silksteel x20: here 765 = 15,300 | best here
[2] Food x4: here 13 = 52 | Verasi Industrial 51 (+152, 1 sys)
Enter /evot choose <n> to accept
```

Edge cases:

- **Not docked:** `Dock first: /evot here shows what this station pays.`
- **Empty ship:** `Your ship carries no cargo. /evot routes suggests what to buy.`
- **Station does not buy an item:** the line says `here: not bought`, and the best place elsewhere.
- **Choosing a row:** makes a consignment to sell that item at the best place shown (a "sell" consignment: nothing to buy).

### `/evot best <item>`

The cheapest sellers and best payers for one item, within range.

Flags: the shared ones. `-t` is ignored here, since the item is named.

```
/evot best silksteel
Silksteel, within the whole known universe:
Cheapest: [1] Verasi Central 296 (8 h old)  [2] Aputik Outpost 301
Best pay: [3] Kannik Hold 765  [4] Verasi Industrial 765
Best trade: [5] buy Verasi Central, sell Kannik Hold, +469 per unit (0 sys)
Enter /evot choose <n> to accept
```

Edge cases:

- **Item names:** matching ignores case and accepts the start of a name (`best silk`). Several matches print them as a numbered list: `Did you mean: [1] Silksteel [2] Silk Fibre? /evot best <full name>`.
- **No match:** `No item called "silkstel". Check the spelling, or dock where it is sold so its name is recorded.`
- **Known item, no prices in range:** `No prices for Silksteel within 3 systems.`
- **Choosing a seller or payer row (1 to 4):** makes a consignment to buy there and sell at the best payer, or to sell what you own at that payer. Choosing the "best trade" row makes the full buy-and-sell consignment.

### `/evo stock`

What you own and where it is: ship and every station.

| Flag | Meaning | Default | Phase |
|---|---|---|---|
| `-l N`, `--limit N` | Show only N items (the largest stacks, unless sorted otherwise) | 10, with `/evo more` | 3 |
| `-t <type>` | `goods`, `ores`, `ships`, `weapons` (anything fitted to a ship, including batteries), `drops`, `misc`. Several: `-t goods,ores` | All | 4 (needs the item-class probe) |
| `-sn [asc\|desc]` | Sort by name | | 3 |
| `-sq [asc\|desc]` | Sort by quantity | `desc` (largest first) when no sort is given | 3 |

```
/evo stock -t ores -l 3
Ores you own (3 of 7):
Premium Ferric Ore x39 at Ramarak Hold (Itan E-7), worth 1,950
Scrap Metal x33 at Armand's Dilligence (Itan J-11), worth ?
Premium Silicate Ore x28 at Ramarak Hold (Itan E-7), worth 1,400
```

Edge cases: `-sn` and `-sq` together print `Choose one sort`. `worth ?` means no sell price is known for that item. Stock is as of the last inventory update; the header says `as of 2 h ago` when it is older than an hour, with a hint to use `/evo sync`.

### `/evo ledger`

Credits in and out over a period, by category.

| Flag | Meaning | Default | Phase |
|---|---|---|---|
| `-d N`, `--duration N` | The last N days (24-hour steps) | 1 | 3 |
| `-f <categories>`, `--filter` | Leave these categories out, for example `-f repairs,donations` | None | 4 |
| `-t`, `--time` | Totals only: gain or loss over the period, no list | Off | 3 |

Categories: **trade** (buying and selling goods; available now), **ships** (buying and selling ships and their fitted equipment), **repairs**, **ammo** (reloads), **missions** (rewards), **donations** (credits given or received with `/givemoney`, guild bank), **other** (any change the plugin cannot place). Every category beyond trade waits for the Phase 4 probe that shows which game events tell them apart.

```
/evo ledger -d 2
Last 2 days: +18,540 cr
Trade: +21,300 (6 sales, 4 buys; best Silksteel +12,194)
Repairs: -1,860   Ammo: -400   Other: -500
```

Edge case: a period with nothing recorded prints `Nothing recorded in the last 2 days.`

### As built (Phase 3)

Tested against the sample data in `backend/tests/test_queries.py`. Where the build differs from the examples above:

- **No "Enter /evot choose" line yet.** Lists are numbered, but `choose` arrives with the assisted-trading epic (Phase A1); until then the line would point at a command that does not exist.
- **Where goods are:** owned goods read `own 24 in your hold` (in the ship) or `own 24 here` (stored at this station). A buy route names the sell station's sector, `Kannik Hold (Verasi C-4)`, when it is in another system or the hop count is unknown.
- **Ages and hops:** a price older than an hour shows `(5 h old)` after it; in `here` the age goes inside the brackets: `Verasi Industrial (Verasi C-4) 51 (+152, 1 sys, 5 h old)`. `? sys` means neither the universe map nor your recorded jumps join the two systems.
- **Range:** `-j N` and `-l` count systems from where you are (the station you are docked at, or your sector), over the universe map's system links and the jumps you have recorded. `-l` and `-j` work the same in `here` and `best`. Without a known location they say `Where you are is not known yet: dock or jump once, then try again.`
- **Phase 4 flags** (`-s`, `-t sc`, `stock -t`, `ledger -f`) answer with one line saying they come in Phase 4, instead of the usage line.
- **Stock header:** `Your stock (3 of 7):` (no type filter yet), with `, as of 2 h ago; /evo sync to update` when the inventory is older than an hour.
- **Ledger:** `Trade:` is credits earned minus spent, `(1 sale, 1 buy; best NanoFeed +210)`; a `Profit on sales:` line follows when the purchase prices are known, and `Other:` for credit changes that are not trades. The other categories wait for Phase 4.
- **Unknown cargo size:** `routes` needs the ship's cargo size from the game; when it cannot be read it says `Your ship's cargo size is not known yet: dock once, then try again.`
- **Ship and equipment:** `here` lists trade goods only and ends with `Left out: 5 ship and equipment items (/evot here -a shows them).` An item counts as a trade good when it is in the seed list or a station sells it as merch; ships, weapons and equipment only ever appear in a station's sellable list. Added after the Phase 3 in-game tests.
- **Long answers:** the back end sends up to 60 lines; the plugin shows 10 at a time.
- **Settings:** `max_price_age_days`, `allow_grayspace` and `allow_serco` exist and are sent with each query. They are changed with `/evo set` for now; the settings window gets them with the assisted-trading settings. They are saved per PC (in `config.ini`), like the other settings, not per character yet.

## Consignments: `/evot choose` (assisted-trading epic)

A consignment is one chosen trade: an item, a quantity, a buy station (or "already owned, at X") and a sell station, with the prices it was chosen at. There is one active consignment per character. It is saved in the plugin's settings, so it survives `/lua ReloadInterface()`, logging off and the back end being down.

### Commands and flags

| Command | What it does | Phase |
|---|---|---|
| `/evot choose <n>` | Accept row n of the last list as the consignment. With no other flag it is **manual**: the plugin tracks it and reminds you, and you trade yourself. | A1 |
| `... -n`, `--nav` | Also plot the course: to the buy station first (if the goods are not yet in your ship), then to the sell station. | A1 |
| `... -ap`, `--auto-purchase` | Buy the goods when you dock at the buy station, after the checks below. | A2 |
| `... -as`, `--auto-sell` | Sell the consignment's goods when you dock at the sell station, after the checks below. | A2 |
| `... -aa`, `--auto-all` | Both `-ap` and `-as`. | A2 |
| `/evot choose` | Show the current consignment and its stage. | A1 |
| `/evot choose cancel` | Drop the consignment and clear the course it set. Goods already bought stay in your ship. | A1 |
| `/evot go` | Do the trade the plugin is offering right now (when a check stopped an automatic trade, or the consignment is manual and you want the plugin to do it). | A2 |

```
/evot choose 2 -n -aa
Consignment: 24 Premium Carbonic Ore, buy Verasi Central at 51 (max 54), sell Kannik Hold at 499.
Course set: Verasi E-14 -> Verasi C-4. Will buy and sell on docking.
```

### Stages

`chosen` → `loaded` (the goods are in your ship) → `delivered` (sold at the sell station) → finished, with a one-line summary and the profit in the ledger. A consignment for goods you already own starts at `chosen` and needs loading if they are in station storage.

### What happens when

| Situation | Behaviour |
|---|---|
| You choose while a consignment is active | Asks first: `This replaces your consignment (24 Silksteel to Kannik Hold). /evot go to confirm.` Nothing changes until you confirm. Goods already bought stay in your ship. |
| `choose 7` but the list had 3 rows | `No row 7 in the last list (3 rows).` |
| No list yet, or the list is too old | `Run a query first (routes, here or best), then choose.` See [below](#how-long-a-list-stays-choosable). |
| Chosen while in space | Allowed. With `-n` the course starts from where you are. |
| **You undock without the goods** (the example from the decision) | The plugin compares your hold with the consignment on undocking. None loaded: `Consignment: 0 of 24 Premium Carbonic Ore in your hold. Dock again to buy, or /evot choose cancel.` Some loaded: `12 of 24 loaded; the plan continues with 12.` The check runs 10 seconds after undocking (so goods loading at the last moment count), and warns once, not in every sector. The course stays as it was. |
| Undocked from the buy station and the goods are in the ship | Stage becomes `loaded`. With `-n`, the course is set to the sell station if it was not already. |
| You dock somewhere that is neither the buy nor the sell station | Nothing is traded. One reminder line: `Consignment: sell 24 Premium Carbonic Ore at Kannik Hold (Verasi C-4).` |
| Docked at the buy station, manual consignment | `Buy 24 Premium Carbonic Ore here at 51 (1,224 cr)? /evot go` |
| Docked at the buy station, `-ap` or `-aa`, checks pass | Buys, then prints `Bought 24 Premium Carbonic Ore at 51 (1,224 cr).` |
| Buy price is above the limit (the chosen price plus `trade_margin_pct`, 5% by default) | Does not buy: `Price is 58, above your limit 54. /evot go to buy anyway, or /evot choose cancel.` |
| Not enough credits or cargo space | Buys what fits and says so: `Bought 18 of 24 (cargo space).` With nothing possible: `Cannot buy: 0 cu free.` |
| The goods are in this station's storage (owned goods) | Loads them into the ship if the game allows it from a plugin (a Phase A2 probe item); otherwise reminds you to load them. |
| Docked at the sell station, `-as` or `-aa`, checks pass | Sells **only the consignment's units**, never other cargo of the same item: `Sold 24 Premium Carbonic Ore at 499 (11,976 cr), profit +10,752.` |
| Sell price fell below the limit (the chosen price minus the margin), or below what you paid | Does not sell: `Kannik Hold now pays 455, below your limit 474. /evot go to sell anyway.` |
| You buy or sell the goods by hand | The plugin sees the trade and moves the consignment on, the same as if it had done it. |
| You sell only part by hand | The consignment continues with what is left. |
| The goods are lost (ship destroyed, jettisoned) | `Consignment lost: 24 Premium Carbonic Ore are no longer in your ship.` The consignment ends; the loss shows in the ledger under other. |
| The back end is down | `choose`, the reminders and the automatic trades still work from the saved consignment. Only new queries need the back end. Records are sent later through the outbox as usual. |
| `/lua ReloadInterface()`, log off and on | The consignment is reloaded from the settings and its stage is checked against the inventory. |
| Another character logs in | Each character has its own consignment. |
| A trade is already in progress in the game | Waits for it to finish, then checks again. |

The plugin never undocks, flies, jumps or docks; with `-n` it only sets the course in the PDA ([decision 0015](../decisions/0015-assisted-trading.md)).

### How long a list stays choosable

A numbered list can be chosen from until the next query replaces it, or for `choose_list_minutes` (60 by default), or until you dock at another station, whichever comes first. The prices may have changed after that, so the plugin asks you to run the query again.

## Settings

Planned for Phase 4: range, item types, valid space and price age move to the back end as shared filters, set with `/evo set <filter>` or the settings window and shown with `/evo filters` ([shared-filters.md](shared-filters.md), decision 0016, Proposed). The table below is today's.

All adjustable values sit in the plugin's settings panel (`/evo` opens it) and can also be set with `/evo set <name> <value>`. They are saved per character.

| Setting | Meaning | Default |
|---|---|---|
| `max_price_age_days` | Hide prices older than this many days from routes and answers | 7 |
| `trade_margin_pct` | How far a live price may move from the chosen price before an automatic trade stops and asks | 5 |
| `choose_list_minutes` | How long a numbered list can be chosen from | 60 |
| `undock_check_seconds` | Delay before the "goods not in your hold" check after undocking | 10 |
| `allow_grayspace`, `allow_serco` | Include those spaces in routes | off |
| `assist_enabled` | Allow `choose -n`, `-ap`, `-as`, `-aa` and `go` (assisted-trading epic). When off, `choose` only tracks and reminds | off |

## Acceptance checks

- Every example above prints as shown (allowing for real numbers) against the sample data in tests.
- Each edge case in the tables has a plugin or back-end test.
- With the back end stopped, query commands fail at once with the message above, and `choose` still works on the saved consignment.

## Answered questions

Blair's answers (2026-12-15), now part of the spec above:

1. `-l` means this system. In a system with only one station it fails with a message.
2. `-j` accepts 0 and above.
3. Trade margin and every other adjustable value go in the settings panel ([Settings](#settings)).
4. A new `choose` asks for `/evot go` before replacing the active consignment.
5. Several consignments in a row (a loop) belong to Phase A3's plans: at each stop, docking offers the next leg, and the plugin plots and trades it only after you confirm.
