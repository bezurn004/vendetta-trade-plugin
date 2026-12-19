"""ID formulas and the seed CSVs (no database needed)."""

import csv

import pytest
from conftest import SEED_DIR

from evo import ids

# Seen in game in Phase 0 (docs/api-findings.md).
KNOWN_STATIONS = {
    "Esta Outpost": 277505,
    "Deneb Meditation": 215809,
    "Ellias Stand": 208641,
}


def read(name):
    with open(SEED_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize(
    "system_id, grid, sector",
    [(5, "L-4", 1084), (4, "K-5", 843), (4, "M-3", 813), (15, "O-7", 3695), (4, "O-03", 815)],
)
def test_sector_formula(system_id, grid, sector):
    assert ids.sector_id(system_id, *ids.parse_grid(grid)) == sector
    sys_id, column, row = ids.split_sector_id(sector)
    assert sys_id == system_id
    assert ids.grid_label(sector) == grid.replace("-0", "-")


def test_station_formula():
    assert ids.station_id(1084) == 277505
    assert ids.sector_of_station(945921) == 3695


@pytest.mark.parametrize("bad", ["Q-1", "A-17", "A-0", "11", ""])
def test_parse_grid_rejects(bad):
    with pytest.raises(ValueError):
        ids.parse_grid(bad)


def test_seed_systems():
    rows = read("systems.csv")
    assert len(rows) == 30
    by_name = {r["name"]: int(r["system_id"]) for r in rows}
    assert by_name["Deneb"] == 4 and by_name["Eo"] == 5 and by_name["Verasi"] == 15
    assert sorted(by_name.values()) == list(range(1, 31))
    for r in rows:
        assert 0 <= int(r["map_x"]) <= 78 and 0 <= int(r["map_y"]) <= 47, r["name"]
    places = [(r["map_x"], r["map_y"]) for r in rows]
    assert len(set(places)) == 30


def test_seed_system_links():
    names = {r["name"] for r in read("systems.csv")}
    rows = read("system_links.csv")
    pairs = {frozenset((r["system_a"], r["system_b"])) for r in rows}
    assert len(rows) == len(pairs) == 34
    assert all(len(p) == 2 and p <= names for p in pairs)
    # Every system is joined to the rest: one connected universe.
    seen, todo = set(), ["Itan"]
    while todo:
        here = todo.pop()
        if here not in seen:
            seen.add(here)
            todo += [n for p in pairs if here in p for n in p]
    assert seen == names
    assert frozenset(("Sol II", "Dantia")) in pairs


def test_seed_station_ids_follow_the_formula():
    systems = {r["name"]: int(r["system_id"]) for r in read("systems.csv")}
    rows = read("stations.csv")
    assert len(rows) == 111
    for r in rows:
        sector = ids.sector_id(systems[r["system"]], *ids.parse_grid(r["sector"]))
        assert int(r["sector_id"]) == sector, r["name"]
        assert int(r["station_id"]) == ids.station_id(sector), r["name"]
    by_name = {r["name"]: int(r["station_id"]) for r in rows}
    for name, station in KNOWN_STATIONS.items():
        assert by_name[name] == station


def test_seed_commodities():
    rows = read("commodities.csv")
    assert len(rows) == 170
    assert set(rows[0]) == {
        "item_name",
        "item_type_id",
        "class",
        "volume_cu",
        "mass_kg",
        "trade_xp",
    }


def test_best_price_location_to_station():
    # api-findings pattern 3: 84301 = Deneb K-5 station 1 = Deneb Meditation.
    assert ids.station_of_location(84301) == 215809
    assert ids.station_of_location(81501) == 208641
    assert ids.station_of_location(369501) == 945921
