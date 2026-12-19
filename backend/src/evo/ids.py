"""The game's ID formulas, confirmed in Phase 0 (docs/api-findings.md).

- sector_id  = (system_id - 1) * 256 + (row - 1) * 16 + column, column 1 = A
- station_id = sector_id * 256 + n, where n is the station's number in its sector
- best-price location = sector_id * 100 + n
"""

from __future__ import annotations

import re

COLUMNS = "ABCDEFGHIJKLMNOP"
_GRID = re.compile(r"^([A-P])-?(\d{1,2})$")


def parse_grid(label: str) -> tuple[int, int]:
    """Turn a grid label such as "J-11" or "N-03" into (column, row), both from 1."""
    m = _GRID.match(label.strip().upper())
    if not m:
        raise ValueError(f"not a grid label: {label!r}")
    column = COLUMNS.index(m.group(1)) + 1
    row = int(m.group(2))
    if not 1 <= row <= 16:
        raise ValueError(f"row out of range in {label!r}")
    return column, row


def sector_id(system_id: int, column: int, row: int) -> int:
    return (system_id - 1) * 256 + (row - 1) * 16 + column


def split_sector_id(sid: int) -> tuple[int, int, int]:
    """The same as the game's SplitSectorID: (system_id, column, row)."""
    rest = sid - 1
    return rest // 256 + 1, rest % 16 + 1, (rest % 256) // 16 + 1


def grid_label(sid: int) -> str:
    """Grid label in the game's own format, e.g. "K-5"."""
    _, column, row = split_sector_id(sid)
    return f"{COLUMNS[column - 1]}-{row}"


def station_id(sid: int, n: int = 1) -> int:
    return sid * 256 + n


def sector_of_station(station: int) -> int:
    return station // 256


def station_of_location(location: int) -> int:
    """Best-price location (sector_id * 100 + n) to station ID (sector_id * 256 + n)."""
    return station_id(location // 100, location % 100)
