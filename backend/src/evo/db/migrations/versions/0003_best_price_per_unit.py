"""Best prices per unit: the game prices the whole stack.

Phase 2 testing found that SYSTEM_BEST_PRICE reports the price for the
whole stack in the ship (26 Silksteel: 19557, about 752 each). Plugin 0.4.1
sends the stack's quantity; ingest stores the price per unit in `price` and
the game's number in `total_price`. Rows from plugin 0.4.0 have no quantity,
so latest_prices leaves them out.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15 05:55:57.945069
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

LATEST_PRICES = """
CREATE OR REPLACE VIEW latest_prices AS
WITH buy AS (
    SELECT DISTINCT ON (station_id, item_type_id)
        station_id, item_type_id, buy_price, observed_at AS buy_observed_at
    FROM price_observations
    WHERE buy_price IS NOT NULL
    ORDER BY station_id, item_type_id, observed_at DESC, id DESC
),
sell_all AS (
    SELECT station_id, item_type_id, sell_price, observed_at, source, 1 AS rank
    FROM price_observations
    WHERE sell_price IS NOT NULL
    UNION ALL
    SELECT station_id, item_type_id, price, observed_at, 'best_price', 2
    FROM best_price_observations
    WHERE item_type_id IS NOT NULL AND quantity IS NOT NULL
),
sell AS (
    SELECT DISTINCT ON (station_id, item_type_id)
        station_id, item_type_id, sell_price,
        observed_at AS sell_observed_at, source AS sell_source
    FROM sell_all
    ORDER BY station_id, item_type_id, observed_at DESC, rank
)
SELECT
    COALESCE(buy.station_id, sell.station_id) AS station_id,
    COALESCE(buy.item_type_id, sell.item_type_id) AS item_type_id,
    buy.buy_price,
    buy.buy_observed_at,
    sell.sell_price,
    sell.sell_observed_at,
    sell.sell_source
FROM buy
FULL OUTER JOIN sell
    ON buy.station_id = sell.station_id AND buy.item_type_id = sell.item_type_id
"""

LATEST_PRICES_0002 = """
CREATE OR REPLACE VIEW latest_prices AS
WITH buy AS (
    SELECT DISTINCT ON (station_id, item_type_id)
        station_id, item_type_id, buy_price, observed_at AS buy_observed_at
    FROM price_observations
    WHERE buy_price IS NOT NULL
    ORDER BY station_id, item_type_id, observed_at DESC, id DESC
),
sell_all AS (
    SELECT station_id, item_type_id, sell_price, observed_at, source, 1 AS rank
    FROM price_observations
    WHERE sell_price IS NOT NULL
    UNION ALL
    SELECT station_id, item_type_id, price, observed_at, 'best_price', 2
    FROM best_price_observations
    WHERE item_type_id IS NOT NULL
),
sell AS (
    SELECT DISTINCT ON (station_id, item_type_id)
        station_id, item_type_id, sell_price,
        observed_at AS sell_observed_at, source AS sell_source
    FROM sell_all
    ORDER BY station_id, item_type_id, observed_at DESC, rank
)
SELECT
    COALESCE(buy.station_id, sell.station_id) AS station_id,
    COALESCE(buy.item_type_id, sell.item_type_id) AS item_type_id,
    buy.buy_price,
    buy.buy_observed_at,
    sell.sell_price,
    sell.sell_observed_at,
    sell.sell_source
FROM buy
FULL OUTER JOIN sell
    ON buy.station_id = sell.station_id AND buy.item_type_id = sell.item_type_id
"""


def upgrade() -> None:
    op.add_column("best_price_observations", sa.Column("quantity", sa.Integer(), nullable=True))
    op.add_column("best_price_observations", sa.Column("total_price", sa.Integer(), nullable=True))
    op.execute(LATEST_PRICES)


def downgrade() -> None:
    op.execute(LATEST_PRICES_0002)
    op.drop_column("best_price_observations", "total_price")
    op.drop_column("best_price_observations", "quantity")
