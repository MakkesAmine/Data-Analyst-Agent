"""BIRD Mini-Dev (PostgreSQL): questions, databases and a check of the reference SQL.

Usage, from the project root, in this order:
  uv run python -m loaders.bird questions   download the 500 questions and check their SHA-256
  uv run python -m loaders.bird extract     check the archive, keep only what the project uses
  uv run python -m loaders.bird load        check the dump, then load it into the bird database
  uv run python -m loaders.bird describe    store column descriptions and table scopes (load too)
  uv run python -m loaders.bird check       run the 500 reference queries as analyst_ro

Sources (CC BY-SA 4.0): the questions come from Hugging Face (birdsql/bird_mini_dev), the
databases from the official archive. The 11 databases share one schema: their 75 table names
do not overlap (checked on 05/12/2026).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import secrets
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import psycopg
from psycopg import sql

from loaders.settings import PROJECT_ROOT, READONLY_ROLE, Settings, admin_dsn, readonly_dsn

QUESTIONS_REPO = "birdsql/bird_mini_dev"
QUESTIONS_FILE = "data/mini_dev_postgresql.jsonl"
QUESTIONS_SHA256 = "ff8b561724d8e643bc906434e9e612cc43a782a385764f1c288ffe82c73cbc2c"

ARCHIVE_URL = "https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip"
ARCHIVE_SIZE = 800_943_648
# Measured on the archive downloaded on 04/12/2026 (the publisher gives no checksum).
ARCHIVE_SHA256 = "cc48ba16838204e4e214512030cb572eeb5f7bcdd999bae4b9b6ff12ec13b92f"

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "bird"
EXTRACT_DIR = RAW_DIR / "extracted"
DUMP_MEMBER = "minidev/MINIDEV_postgresql/BIRD_dev.sql"
TABLES_MEMBER = "minidev/MINIDEV/dev_tables.json"
DESCRIPTION_RE = re.compile(
    r"^minidev/MINIDEV/dev_databases/[^/]+/database_description/[^/]+\.csv$"
)
GRANTS_SQL = PROJECT_ROOT / "db" / "grants.sql"

# SQL a database dump has no reason to contain: shell commands, server settings, new roles,
# extensions, server-side files. Checked outside COPY data blocks only.
UNSAFE_SQL = re.compile(
    rb"\b(?:FROM\s+PROGRAM|TO\s+PROGRAM|ALTER\s+SYSTEM|CREATE\s+EXTENSION|CREATE\s+ROLE"
    rb"|CREATE\s+USER|ALTER\s+ROLE|DROP\s+DATABASE|lo_import|lo_export|pg_read_file"
    rb"|pg_read_binary_file|pg_ls_dir)\b",
    re.IGNORECASE,
)
# pg_dump writes "ALTER TABLE ... OWNER TO <the dumper's account>": that role does not exist here.
OWNER_LINE = re.compile(rb"^ALTER \w+(?: \w+)? \S+ OWNER TO \S+;\s*$")
COPY_START = re.compile(rb"^COPY .+ FROM stdin;\s*$")
COPY_END = b"\\."
CHUNK_BYTES = 1 << 20


class ChecksumError(Exception):
    """A downloaded file is not the expected one."""


class UnsafeDumpError(Exception):
    """The SQL dump contains something a plain data dump never needs."""


@dataclass
class MetadataReport:
    scoped_tables: int = 0
    comments: int = 0
    # Columns described in a CSV but absent from the database, as "table.column".
    unmatched: list[str] = field(default_factory=list)


@dataclass
class GoldReport:
    executed: int = 0
    errors: list[int] = field(default_factory=list)
    empty: list[int] = field(default_factory=list)
    messages: dict[int, str] = field(default_factory=dict)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: Path, expected: str) -> None:
    found = sha256_of(path)
    if found != expected:
        raise ChecksumError(f"{path}: SHA-256 is {found}, expected {expected}")


def download_questions(dest_dir: Path = RAW_DIR) -> Path:
    """Download the PostgreSQL questions from Hugging Face and check them."""
    from huggingface_hub import hf_hub_download

    path = Path(
        hf_hub_download(
            repo_id=QUESTIONS_REPO,
            repo_type="dataset",
            filename=QUESTIONS_FILE,
            local_dir=dest_dir,
        )
    )
    verify_sha256(path, QUESTIONS_SHA256)
    return path


def check_archive(zip_path: Path) -> None:
    """Fail with a clear message if the archive is missing, truncated or different."""
    if not zip_path.is_file():
        raise SystemExit(
            f"BIRD archive not found: {zip_path}\n"
            f"Download it from {ARCHIVE_URL} ({ARCHIVE_SIZE:,} bytes) into {zip_path.parent}"
        )
    size = zip_path.stat().st_size
    if size != ARCHIVE_SIZE:
        raise SystemExit(
            f"{zip_path} has {size:,} bytes, expected {ARCHIVE_SIZE:,}: "
            "the download is probably incomplete. Download it again."
        )
    verify_sha256(zip_path, ARCHIVE_SHA256)


def _wanted(name: str) -> bool:
    return name in (DUMP_MEMBER, TABLES_MEMBER) or bool(DESCRIPTION_RE.match(name))


def extract_archive(zip_path: Path, dest_dir: Path = EXTRACT_DIR) -> Path:
    """Extract the dump, dev_tables.json and the column descriptions; return the dump path.

    The .sqlite copies of the databases (1.5 GB) and the MySQL dump are left in the zip.
    Files already extracted with the right size are kept.
    """
    dest_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            if info.is_dir() or not _wanted(info.filename):
                continue
            relative = PurePosixPath(info.filename).relative_to("minidev")
            target = (dest_root / relative).resolve()
            if not target.is_relative_to(dest_root):
                raise UnsafeDumpError(f"archive member escapes {dest_root}: {info.filename}")
            if target.is_file() and target.stat().st_size == info.file_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as out:
                shutil.copyfileobj(source, out, CHUNK_BYTES)
    return dest_root / PurePosixPath(DUMP_MEMBER).relative_to("minidev")


def _statement_lines(lines: Iterable[bytes]) -> Iterator[tuple[int, bytes, bool]]:
    """Yield (line number, line, is_statement): COPY data lines are not statements."""
    in_copy = False
    for number, line in enumerate(lines, start=1):
        if in_copy:
            if line.rstrip(b"\r\n") == COPY_END:
                in_copy = False
            yield number, line, False
            continue
        if COPY_START.match(line):
            in_copy = True
        yield number, line, True


def preflight_dump(sql_path: Path) -> None:
    """Refuse a dump with psql meta-commands or unsafe SQL, before anything runs."""
    with sql_path.open("rb") as f:
        for number, line, is_statement in _statement_lines(f):
            if not is_statement:
                continue
            stripped = line.lstrip()
            if stripped.startswith(b"\\"):
                raise UnsafeDumpError(f"line {number}: psql meta-command {stripped[:60]!r}")
            if not stripped.startswith(b"--") and UNSAFE_SQL.search(line):
                raise UnsafeDumpError(f"line {number}: unsafe SQL {stripped[:80]!r}")


def load_stream(lines: Iterable[bytes], restrict_key: str) -> Iterator[bytes]:
    """What psql receives: a restricted session, an empty schema, then the dump minus owners."""
    # \restrict (psql 17.6+) disables every meta-command until \unrestrict with this key,
    # which the dump cannot know: even a missed "\!" line could not run a shell command.
    yield f"\\restrict {restrict_key}\n".encode()
    yield b"SET client_min_messages = warning;\n"  # no NOTICE line per dropped table
    yield b"DROP SCHEMA IF EXISTS public CASCADE;\nCREATE SCHEMA public;\n"
    for _, line, is_statement in _statement_lines(lines):
        if is_statement and OWNER_LINE.match(line):
            continue
        yield line


def load_dump(sql_path: Path, settings: Settings | None = None) -> None:
    """Load the dump into the bird database in one transaction, then grant read access."""
    settings = settings or Settings()
    preflight_dump(sql_path)
    command = [
        "docker", "compose", "exec", "-T", "db",
        "psql", "--username", settings.pg_admin_user, "--dbname", "bird",
        # Query results (the dump's setval calls) go nowhere; errors still reach stderr.
        "--single-transaction", "--quiet", "--no-psqlrc", "--output", "/dev/null",
        "-v", "ON_ERROR_STOP=1",
    ]  # fmt: skip
    restrict_key = secrets.token_hex(16)
    psql = subprocess.Popen(command, cwd=PROJECT_ROOT, stdin=subprocess.PIPE)
    try:
        with sql_path.open("rb") as dump:
            for chunk in load_stream(dump, restrict_key):
                psql.stdin.write(chunk)
        psql.stdin.close()
    except OSError:
        # psql stopped on an error and closed its input; it printed the reason already.
        pass
    if psql.wait() != 0:
        raise SystemExit(f"psql failed (exit code {psql.returncode}); bird was left unchanged.")
    with psycopg.connect(admin_dsn("bird", settings), autocommit=True) as conn:
        conn.execute(GRANTS_SQL.read_text(encoding="utf-8"))
        # Planner statistics now, not whenever autovacuum gets to it: right after a load,
        # a query planned without them timed out at 15 s instead of taking 0.1 s.
        conn.execute("VACUUM (ANALYZE)")


def _normalized(name: str) -> str:
    """Compare column names without case or extra spaces ("full name " matches "Full Name")."""
    return " ".join(name.split()).lower()


def _read_description(path: Path) -> list[dict[str, str]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")  # 4 of the 75 files are not UTF-8
    return list(csv.DictReader(io.StringIO(text)))


def apply_metadata(extract_dir: Path, dsn: str) -> MetadataReport:
    """Store BIRD's column descriptions as comments, and each table's database in meta.table_scope.

    The 11 BIRD databases share the public schema; meta.table_scope tells which tables belong
    to which database (db_id), so the agent sees only the tables of its question's database.
    Runs in one transaction and can be run again.
    """
    minidev = extract_dir / PurePosixPath(TABLES_MEMBER).relative_to("minidev").parent
    databases = json.loads((minidev / "dev_tables.json").read_text(encoding="utf-8"))
    scope = {table.lower(): db["db_id"] for db in databases for table in db["table_names_original"]}
    report = MetadataReport(scoped_tables=len(scope))
    role = sql.Identifier(READONLY_ROLE)
    with psycopg.connect(dsn) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS meta")
        conn.execute("DROP TABLE IF EXISTS meta.table_scope")
        conn.execute(
            "CREATE TABLE meta.table_scope (table_name text PRIMARY KEY, scope text NOT NULL)"
        )
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO meta.table_scope VALUES (%s, %s)", scope.items())
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA meta TO {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT ON meta.table_scope TO {}").format(role))

        columns: dict[str, dict[str, tuple[str, str]]] = {}
        for table, column in conn.execute(
            "SELECT c.relname, a.attname FROM pg_class c"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped"
            " WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')"
        ):
            columns.setdefault(table.lower(), {})[_normalized(column)] = (table, column)

        for path in sorted(minidev.glob("dev_databases/*/database_description/*.csv")):
            table_columns = columns.get(path.stem.lower(), {})
            for row in _read_description(path):
                name = row.get("original_column_name") or ""
                found = table_columns.get(_normalized(name))
                if found is None:
                    report.unmatched.append(f"{path.stem.lower()}.{name.strip()}")
                    continue
                parts = (row.get("column_description"), row.get("value_description"))
                comment = "\n".join(part.strip() for part in parts if part and part.strip())
                if not comment:
                    continue
                table, column = found
                conn.execute(
                    sql.SQL("COMMENT ON COLUMN {} IS {}").format(
                        sql.Identifier("public", table, column), sql.Literal(comment)
                    )
                )
                report.comments += 1
    report.unmatched.sort()
    return report


def read_questions(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def check_gold_sql(questions: Path, dsn: str) -> GoldReport:
    """Run every reference query, as the agent would (read-only role, its timeout)."""
    report = GoldReport()
    with psycopg.connect(dsn, autocommit=True) as conn:
        for question in read_questions(questions):
            qid = question["question_id"]
            try:
                rows = conn.execute(question["SQL"]).fetchall()
            except psycopg.Error as error:
                report.errors.append(qid)
                report.messages[qid] = f"{type(error).__name__}: {str(error).splitlines()[0]}"
                continue
            report.executed += 1
            if not rows:
                report.empty.append(qid)
    return report


def _print_metadata(report: MetadataReport) -> None:
    print(f"tables with a scope: {report.scoped_tables}, column comments: {report.comments}")
    if report.unmatched:
        print(f"  described but not in the database: {', '.join(report.unmatched)}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if len(args) == 1 else ""
    questions_path = RAW_DIR / QUESTIONS_FILE
    dump_path = EXTRACT_DIR / PurePosixPath(DUMP_MEMBER).relative_to("minidev")
    try:
        if command == "questions":
            path = download_questions()
            print(f"{len(read_questions(path))} questions, SHA-256 OK: {path}")
        elif command == "extract":
            check_archive(RAW_DIR / "minidev.zip")
            print(f"extracted: {extract_archive(RAW_DIR / 'minidev.zip')}")
        elif command == "load":
            load_dump(dump_path)
            print("bird loaded, read access granted to analyst_ro")
            # The reload recreated the tables, and their comments with them.
            _print_metadata(apply_metadata(EXTRACT_DIR, admin_dsn("bird")))
        elif command == "describe":
            _print_metadata(apply_metadata(EXTRACT_DIR, admin_dsn("bird")))
        elif command == "check":
            report = check_gold_sql(questions_path, readonly_dsn("bird"))
            print(f"executed: {report.executed}, errors: {len(report.errors)}, "
                  f"empty results: {len(report.empty)}")  # fmt: skip
            for qid, message in report.messages.items():
                print(f"  question {qid}: {message}")
            if report.empty:
                print(f"  empty: {report.empty}")
            return 1 if report.errors or report.empty else 0
        else:
            print("usage: python -m loaders.bird questions|extract|load|describe|check")
            return 2
    except (ChecksumError, UnsafeDumpError) as error:
        raise SystemExit(str(error)) from error
    except psycopg.OperationalError as error:
        raise SystemExit(
            "PostgreSQL is not reachable: start it with `docker compose up -d db`"
        ) from error
    return 0


if __name__ == "__main__":
    sys.exit(main())
