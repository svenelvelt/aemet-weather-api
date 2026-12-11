"""Create the observations, chunks and upstream_calls tables.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chunks",
        sa.Column("station_id", sa.Text(), nullable=False),
        sa.Column(
            "month_start",
            sa.DateTime(timezone=True),
            nullable=False,
            comment="first instant of the UTC month",
        ),
        sa.Column(
            "station_name",
            sa.Text(),
            nullable=True,
            comment="the name AEMET gave the station in this month",
        ),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("row_count >= 0", name=op.f("ck_chunks_row_count_not_negative")),
        sa.PrimaryKeyConstraint("station_id", "month_start", name=op.f("pk_chunks")),
        comment=(
            "One row per station and UTC month asked from the source: row_count 0 means it "
            "had nothing, no row means never asked. fetched_at decides when to ask again."
        ),
    )
    op.create_table(
        "observations",
        sa.Column("station_id", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("temperature", sa.Double(), nullable=True, comment="degrees Celsius"),
        sa.Column("pressure", sa.Double(), nullable=True, comment="hPa"),
        sa.Column("wind_speed", sa.Double(), nullable=True, comment="m/s"),
        sa.PrimaryKeyConstraint("station_id", "observed_at", name=op.f("pk_observations")),
        comment="One row per 10-minute reading of a station.",
    )
    op.create_table(
        "upstream_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("station_id", sa.Text(), nullable=False),
        sa.Column("month_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "outcome",
            sa.Text(),
            nullable=True,
            comment="data, empty or the error's class name; NULL until known",
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "duration_ms >= 0", name=op.f("ck_upstream_calls_duration_not_negative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upstream_calls")),
        comment=(
            "One row per call to the source, reserved before it is made: the shared rate "
            "limiter counts recent rows, and outcome and duration make it an audit log."
        ),
    )
    op.create_index(
        op.f("ix_upstream_calls_called_at"), "upstream_calls", ["called_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_upstream_calls_called_at"), table_name="upstream_calls")
    op.drop_table("upstream_calls")
    op.drop_table("observations")
    op.drop_table("chunks")
