"""The database tables, as SQLAlchemy Core definitions.

Alembic migrations create them; a test checks the migrated schema matches
these definitions exactly.
"""

from typing import Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Double,
    Identity,
    Integer,
    MetaData,
    Table,
    Text,
)

# Predictable constraint names, so migrations can refer to them.
NAMING_CONVENTION: Final = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata: Final = MetaData(naming_convention=NAMING_CONVENTION)

# The primary key also serves the range read (station, then time), so no
# other index is needed.
observations: Final = Table(
    "observations",
    metadata,
    Column("station_id", Text, primary_key=True),
    Column("observed_at", DateTime(timezone=True), primary_key=True),
    Column("temperature", Double, comment="degrees Celsius"),
    Column("pressure", Double, comment="hPa"),
    Column("wind_speed", Double, comment="m/s"),
    comment="One row per 10-minute reading of a station.",
)

chunks: Final = Table(
    "chunks",
    metadata,
    Column("station_id", Text, primary_key=True),
    Column(
        "month_start",
        DateTime(timezone=True),
        primary_key=True,
        comment="first instant of the UTC month",
    ),
    Column("station_name", Text, comment="the name AEMET gave the station in this month"),
    Column("row_count", Integer, nullable=False),
    Column("fetched_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("row_count >= 0", name="row_count_not_negative"),
    comment=(
        "One row per station and UTC month asked from the source: row_count 0 means it "
        "had nothing, no row means never asked. fetched_at decides when to ask again."
    ),
)

upstream_calls: Final = Table(
    "upstream_calls",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("called_at", DateTime(timezone=True), nullable=False, index=True),
    Column("station_id", Text, nullable=False),
    Column("month_start", DateTime(timezone=True), nullable=False),
    Column("outcome", Text, comment="data, empty or the error's class name; NULL until known"),
    Column("duration_ms", Integer),
    CheckConstraint("duration_ms >= 0", name="duration_not_negative"),
    comment=(
        "One row per call to the source, reserved before it is made: the shared rate "
        "limiter counts recent rows, and outcome and duration make it an audit log."
    ),
)
