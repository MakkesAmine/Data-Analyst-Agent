"""Load the Olist e-commerce CSVs into PostgreSQL.

Usage: uv run python -m loaders.olist data/raw/olist
The source is the folder of the 9 Kaggle CSVs, or the Kaggle zip itself.

Everything runs in one transaction: the schema is recreated, each CSV is streamed with COPY,
then read access is granted to analyst_ro. A failed load leaves the previous data untouched,
and a reload gives the same tables.
"""

from __future__ import annotations

import csv
import sys
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import IO

import psycopg
from psycopg import sql

from loaders.settings import PROJECT_ROOT, admin_dsn

KAGGLE_URL = "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce"
SCHEMA_SQL = PROJECT_ROOT / "db" / "schema" / "olist.sql"
GRANTS_SQL = PROJECT_ROOT / "db" / "grants.sql"
CHUNK_BYTES = 1 << 20

# Load order follows the foreign keys: parents before children.
CSV_FILES: dict[str, str] = {
    "customers": "olist_customers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "product_category_name_translation": "product_category_name_translation.csv",
    "products": "olist_products_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "order_payments": "olist_order_payments_dataset.csv",
    "order_reviews": "olist_order_reviews_dataset.csv",
}
OLIST_TABLES: tuple[str, ...] = tuple(CSV_FILES)

# The source has many rows per zip prefix: keep one, with the mean position and the
# alphabetically first city/state, so joins on the prefix never multiply rows.
GEOLOCATION_REDUCE = """
INSERT INTO geolocation
SELECT positions.geolocation_zip_code_prefix, positions.lat, positions.lng,
       places.geolocation_city, places.geolocation_state
FROM (
    SELECT geolocation_zip_code_prefix,
           avg(geolocation_lat) AS lat, avg(geolocation_lng) AS lng
    FROM geolocation_raw
    GROUP BY geolocation_zip_code_prefix
) AS positions
JOIN (
    SELECT DISTINCT ON (geolocation_zip_code_prefix)
           geolocation_zip_code_prefix, geolocation_city, geolocation_state
    FROM geolocation_raw
    ORDER BY geolocation_zip_code_prefix, geolocation_city, geolocation_state
) AS places USING (geolocation_zip_code_prefix)
"""

Opener = Callable[[], IO[bytes]]


def _not_found(source: Path, missing: list[str] | None = None) -> SystemExit:
    lines = [f"Olist data not found in {source}."]
    if missing:
        lines.append("Missing files: " + ", ".join(missing))
    lines.append(f"Download the dataset from {KAGGLE_URL}, then unzip it into {source}")
    lines.append("(or pass the path of the downloaded zip).")
    return SystemExit("\n".join(lines))


@contextmanager
def _csv_sources(source: Path) -> Iterator[dict[str, Opener]]:
    """One opener per table, reading from a folder of CSVs or straight from the zip."""
    if source.is_dir():
        paths = {table: source / name for table, name in CSV_FILES.items()}
        missing = [path.name for path in paths.values() if not path.is_file()]
        if missing:
            raise _not_found(source, missing)
        yield {table: (lambda path=path: path.open("rb")) for table, path in paths.items()}
    elif source.is_file() and zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            members = {PurePosixPath(name).name: name for name in archive.namelist()}
            missing = [name for name in CSV_FILES.values() if name not in members]
            if missing:
                raise _not_found(source, missing)
            yield {
                table: (lambda member=members[name]: archive.open(member))
                for table, name in CSV_FILES.items()
            }
    else:
        raise _not_found(source)


def _table_columns(cur: psycopg.Cursor, table: str) -> list[str]:
    cur.execute(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
        (table,),
    )
    return [row[0] for row in cur.fetchall()]


def _copy_csv(cur: psycopg.Cursor, open_csv: Opener, target: str, expected: list[str]) -> None:
    """Check the CSV header against the table, then stream the rest of the file with COPY."""
    with open_csv() as stream:
        # utf-8-sig drops the byte-order mark some Kaggle files start with.
        header = next(csv.reader([stream.readline().decode("utf-8-sig")]))
        if header != expected:
            name = getattr(stream, "name", target)
            raise SystemExit(
                f"{name}: unexpected columns.\n  found:    {header}\n  expected: {expected}"
            )
        statement = sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT csv)").format(
            sql.Identifier(target), sql.SQL(", ").join(map(sql.Identifier, header))
        )
        with cur.copy(statement) as copy:
            while chunk := stream.read(CHUNK_BYTES):
                copy.write(chunk)


def load_olist(source: Path, dsn: str) -> dict[str, int]:
    """Recreate the 9 tables from the CSVs and return the row count of each table."""
    with _csv_sources(source) as openers, psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SET client_encoding TO 'UTF8'")
        cur.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        for table in OLIST_TABLES:
            expected = _table_columns(cur, table)
            if table == "geolocation":
                cur.execute("CREATE TEMP TABLE geolocation_raw (LIKE geolocation) ON COMMIT DROP")
                _copy_csv(cur, openers[table], "geolocation_raw", expected)
                cur.execute(GEOLOCATION_REDUCE)
            else:
                _copy_csv(cur, openers[table], table, expected)
        cur.execute(GRANTS_SQL.read_text(encoding="utf-8"))
        cur.execute("ANALYZE")  # planner statistics right away, not when autovacuum runs
        counts = {}
        for table in OLIST_TABLES:
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
            counts[table] = cur.fetchone()[0]
        return counts  # leaving the connection block commits the transaction


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m loaders.olist <folder of CSVs or zip>")
        return 2
    try:
        counts = load_olist(Path(args[0]), admin_dsn("olist"))
    except psycopg.OperationalError as error:
        raise SystemExit(
            "PostgreSQL is not reachable: start it with `docker compose up -d db`"
        ) from error
    for table, count in counts.items():
        print(f"{table:<36} {count:>9,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
