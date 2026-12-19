# Assisted trading, Phase A1: plot routes

- **Epic:** [Assisted trading](README.md)
- **Status:** Planned

- [ ] Probe: does `NavRoute.SetFinalDestination(sectorid)` plot across systems by itself, or is the full sector list needed (`NavRoute.SetFullRoute`)? Record in [api-findings.md](../../api-findings.md). Trade Assistant 2 already uses `SectorIDFromLocationStr` and `NavRoute.SetFinalDestination`, skipping training sectors ([#44](https://github.com/bezurn004/erums-virtual-organizer/issues/44)).
- [ ] `/evot choose N` accepts row N of the last list a query command printed as the current consignment. With `-n`, it plots the course: first to the buy station, then the sell station. After undocking, it warns in chat if the consignment's goods are not in the hold.
- [ ] Preselect stations from the current nav route (`NavRoute.GetCurrentRoute()`), as Trade Assistant 2 does ([#44](https://github.com/bezurn004/erums-virtual-organizer/issues/44)).
- [ ] Back end: return the sector path for a route when the game cannot plot it.
- [ ] Check every argument before calling `NavRoute` (a wrong type breaks the HUD, per the wiki).

**Exit check:** `/evot routes` then `/evot choose 1 -n` shows the course in the PDA, and the player can fly it without plotting by hand.
