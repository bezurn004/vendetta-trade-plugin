"""Producer map and ledger totals: pure functions, tested with fixed data."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

# A station counts as cheap when its price is at most this share of the
# median price for that item, and as paying a premium when it pays at
# least PREMIUM times the median.
CHEAP = 0.9
PREMIUM = 1.1


@dataclass(frozen=True)
class MarketRow:
    station_id: int
    item_type_id: int
    buy_price: int | None  # what the station charges
    sell_price: int | None  # what the station pays


def classify(rows: Iterable[MarketRow]) -> list[tuple[MarketRow, str]]:
    """Class each station and item from its latest prices.

    - "produces (cheap)": the station sells the item at or below 90% of the
      median selling price, or is the only station seen selling it
    - "sells": the station sells it at an ordinary price
    - "pays a premium": the station does not sell the item and pays at
      least 110% of the median price stations pay for it
    - "buys": the station pays an ordinary price for it
    """
    rows = list(rows)
    buy_prices: dict[int, list[int]] = {}
    sell_prices: dict[int, list[int]] = {}
    for r in rows:
        if r.buy_price:
            buy_prices.setdefault(r.item_type_id, []).append(r.buy_price)
        if r.sell_price:
            sell_prices.setdefault(r.item_type_id, []).append(r.sell_price)

    out = []
    for r in rows:
        if r.buy_price:
            prices = buy_prices[r.item_type_id]
            cheap = len(prices) == 1 or r.buy_price <= CHEAP * median(prices)
            out.append((r, "produces (cheap)" if cheap else "sells"))
        elif r.sell_price:
            prices = sell_prices[r.item_type_id]
            premium = len(prices) > 1 and r.sell_price >= PREMIUM * median(prices)
            out.append((r, "pays a premium" if premium else "buys"))
    return out


@dataclass(frozen=True)
class Trade:
    kind: str  # buy | sell | other
    quantity: int | None
    unit_price: int | None
    unit_cost: int | None
    credits_change: int


def ledger_totals(trades: Iterable[Trade]) -> dict[str, int]:
    """Credits spent and earned, and the profit on sales whose cost is known."""
    spent = earned = other = profit = unknown_cost = 0
    for t in trades:
        if t.kind == "buy":
            spent += -t.credits_change
        elif t.kind == "sell":
            earned += t.credits_change
            if t.unit_cost is not None and t.quantity and t.unit_price is not None:
                profit += (t.unit_price - t.unit_cost) * t.quantity
            else:
                unknown_cost += 1
        else:
            other += t.credits_change
    return {
        "spent_on_buys": spent,
        "earned_from_sales": earned,
        "other_credit_changes": other,
        "net_credits": earned - spent + other,
        "realized_profit": profit,
        "sales_with_unknown_cost": unknown_cost,
    }
