"""Route ranking, v1 (docs/specs/api-and-analysis.md).

Pure functions over plain data, so the ranking can be tested with fixed
numbers and no database. evo.analysis.queries loads the data.

For each item, a route buys at station A (its buy_price: what A charges)
and sells at station B (its sell_price: what B pays). Cargo space is the
limit that matters most, so routes are ranked by profit per full hold.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from evo import ids

# How many of the cheapest buy stations and best-paying sell stations are
# paired for each item. Keeps the work small however many stations exist.
PAIRS_PER_ITEM = 5

RISKY_SPACE = {"Grayspace": "allow_grayspace", "Serco": "allow_serco"}


@dataclass(frozen=True)
class Quote:
    station_id: int
    item_type_id: int
    price: int
    observed_at: datetime
    source: str = "dock"


@dataclass(frozen=True)
class Item:
    item_type_id: int
    name: str
    volume_cu: float | None


@dataclass(frozen=True)
class Station:
    station_id: int
    name: str
    sector_id: int
    label: str  # e.g. "Deneb K-5"
    space: str | None  # Itani, UIT, Serco, Grayspace


@dataclass
class RouteParams:
    cargo_cu: float
    credits: int | None = None  # None: no limit
    max_jumps: int | None = None  # only routes with a known jump count up to this
    # System hops (the in-game -j flag). With near_sector: both stations at
    # most this many systems from it; without: between the two stations.
    max_systems: int | None = None
    near_sector: int | None = None
    allow_grayspace: bool = False
    allow_serco: bool = False
    from_station: int | None = None
    to_station: int | None = None
    sort: str = "hold"  # hold | unit | cu | jump
    limit: int = 20


@dataclass
class Route:
    item: Item
    buy: Quote
    sell: Quote
    buy_station: Station
    sell_station: Station
    units: int
    jumps: int | None
    now: datetime = field(repr=False)
    systems: int | None = None

    @property
    def profit_per_unit(self) -> int:
        return self.sell.price - self.buy.price

    @property
    def profit_per_cu(self) -> float:
        return self.profit_per_unit / self.item.volume_cu

    @property
    def profit_per_hold(self) -> int:
        return self.profit_per_unit * self.units

    @property
    def capital(self) -> int:
        return self.buy.price * self.units

    @property
    def profit_per_jump(self) -> float | None:
        if self.jumps is None:
            return None
        return self.profit_per_hold / max(self.jumps, 1)

    def as_dict(self) -> dict:
        def station(s: Station, q: Quote) -> dict:
            return {
                "station_id": s.station_id,
                "name": s.name,
                "location": s.label,
                "space": s.space,
                "price_age_hours": round((self.now - q.observed_at).total_seconds() / 3600, 1),
                "price_source": q.source,
            }

        return {
            "item_type_id": self.item.item_type_id,
            "item_name": self.item.name,
            "volume_cu": self.item.volume_cu,
            "buy_at": station(self.buy_station, self.buy),
            "sell_at": station(self.sell_station, self.sell),
            "buy_price": self.buy.price,
            "sell_price": self.sell.price,
            "profit_per_unit": self.profit_per_unit,
            "profit_per_cu": round(self.profit_per_cu, 2),
            "units": self.units,
            "profit_per_hold": self.profit_per_hold,
            "capital": self.capital,
            "jumps": self.jumps,
            "systems": self.systems,
            "profit_per_jump": (
                None if self.profit_per_jump is None else round(self.profit_per_jump, 1)
            ),
        }


def jump_graph(links: Iterable[tuple[int, int]]) -> dict[int, set[int]]:
    """Sector adjacency from recorded jumps. A jump can be made both ways."""
    graph: dict[int, set[int]] = {}
    for a, b in links:
        if a == b:
            continue
        graph.setdefault(a, set()).add(b)
        graph.setdefault(b, set()).add(a)
    return graph


def jumps_from(graph: dict[int, set[int]], start: int) -> dict[int, int]:
    """Fewest recorded jumps from start to every sector reachable from it."""
    dist = {start: 0}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        for nxt in graph.get(here, ()):
            if nxt not in dist:
                dist[nxt] = dist[here] + 1
                queue.append(nxt)
    return dist


def system_graph(
    links: Iterable[tuple[int, int]], system_links: Iterable[tuple[int, int]] = ()
) -> dict[int, set[int]]:
    """System adjacency from recorded jumps between sectors of different
    systems, plus the universe map's system links (pairs of system IDs), so
    systems the player has not flown to yet are still reachable."""
    pairs = [(ids.split_sector_id(a)[0], ids.split_sector_id(b)[0]) for a, b in links]
    return jump_graph(pairs + list(system_links))


def _allowed(station: Station, params: RouteParams) -> bool:
    flag = RISKY_SPACE.get(station.space or "")
    return flag is None or getattr(params, flag)


_SORT_KEYS = {
    "hold": lambda r: (r.profit_per_hold, r.profit_per_unit),
    "unit": lambda r: (r.profit_per_unit, r.profit_per_hold),
    "cu": lambda r: (r.profit_per_cu, r.profit_per_hold),
    # Routes with an unknown jump count go last.
    "jump": lambda r: (
        r.profit_per_jump is not None,
        r.profit_per_jump or 0,
        r.profit_per_hold,
    ),
}


def rank_routes(
    buys: Iterable[Quote],
    sells: Iterable[Quote],
    items: dict[int, Item],
    stations: dict[int, Station],
    links: Iterable[tuple[int, int]],
    params: RouteParams,
    now: datetime,
    system_links: Iterable[tuple[int, int]] = (),
) -> tuple[list[Route], dict[str, int]]:
    """Rank profitable buy-here, sell-there trades.

    buys and sells must already be fresh enough; the caller applies
    max_age_days. Returns the routes, best first, and counts of what was
    left out and why.
    """
    if params.sort not in _SORT_KEYS:
        raise ValueError(f"unknown sort: {params.sort!r}")
    skipped = {"no_volume": 0, "risky_space": 0, "too_far": 0, "unaffordable": 0}

    links = list(links)
    sys_graph = system_graph(links, system_links)
    sys_cache: dict[int, dict[int, int]] = {}

    def system_hops(a_sector: int, b_sector: int) -> int | None:
        a, b = ids.split_sector_id(a_sector)[0], ids.split_sector_id(b_sector)[0]
        if a not in sys_cache:
            sys_cache[a] = jumps_from(sys_graph, a)
        return sys_cache[a].get(b)

    def near_enough(st: Station) -> bool:
        if params.max_systems is None or params.near_sector is None:
            return True
        n = system_hops(params.near_sector, st.sector_id)
        return n is not None and n <= params.max_systems

    def usable(q: Quote) -> bool:
        st = stations.get(q.station_id)
        if st is None:
            return False
        if not _allowed(st, params):
            skipped["risky_space"] += 1
            return False
        if not near_enough(st):
            skipped["too_far"] += 1
            return False
        return True

    buy_by_item: dict[int, list[Quote]] = {}
    for q in buys:
        if params.from_station is not None and q.station_id != params.from_station:
            continue
        if usable(q):
            buy_by_item.setdefault(q.item_type_id, []).append(q)
    sell_by_item: dict[int, list[Quote]] = {}
    for q in sells:
        if params.to_station is not None and q.station_id != params.to_station:
            continue
        if usable(q):
            sell_by_item.setdefault(q.item_type_id, []).append(q)

    graph = jump_graph(links)
    jump_cache: dict[int, dict[int, int]] = {}

    def jumps(a: Station, b: Station) -> int | None:
        if a.sector_id == b.sector_id:
            return 0
        if a.sector_id not in jump_cache:
            jump_cache[a.sector_id] = jumps_from(graph, a.sector_id)
        return jump_cache[a.sector_id].get(b.sector_id)

    routes: list[Route] = []
    for item_type_id, item_buys in buy_by_item.items():
        item_sells = sell_by_item.get(item_type_id)
        item = items.get(item_type_id)
        if not item_sells or item is None:
            continue
        if not item.volume_cu or item.volume_cu <= 0:
            skipped["no_volume"] += 1
            continue
        cheapest = sorted(item_buys, key=lambda q: q.price)[:PAIRS_PER_ITEM]
        best_paying = sorted(item_sells, key=lambda q: -q.price)[:PAIRS_PER_ITEM]
        for b in cheapest:
            for s in best_paying:
                if s.station_id == b.station_id or s.price <= b.price or b.price <= 0:
                    continue
                units = math.floor(params.cargo_cu / item.volume_cu)
                if params.credits is not None:
                    units = min(units, params.credits // b.price)
                if units <= 0:
                    skipped["unaffordable"] += 1
                    continue
                bst, sst = stations[b.station_id], stations[s.station_id]
                n = jumps(bst, sst)
                if params.max_jumps is not None and (n is None or n > params.max_jumps):
                    skipped["too_far"] += 1
                    continue
                hops = system_hops(bst.sector_id, sst.sector_id)
                between = params.max_systems is not None and params.near_sector is None
                if between and (hops is None or hops > params.max_systems):
                    skipped["too_far"] += 1
                    continue
                routes.append(Route(item, b, s, bst, sst, units, n, now, hops))

    routes.sort(key=_SORT_KEYS[params.sort], reverse=True)
    return routes[: params.limit], skipped


# Phase 3: in-game queries ------------------------------------------------------


class Reach:
    """Jumps and system hops over the recorded jumps, with the range rules
    of RouteParams (risky space, max_systems from near_sector)."""

    def __init__(
        self,
        links: Iterable[tuple[int, int]],
        params: RouteParams,
        system_links: Iterable[tuple[int, int]] = (),
    ):
        links = list(links)
        self.params = params
        self._sys_graph = system_graph(links, system_links)
        self._sys_cache: dict[int, dict[int, int]] = {}

    def system_hops(self, a_sector: int, b_sector: int) -> int | None:
        a, b = ids.split_sector_id(a_sector)[0], ids.split_sector_id(b_sector)[0]
        if a not in self._sys_cache:
            self._sys_cache[a] = jumps_from(self._sys_graph, a)
        return self._sys_cache[a].get(b)

    def allowed(self, st: Station) -> bool:
        return _allowed(st, self.params)

    def in_range(self, st: Station) -> bool:
        p = self.params
        if p.max_systems is None or p.near_sector is None:
            return True
        n = self.system_hops(p.near_sector, st.sector_id)
        return n is not None and n <= p.max_systems


@dataclass(frozen=True)
class Holding:
    """Goods you own: in your ship (station_id None) or stored at a station."""

    item_type_id: int
    quantity: int
    unit_cost: int | None  # what you paid; None (mined, or unknown) counts as 0
    station_id: int | None = None


@dataclass
class OwnedRoute:
    item: Item
    holding: Holding
    sell: Quote
    sell_station: Station
    systems: int | None

    @property
    def cost(self) -> int:
        return self.holding.unit_cost or 0

    @property
    def profit(self) -> int:
        return (self.sell.price - self.cost) * self.holding.quantity

    @property
    def cu(self) -> float | None:
        v = self.item.volume_cu
        return None if v is None else v * self.holding.quantity


def rank_owned(
    holdings: Iterable[Holding],
    sells: Iterable[Quote],
    items: dict[int, Item],
    stations: dict[int, Station],
    reach: Reach,
    here_station: int | None = None,
    here_sector: int | None = None,
) -> tuple[list[OwnedRoute], dict[str, int]]:
    """The best place to sell each lot of goods you own, best profit first.

    A lot is sold somewhere else than where it is (for goods in your ship:
    not the station you are docked at). System hops are counted from where
    you are (here_sector) when known, else from where the goods are stored.
    """
    skipped = {"risky_space": 0, "too_far": 0}
    sell_by_item: dict[int, list[Quote]] = {}
    for q in sells:
        sell_by_item.setdefault(q.item_type_id, []).append(q)
    out = []
    for h in holdings:
        item = items.get(h.item_type_id)
        if item is None or h.quantity <= 0:
            continue
        where = h.station_id if h.station_id is not None else here_station
        best: tuple[Quote, Station] | None = None
        for q in sorted(sell_by_item.get(h.item_type_id, []), key=lambda q: -q.price):
            st = stations.get(q.station_id)
            if st is None or q.station_id == where:
                continue
            if not reach.allowed(st):
                skipped["risky_space"] += 1
                continue
            if not reach.in_range(st):
                skipped["too_far"] += 1
                continue
            best = (q, st)
            break
        if best is None:
            continue
        q, st = best
        start = here_sector
        if start is None and h.station_id is not None and h.station_id in stations:
            start = stations[h.station_id].sector_id
        hops = reach.system_hops(start, st.sector_id) if start is not None else None
        route = OwnedRoute(item, h, q, st, hops)
        if route.profit > 0:
            out.append(route)
    out.sort(key=lambda r: -r.profit)
    return out, skipped


# Phase 4: routes grouped by item (docs/specs/shared-filters.md, issue #12) -----


@dataclass
class RouteGroup:
    """One item's routes, best first. routes[0] is the group's best route."""

    item: Item
    routes: list[Route]

    @property
    def best(self) -> Route:
        return self.routes[0]


def group_by_item(
    ranked: Iterable[Route],
    links: Iterable[tuple[int, int]],
    sort: str = "hold",
    here_sector: int | None = None,
    system_links: Iterable[tuple[int, int]] = (),
) -> list[RouteGroup]:
    """Group routes by item, items ranked by their best route.

    Within an item, routes go by profit (the sort key), then by how close
    the buy station is to you (systems, then jumps from here_sector), then
    by how close the sell station is to the buy station (systems, then
    jumps). An unknown distance counts as farthest. System hops use the
    universe map's system_links too, as in rank_routes.
    """
    if sort not in _SORT_KEYS:
        raise ValueError(f"unknown sort: {sort!r}")
    links = list(links)
    sys_from_here: dict[int, int] = {}
    jumps_from_here: dict[int, int] = {}
    if here_sector is not None:
        here_system = ids.split_sector_id(here_sector)[0]
        sys_from_here = jumps_from(system_graph(links, system_links), here_system)
        jumps_from_here = jumps_from(jump_graph(links), here_sector)

    far = math.inf

    def distance(n: int | None) -> float:
        return far if n is None else n

    def key(r: Route) -> tuple:
        profit = tuple(-float(v) for v in _SORT_KEYS[sort](r))
        if here_sector is None:
            to_buy: tuple[float, float] = (0, 0)
        else:
            buy_system = ids.split_sector_id(r.buy_station.sector_id)[0]
            to_buy = (
                distance(sys_from_here.get(buy_system)),
                distance(jumps_from_here.get(r.buy_station.sector_id)),
            )
        return (*profit, *to_buy, distance(r.systems), distance(r.jumps))

    by_item: dict[int, list[Route]] = {}
    for r in ranked:
        by_item.setdefault(r.item.item_type_id, []).append(r)
    groups = [RouteGroup(rs[0].item, sorted(rs, key=key)) for rs in by_item.values()]
    groups.sort(key=lambda g: key(g.best))
    return groups
