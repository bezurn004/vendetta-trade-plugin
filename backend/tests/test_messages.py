"""Protocol v1 validation (no database needed)."""

import json
from pathlib import Path

import pytest

from evo.models.messages import MessageError, StationSnapshot, parse_message

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def envelope(type_, payload, **kw):
    return {
        "v": 1,
        "id": "s-1",
        "type": type_,
        "ts": 1797220000,
        "char": "Tester",
        "plugin": "0.3.0",
        "payload": payload,
    } | kw


def test_samples_are_valid():
    for path in SAMPLES.glob("*.ndjson"):
        for line in path.read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                parse_message(json.loads(line))


def test_empty_lua_tables_become_lists():
    msg = parse_message(
        envelope("station_snapshot", {"station_id": 1, "merch": {}, "sellable": {}, "desired": {}})
    )
    assert isinstance(msg, StationSnapshot)
    assert msg.payload.merch == [] and msg.payload.desired == []


def test_extra_fields_are_kept():
    msg = parse_message(envelope("hello", {"plugin_version": "0.3.0", "new_field": 1}))
    assert msg.payload.model_dump()["new_field"] == 1


@pytest.mark.parametrize(
    "data, has_id",
    [
        ([1, 2], False),
        (envelope("hello", {"plugin_version": "x"}, v=3), True),
        (envelope("transaction", {}), True),
        (envelope("docked", {"station_id": 1}), True),
        (envelope("station_snapshot", {"station_id": "abc"}), True),
        ({k: v for k, v in envelope("hello", {"plugin_version": "x"}).items() if k != "id"}, False),
    ],
)
def test_invalid_messages(data, has_id):
    with pytest.raises(MessageError) as err:
        parse_message(data)
    assert (err.value.msg_id == "s-1") is has_id
    assert err.value.reason
