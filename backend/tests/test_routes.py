"""Route ranking, producer map and ledger totals with fixed data (no database).

The expected numbers are worked out by hand in the comments.
"""

from datetime import UTC, datetime, timedelta

import pytest

from evo.analysis import markets
from evo.analysis.routes import (
    Item,
    Quote,
    Reach,
    RouteParams,
    Station,
    group_by_item,
    jump_graph,
    jumps_from,
    rank_routes,
)

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)
HOUR_AGO = NOW - timedelta(hours=1)

# Three Itani stations in Deneb and one in Grayspace (Pelatus).
STATIONS = {
    1: Station(1, "Deneb Meditation", 843, "Deneb K-5", "Itani"),
    2: Station(2, "Ellias Stand", 815, "Deneb O-3", "Itani"),
    3: Station(3, "Corvus Outpost", 813, "Deneb M-3", "Itani"),
    4: Station(4, "Pelatus Hub", 5000, "Pelatus A-1", "Grayspace"),
}
GEMS, ORE, BULKY, NOVOL = 10, 20, 30, 40
ITEMS = {
    GEMS: Item(GEMS, "Synthetic Gems", 1.0),
    ORE: Item(ORE, "Ferric Ore", 1.0),
    BULKY: Item(BULKY, "Robot Parts", 4.0),
    NOVOL: Item(NOVOL, "Mystery Crate", None),
}
# Recorded jumps: K-5 <-> M-3 <-> O-3, so K-5 to O-3 is 2 jumps.
LINKS = [(843, 813), (813, 815)]


def q(station, item, price, at=HOUR_AGO, source="dock"):
    return Quote(station, item, price, at, source)


BUYS = [
    q(1, GEMS, 1000),  # cheapest gems
    q(3, GEMS, 1100),
    q(1, ORE, 50),
    q(2, BULKY, 300),
    q(4, ORE, 10),  # very cheap, but Grayspace
    q(1, NOVOL, 5),
]
SELLS = [
    q(2, GEMS, 1300, source="best_price"),
    q(3, ORE, 80),
    q(1, BULKY, 500),
    q(2, NOVOL, 500),
]


def rank(**kw):
    params = RouteParams(cargo_cu=kw.pop("cargo_cu", 60), **kw)
    return rank_routes(BUYS, SELLS, ITEMS, STATIONS, LINKS, params, NOW)


def test_routes_ranked_by_profit_per_hold():
    routes, skipped = rank()
    got = [
        (r.item.name, r.buy_station.station_id, r.sell_station.station_id, r.profit_per_hold)
        for r in routes
    ]
    assert got == [
        # 60 cu of gems: 60 units x (1300 - 1000) = 18,000
        ("Synthetic Gems", 1, 2, 18000),
        # bought at 1100 instead: 60 x 200 = 12,000
        ("Synthetic Gems", 3, 2, 12000),
        # 4 cu each, so 15 units x (500 - 300) = 3,000
        ("Robot Parts", 2, 1, 3000),
        # 60 x (80 - 50) = 1,800
        ("Ferric Ore", 1, 3, 1800),
    ]
    # Grayspace ore (buy at 4) is left out; so is the item with no volume.
    assert skipped["risky_space"] == 1
    assert skipped["no_volume"] == 1


def test_route_details_and_jumps():
    best = rank()[0][0].as_dict()
    assert best["profit_per_unit"] == 300
    assert best["profit_per_cu"] == 300.0
    assert best["units"] == 60 and best["capital"] == 60000
    assert best["jumps"] == 2 and best["profit_per_jump"] == 9000.0
    assert best["buy_at"]["location"] == "Deneb K-5"
    assert best["sell_at"]["price_source"] == "best_price"
    assert best["buy_at"]["price_age_hours"] == 1.0


def test_credits_limit_units():
    # 25,000 credits buy 25 gems at 1000: 25 x 300 = 7,500; at 1100 only 22.
    routes, _ = rank(credits=25000)
    assert (routes[0].units, routes[0].profit_per_hold) == (25, 7500)
    gems_from_3 = next(r for r in routes if r.buy_station.station_id == 3)
    assert gems_from_3.units == 22
    # Too poor for anything but ore.
    routes, skipped = rank(credits=60)
    assert [r.item.name for r in routes] == ["Ferric Ore"]
    assert routes[0].units == 1
    assert skipped["unaffordable"] >= 3


def test_grayspace_allowed():
    routes, _ = rank(allow_grayspace=True)
    ore = [r for r in routes if r.item.name == "Ferric Ore"]
    # 60 x (80 - 10) = 4,200 beats buying ore at Deneb Meditation.
    assert ore[0].buy_station.station_id == 4 and ore[0].profit_per_hold == 4200
    # No recorded path from Pelatus: the jump count is unknown.
    assert ore[0].jumps is None


