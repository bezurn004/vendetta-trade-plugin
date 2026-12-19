# Assisted trading, Phase A3: plans from the web UI

- **Epic:** [Assisted trading](README.md)
- **Status:** Planned

- [ ] Protocol: a `plan` message from the back end to the plugin (stops, items, amounts, price limits), sent when the plugin connects or a plan is chosen.
- [ ] Web UI: a "send to game" button on a route or loop, which also plots the course ([#44](https://github.com/bezurn004/erums-virtual-organizer/issues/44)).
- [ ] Plugin: keeps the plan in its saved settings, plots the next stop, and offers each stop's trades for confirmation on docking. `/evot plan` shows it; `/evot plan clear` drops it.

**Exit check:** a route chosen in the browser appears in game as a plotted course with the trades offered at each stop.
