# How EVO compares with community trade and mining plugins

Researched 2026-12-18. Sources: the Trade Assistant 2.1.1 download (main.lua, CHANGELOG, LICENSE), the [VOUPR plugin list](https://voupr.spenced.com/list.php), and Vendetta Online forum threads. What came of it: issues [#39](https://github.com/bezurn004/erums-virtual-organizer/issues/39), [#40](https://github.com/bezurn004/erums-virtual-organizer/issues/40), [#41](https://github.com/bezurn004/erums-virtual-organizer/issues/41), [#42](https://github.com/bezurn004/erums-virtual-organizer/issues/42), [#43](https://github.com/bezurn004/erums-virtual-organizer/issues/43), [#44](https://github.com/bezurn004/erums-virtual-organizer/issues/44), [#45](https://github.com/bezurn004/erums-virtual-organizer/issues/45), [#46](https://github.com/bezurn004/erums-virtual-organizer/issues/46).

## Trade Assistant 2.1.1 (TA2) in short

- One Lua file, about 990 lines, no outside parts. Original by Mad Miner Moda (2014), rewritten and fixed by Snib (2022). About 15 users on VOUPR; the older "Trade Assist" 1.x has about 36.
- **Data:** a table of goods keyed by item type ID, then by station ID: station's buy price, sell price, crystal price (`price2`), plus item name, type, cu and kg. Saved with `SaveSystemNotes` under one fixed ID so several characters can share it. Only the latest price is kept, no history.
- **Capture:** `ENTERED_STATION` and `STATION_UPDATE_PRICE` read station merch and `StationSellableInventoryPairs`. `SYSTEM_BEST_PRICE` triggers a call to `GetBestPriceInfoOfItem(itemid)`, which TA2 reads as **four values: best price and location in this system, and best price and location in the whole universe**. It divides by stack quantity and stores both as station prices. It also records `IsDynamicEconomyStation()` and skips capital ships (`GetStationType()`), and removes items a station no longer sells.
- **In-game GUI (iup):** Trade Goods tab (pick an item, see every known station's prices; double-click a row to set the nav destination with `NavRoute.SetFinalDestination`), Stations tab (pick a buy station and a sell station, see profitable goods and profit per cu; preselects the current station and the next hop of your nav route; swap button for the return trip). Fullscreen mode, larger margins on mobile.
- **`/ta target_print`:** when you target a cargo crate, or scan a ship's cargo (`TARGET_CHANGED`, `TARGET_SCANNED`), it prints the best known sell price on the HUD (this sector, then this system, then anywhere), colour-coded by credits per cu (red under 2000, orange, yellow, green, spring green over 7500). Credited to the Catalog plugin.
- **Not there:** price history, ledger, stockpile across stations, multi-hop or jump-aware routes, analysis outside the game, tests.

## Other community plugins worth knowing

| Plugin | What it does | Relevance |
|---|---|---|
| Catalog | Records item prices and stats; shows the estimated value of a targeted stack | Origin of the target-value idea |
| bestsell / buyall | Finds the best profit per cu in your cargo; buys one of every trade item | Small helpers; buyall automates buying |
| Max Profit | Adds a button to the sell dialog that finds the quantity giving the most profit | Ties into price-recovery work in Phase 4 |
| AutoSell, Plod | AutoSell sells listed items on docking; Plod plots courses and buys and unloads cargo between two stations ("everything but the flying") | Shows the game allows trade automation; our assisted-trading epic sits close to Plod, behind `assist_enabled` |
| TGFT_Utilities | `/lowprice`, `/highprice`, `/stations`, `/search`; sends sector, player and price data to the TGFT guild's server (not anonymous; a "secured" copy turns that off) | The only shared price database found; a privacy warning for our community-use spec |
| Asteroid Spotter | Online asteroid database, downloads per sector, shows composition when targeted | Model for a shared mining database |
| Prospector 3, MDI RoidDB, M.A.I.D., SmartJett, AutoJett | Asteroid scanning and databases, heat monitoring, auto-jettison, mining statistics | The mining epic's competition |
| NavHome, MDI TargetList POI tab, TRI Hyperjump | Plot courses from a button or list | Prior art for assisted-trading A1 |
| Botwatcher | Records respawning bots in unmonitored sectors | Data for route risk flags (Phase 4) |
| Rent | Station storage rent and weekly estimate | A cost the ledger could include |
| TheRedSpy's `/invent` (forum, 2020) | Dumps station merch to a text file for spreadsheets | Same starting point as Blair's old Google Sheet |

No other plugin found keeps price history, sends data to a local database, or has a browser UI.

## Where EVO is ahead

- Full price history in PostgreSQL (`raw_events` append-only) instead of latest price only.
- Ledger built from real trades, stockpile across stations, shortages, producer map.
- Route ranking and tree views in a browser, with the in-game query commands as well.
- Tests, CI, protocol versioning, decision records: none of the community plugins have these.

## Where it lacks, compared with TA2

- **Setup:** TA2 is drop-in with nothing else to run; EVO needs Docker Desktop. TA2 also works on Android and iOS; ours cannot (no local server on a phone).
- **Universe-wide best prices:** if `GetBestPriceInfoOfItem` really returns four values, we are throwing away the galactic best price and station. Our api-findings records only two values.
- **Crystal prices** (`price2`) for non-premium players, and the **dynamic economy** flag (Latos stations).
- **Target and scan value** on the HUD.
- **Nav from a row:** TA2 already uses `NavRoute.SetFinalDestination(sectorid)` and `SectorIDFromLocationStr` in a shipping plugin, which partly answers our A1 probe question.
- **Ship mass bug** workaround (a known game bug, forum thread 38113) if we ever record kg.

## Ideas worth borrowing (by value)

1. **Probe `GetBestPriceInfoOfItem` for four return values** (core, small). If confirmed, send the universe-wide best price with `best_price`. Biggest data gain for the least work.
2. **`/evot value` or a `target_print` setting** (core, Phase 4): best known sell price of a targeted crate or scanned cargo, coloured by credits per cu. Could ask the back end or use a small local cache. Good for a screenshot too.
3. **Record `price2` and `IsDynamicEconomyStation()`** in `station_snapshot` (protocol bump) and show crystals and a "D" badge in the web UI.
4. **Set nav from a route row** (assisted-trading A1): reuse the `NavRoute.SetFinalDestination` approach; preselect stations from the current nav route.
5. **Swap buy/sell stations** button on the Routes page for the return trip.
6. **Credits-per-cu colour scale** in the web UI tables, the same thresholds in game and browser.
7. **Ignore capital-ship "stations"** (`GetStationType()`); the plugin does not check this yet.
8. Later: a one-way **import of a TA2 database** (`system20100201notes.txt`) so new users start with prices; Botwatcher-style risk data; Asteroid Spotter and Prospector as models for mining.

## Licensing

- EVO is GPL-3.0.
- TA2's file covers Snib's 2022 work under MIT, which may be copied into a GPL project if the MIT notice is kept. The 2014 Mad Miner Moda code has "license unknown", and the two are mixed in one file, so **do not copy TA2 code verbatim**.
- Ideas, game API names and event usage are not protected: reimplement them in our own code and credit TA2, Catalog and Snib in the README or CHANGELOG ("inspired by"). Confirmed API facts go in `docs/api-findings.md` with TA2 as the source until our own probe confirms them.
- Importing a TA2 save file is fine: it is the player's own data.
- TGFT_Utilities is the warning case for sharing data: their disclaimer says the data is not anonymous and can identify alts. Worth a line in `docs/specs/community-use.md`.
- Neoloader's author forbids forks and changes without asking; relevant only if we ever ship a Neoloader-specific version.