def test_max_jumps_and_sorting():
    routes, skipped = rank(max_jumps=1)
    # Gems K-5 -> O-3 is 2 jumps; M-3 -> O-3 and K-5 -> M-3 are 1.
    assert [(r.item.name, r.jumps) for r in routes] == [
        ("Synthetic Gems", 1),
        ("Ferric Ore", 1),
    ]
    assert skipped["too_far"] == 2
    by_unit = rank(sort="unit")[0][0]
    assert by_unit.profit_per_unit == 300
    by_jump = rank(sort="jump")[0][0]
    # 12,000 over 1 jump beats 18,000 over 2.
    assert (by_jump.buy_station.station_id, by_jump.profit_per_jump) == (3, 12000)
    by_cu = rank(sort="cu")[0]
    assert by_cu[0].profit_per_cu == 300 and by_cu[-1].item.name == "Ferric Ore"


def test_from_and_to_station_and_limit():
    routes, _ = rank(from_station=1)
    assert {r.buy_station.station_id for r in routes} == {1}
    routes, _ = rank(to_station=3)
    assert [r.item.name for r in routes] == ["Ferric Ore"]
    assert len(rank(limit=2)[0]) == 2
    with pytest.raises(ValueError):
        rank(sort="nonsense")


def test_no_route_for_unprofitable_or_same_station():
    buys = [q(1, GEMS, 1000)]
    sells = [q(1, GEMS, 2000), q(2, GEMS, 900)]
    routes, _ = rank_routes(buys, sells, ITEMS, STATIONS, [], RouteParams(cargo_cu=10), NOW)
    assert routes == []


def test_jump_counting():
    graph = jump_graph([(1, 2), (2, 3), (3, 3), (4, 5)])
    assert jumps_from(graph, 1) == {1: 0, 2: 1, 3: 2}
    assert jumps_from(graph, 3)[1] == 2  # jumps work both ways
    assert 4 not in jumps_from(graph, 1)


def test_producer_map():
    rows = [
        markets.MarketRow(1, GEMS, 1000, None),
        markets.MarketRow(2, GEMS, 1200, None),
        markets.MarketRow(3, GEMS, 1250, 1180),
        markets.MarketRow(1, ORE, None, 50),
        markets.MarketRow(2, ORE, None, 90),
        markets.MarketRow(3, ORE, None, 55),
        markets.MarketRow(4, BULKY, 300, None),
    ]
    got = {(r.station_id, r.item_type_id): cls for r, cls in markets.classify(rows)}
    # Gem median 1200: 1000 <= 1080 is cheap; 1200 and 1250 are not.
    assert got[(1, GEMS)] == "produces (cheap)"
    assert got[(2, GEMS)] == "sells"
    assert got[(3, GEMS)] == "sells"
    # Ore median 55: 90 >= 60.5 is a premium.
    assert got[(2, ORE)] == "pays a premium"
    assert got[(1, ORE)] == "buys"
    # The only seller counts as the producer.
    assert got[(4, BULKY)] == "produces (cheap)"


def test_ledger_totals():
    trades = [
        markets.Trade("buy", 3, 466, None, -1398),
        markets.Trade("sell", 2, 442, 466, 884),
        markets.Trade("sell", 1, 442, None, 442),
        markets.Trade("other", None, None, None, -100),
    ]
    assert markets.ledger_totals(trades) == {
        "spent_on_buys": 1398,
        "earned_from_sales": 1326,
        "other_credit_changes": -100,
        "net_credits": -172,
        "realized_profit": -48,  # 2 x (442 - 466)
        "sales_with_unknown_cost": 1,
    }


# System hops (Phase 3, for the in-game -j flag) ------------------------------

# Deneb is system 4 (sectors 769-1024); system 5 starts at sector 1025 and
# system 6 at 1281. Recorded jumps: Deneb K-5 -> system 5 -> system 6.
FAR_STATIONS = {
    **STATIONS,
    5: Station(5, "Five Hub", 1030, "Five F-1", "Itani"),
    6: Station(6, "Six Hub", 1290, "Six J-1", "Itani"),
}
FAR_LINKS = [*LINKS, (843, 1030), (1030, 1290)]


def rank_far(buys, sells, **kw):
    params = RouteParams(cargo_cu=10, **kw)
    return rank_routes(buys, sells, ITEMS, FAR_STATIONS, FAR_LINKS, params, NOW)


