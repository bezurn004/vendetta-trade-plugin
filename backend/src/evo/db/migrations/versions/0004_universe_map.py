"""Universe map: system map positions and the system links.

systems gets map_x and map_y, a rough place on the universe map. The new
system_links table lists which systems border each other, so system hops
are known before the player has flown there. Both are filled by the seed
loader from db-batch/seed/.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17 17:40:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("systems", sa.Column("map_x", sa.Integer(), nullable=True))
    op.add_column("systems", sa.Column("map_y", sa.Integer(), nullable=True))
    op.create_table(
        "system_links",
        sa.Column("system_a_id", sa.Integer(), nullable=False),
        sa.Column("system_b_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("system_a_id", "system_b_id"),
    )


def downgrade() -> None:
    op.drop_table("system_links")
    op.drop_column("systems", "map_y")
    op.drop_column("systems", "map_x")
