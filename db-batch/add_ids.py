"""Add the game's IDs to the seed CSVs (decision 0009).

Run once from the repo root:  python db-batch/add_ids.py
It is safe to run again: IDs are recomputed from the system list and the
grid labels.

- systems.csv:     system_id from SYSTEM_IDS below (the game's SystemNames table)
- stations.csv:    sector_id from the formula, station_id = sector_id * 256 + 1
- commodities.csv: name becomes item_name; item_type_id is added, empty until
                   the plugin reports it

System IDs: Deneb 4, Eo 5 and Verasi 15 were confirmed in game (Phase 0).
The others follow the game's own system order and are checked automatically:
the plugin sends the game's SystemNames table in its hello message, and
ingest logs any difference (docs/specs/ingest-and-database.md).
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend" / "src"))
from evo.ids import parse_grid, sector_id, station_id  # noqa: E402

SEED = REPO / "db-batch" / "seed"

SYSTEM_IDS = {
    "Sol II": 1,
    "Betheshee": 2,
    "Geira Rutilus": 3,
    "Deneb": 4,
    "Eo": 5,
    "Cantus": 6,
    "Metana": 7,
    "Setalli Shinas": 8,
    "Itan": 9,
    "Pherona": 10,
    "Artana Aquilus": 11,
    "Divinia": 12,
    "Jallik": 13,
    "Edras": 14,
    "Verasi": 15,
    "Pelatus": 16,
    "Bractus": 17,
    "Nyrius": 18,
    "Dau": 19,
    "Sedina": 20,
    "Ukari": 21,
    "Helios": 22,
    "Initros": 23,
    "Pyronis": 24,
    "Rhamus": 25,
    "Dantia": 26,
    "Azek": 27,
    "Odia": 28,
    "Latos": 29,
    "Arta Caelestis": 30,
}


def read(name: str) -> list[dict[str, str]]:
    with open(SEED / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(name: str, fields: list[str], rows: list[dict]) -> None:
    with open(SEED / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: row.get(k, "") for k in fields})


def main() -> None:
    systems = read("systems.csv")
    for row in systems:
        row["system_id"] = SYSTEM_IDS[row["name"]]
    systems.sort(key=lambda r: r["system_id"])
    write("systems.csv", ["system_id", "name", "space", "map_x", "map_y"], systems)

    stations = read("stations.csv")
    for row in stations:
        sid = sector_id(SYSTEM_IDS[row["system"]], *parse_grid(row["sector"]))
        row["sector_id"] = sid
        row["station_id"] = station_id(sid, 1)
    write(
        "stations.csv",
        ["station_id", "sector_id", "name", "system", "sector", "station_type", "faction"],
        stations,
    )

    commodities = read("commodities.csv")
    for row in commodities:
        if "name" in row:
            row["item_name"] = row.pop("name")
    write(
        "commodities.csv",
        ["item_name", "item_type_id", "class", "volume_cu", "mass_kg", "trade_xp"],
        commodities,
    )
    print(f"{len(systems)} systems, {len(stations)} stations, {len(commodities)} commodities")


if __name__ == "__main__":
    main()