def test_routes_count_system_hops():
    routes, _ = rank_far([q(1, GEMS, 100)], [q(6, GEMS, 200), q(5, GEMS, 150), q(2, GEMS, 120)])
    got = {r.sell_station.station_id: r.systems for r in routes}
    assert got == {6: 2, 5: 1, 2: 0}
    assert routes[0].as_dict()["systems"] == 2


def test_max_systems_between_stations():
    routes, skipped = rank_far([q(1, GEMS, 100)], [q(6, GEMS, 200), q(5, GEMS, 150)], max_systems=1)
    assert [r.sell_station.station_id for r in routes] == [5]
    assert skipped["too_far"] == 1


def test_max_systems_near_here():
    # Standing in system 5: system 6 and Deneb are both one hop away.
    buys = [q(1, GEMS, 100), q(5, GEMS, 110)]
    sells = [q(6, GEMS, 200)]
    routes, _ = rank_far(buys, sells, max_systems=1, near_sector=1030)
    assert [(r.buy_station.station_id, r.systems) for r in routes] == [(1, 2), (5, 1)]
    # Standing in Deneb, -j 0: only this system's stations count.
    routes, skipped = rank_far(buys, sells, max_systems=0, near_sector=843)
    assert routes == [] and skipped["too_far"] == 2
    # No recorded way to a system: it is out of range.
    routes, _ = rank_far(buys, sells, max_systems=5, near_sector=3000)
    assert routes == []


# Universe map: seeded system links (pairs of system IDs) ---------------------


def test_system_links_reach_unflown_systems():
    # Only Deneb's own jumps are recorded; the map says 4-5 and 5-6 border.
    buys, sells = [q(1, GEMS, 100)], [q(6, GEMS, 200), q(5, GEMS, 150)]
    params = RouteParams(cargo_cu=10)
    routes, _ = rank_routes(buys, sells, ITEMS, FAR_STATIONS, LINKS, params, NOW)
    assert {r.sell_station.station_id: r.systems for r in routes} == {6: None, 5: None}
    routes, _ = rank_routes(buys, sells, ITEMS, FAR_STATIONS, LINKS, params, NOW, [(4, 5), (5, 6)])
    got = {r.sell_station.station_id: (r.systems, r.jumps) for r in routes}
    # System hops come from the map; sector jumps stay unknown until flown.
    assert got == {6: (2, None), 5: (1, None)}


def test_reach_uses_system_links():
    params = RouteParams(cargo_cu=10, max_systems=1, near_sector=843)
    reach = Reach(LINKS, params, [(4, 5), (5, 6)])
    assert reach.system_hops(843, 1290) == 2
    assert reach.in_range(FAR_STATIONS[5]) and not reach.in_range(FAR_STATIONS[6])


# Routes grouped by item (issue #12) ---------------------------------------------


def test_group_by_item_ranks_items_by_best_route():
    routes, _ = rank()
    groups = group_by_item(routes, LINKS)
    assert [(g.item.name, len(g.routes)) for g in groups] == [
        ("Synthetic Gems", 2),
        ("Robot Parts", 1),
        ("Ferric Ore", 1),
    ]
    gems = groups[0]
    assert gems.best.profit_per_hold == 18000
    assert [r.profit_per_hold for r in gems.routes] == [18000, 12000]
    # Grouping by profit per unit changes nothing here, but the key is checked.
    assert group_by_item(routes, LINKS, "unit")[0].item.name == "Synthetic Gems"
    with pytest.raises(ValueError):
        group_by_item(routes, LINKS, "bogus")


def test_group_ties_go_to_nearest_buy_then_nearest_sell():
    # Same profit everywhere: gems bought at 1000 at K-5 (station 1) or M-3
    # (station 3), sold for 1300 at O-3 (station 2) or M-3 (station 3).
    buys = [q(1, GEMS, 1000), q(3, GEMS, 1000)]
    sells = [q(2, GEMS, 1300), q(3, GEMS, 1300)]
    params = RouteParams(cargo_cu=60, limit=100)
    routes, _ = rank_routes(buys, sells, ITEMS, STATIONS, LINKS, params, NOW)

    def pairs(here):
        (g,) = group_by_item(routes, LINKS, here_sector=here)
        return [(r.buy_station.station_id, r.sell_station.station_id) for r in g.routes]

    # At K-5: buy at K-5 first (0 jumps), then M-3 (1 jump). From K-5 the
    # M-3 seller (1 jump) beats O-3 (2 jumps).
    assert pairs(843) == [(1, 3), (1, 2), (3, 2)]
    # At O-3: M-3 (1 jump) is the nearer place to buy than K-5 (2 jumps).
    assert pairs(815) == [(3, 2), (1, 3), (1, 2)]
    # Nowhere known: only the distance between the two stations counts.
    assert pairs(None) == [(1, 3), (3, 2), (1, 2)]
