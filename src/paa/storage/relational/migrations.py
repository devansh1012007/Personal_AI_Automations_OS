"""Schema migrations — the step list that carries a database between versions.

Why this module exists
----------------------
``schema_sqlite.sql`` and ``schema_postgres.sql`` are *create-from-scratch*
scripts: every statement in them is ``CREATE ... IF NOT EXISTS``. That makes
them a perfect description of a brand-new database and a **useless** upgrade
path, because ``CREATE TABLE IF NOT EXISTS`` does not add a column to a table
that already exists. A schema change therefore only ever reached a database
that did not yet exist.

The first schema change this repository ever attempted — the
``arrival_seq`` ordering columns, and JSON documents stored as text rather
than ``JSONB`` — found that gap. The version marker existed
(``schema_migrations``), but a marker is not machinery: nothing ever read it
to decide *what* to run. So this module supplies the missing half.

The model
---------
A database's **version** is the highest schema version it conforms to. A
fresh database is created from the ``.sql`` file, which describes the current
shape, and is recorded at the current version. An existing database is
carried forward one version at a time by the :data:`MIGRATIONS` list: each
migration is a set of **steps**, and each step is a set of **guarded
statements**.

A step is *guarded* because a migration must be safe to re-run. The guard is
a statement that returns a row when the guarded work is **still needed** and
no row when it is not; the statements run only when the guard comes back
with a row. So a crash between two statements of a step leaves the step
unapplied, and the next start re-runs it — and re-running it is a no-op for
the parts that already landed. The version row is written only after every
step of the migration has run, so the version is never ahead of the shape.

The two engines spell their DDL differently, so a step carries both halves.
That is not a layering violation: the DDL that carries a schema from one
version to the next *is* engine-specific by nature. What stays shared is the
*decision* — which versions are missing, which statements are guarded, and
what a version means — and that lives here.

One runner, two engines
-----------------------
The *algorithm* — read the version log, decide what the database is, carry it
forward one version at a time, write the version row last — is engine-
independent, and it lives in :class:`MigrationRunner` below. What the two
backends still own is the residue that genuinely differs:

* the DDL text (the ``.sql`` file, and the per-engine halves of a step),
* the version-recording statement,
* the substrate string and the engine name,
* how a DDL script is applied atomically, and how a statement is run outside
  a transaction.

Two copies of the runner would be two copies of the *rules* — and a fix to one
would silently not land in the other, which is the failure mode this module
is supposed to prevent everywhere else.

Telling a fresh database from an old one
-----------------------------------------
A database with no version rows is either brand new or a real database whose
version was never recorded. The old build applied the schema and recorded the
version as two separate statements, so a crash in between left tables with no
version row. Those are two different situations and they must not be
confused: treating a real database as new would stamp it with a version its
shape does not have, and no later start would ever repair it, because the
version it claims is the version that says it needs no repair.

So the runner asks the *catalog* rather than the log, and the catalog answers
in three states:

``FRESH``
    No runtime table at all. The ``.sql`` file is applied, and every version
    up to the current one is recorded.
``V1_COMPLETE``
    Every table the base version declares is present. This is a database at
    the base version whose version was never written down, and it is
    migrated forward.
``INCOMPLETE``
    *Some* of the tables are present. This is not a database at any version:
    it is the shape a schema application leaves behind when it is interrupted
    half-way, and it is refused with a message that names what is missing —
    and what is there that the runtime does not use, because a refusal that
    names half of what it found reads as a partial report. Migrating it would
    produce a database whose version log describes a shape it does not have.

An **extra** table — one the runtime does not use — is not a refusal. It is
not evidence of a broken schema: a database may carry a table this build
does not know about, and a missing table *is* evidence. So an extra table is
named in the refusal when something is missing, and reported at info level
when the database is accepted.

The expected table set is read from the ``.sql`` file rather than written out
here, so a table added to the schema cannot be forgotten here. The reader
that parses the file lives in :mod:`paa.storage.relational.schema_parser`,
because the runtime and the parity test have to agree on what a table in
the file *is* — the test used to carry its own copy of the parser, and two
copies of a DDL lexer is one copy too many. It is a lexer rather than a
regular expression because a *phantom* name is not a cosmetic error: a
table the reader invented is a table the runtime refuses a whole database
over.

The schema file is applied **atomically**. On PostgreSQL that is free: the
whole file is one statement inside one transaction. On SQLite it is not:
``executescript`` runs the file statement by statement in autocommit, so a
failure half-way through leaves the tables it created behind — and a database
in that state is indistinguishable, to a naive reader, from a database at the
base version. The SQLite backend therefore applies the file inside a
transaction of its own; see
:meth:`paa.storage.relational.database.Database._apply_ddl`.

**The DDL is atomic; the version rows follow it.** They are not one
transaction, and this module does not pretend that they are. A version row
is a claim about a shape, so it must never be written *ahead* of the shape
it describes; the rows are therefore written in a **following** transaction
— and the log they go into is itself created by the schema, so the rows
cannot be written before it either. A crash in the window between the two
leaves a database with all the tables and no version rows.

That window is not a mystery state, and it is covered by the rule above: a
database with the tables and an empty log is a database at the base version,
and it is migrated forward. What makes that safe is the two properties the
rest of this module already has — the runner asks the *catalog* rather than
the log, so what it finds in the window is a shape it can reason about
rather than an absence it has to interpret; and every guard tests the
*effect* of its step rather than a counter, so re-running a step that has
already landed changes nothing.

For a **migration** the window does not exist: a version's steps and its
version row are written in the *same* transaction, so a step that fails
leaves the database at the version it was at, with no row claiming
otherwise. The window is only ever between the initial application of the
schema and the first version row.

One connection, one schema, one lock
------------------------------------
The migration runs on **one** connection, and it is not a pooled one.

One connection, because the schema file's ``CREATE TABLE`` statements are
unqualified, and an unqualified name lands in whichever schema the
connection's ``search_path`` resolves to. Resolving the schema on one
connection and applying the file on another is a race with the session
state, and the pool makes it worse rather than better: a pooled connection
is handed back with its session state intact, so one ``SET search_path``
anywhere would move the resolution and the DDL together, into a schema
nobody chose. So the runner resolves the schema on the connection it then
applies the file on, and every statement it issues afterwards either names
the schema explicitly or is the version log's own ``CREATE TABLE`` — which
the same connection places in the schema the runner resolved.

One lock, because two processes may start at once. On PostgreSQL the
transport takes an advisory lock for the whole migration, so the second
process waits rather than re-running the first one's steps underneath it —
a redundant re-run is *meant* to be harmless (every guard tests the effect
of its step, not a counter), but it was not harmless: two processes
migrating the same database at once raced each other onto an identity
column, and the loser failed its start-up. On SQLite no lock is needed:
every write the runtime opens is an exclusive one.

SPEC DEVIATION (docs/adr/0025): the RFC assumed the two substrates were
interchangeable because their DDL was kept column-for-column identical. It
was not sufficient — the divergence is in the SQL dialect, in the value types,
and in the DDL that upgrades one to the next. See
``docs/adr/0025-postgres-dialect-seam.md``.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final, Literal, Protocol

import structlog

from paa.core.errors import StorageError
from paa.storage.relational.connection import TransactionConnection
from paa.storage.relational.dialect import fold_case
from paa.storage.relational.errors import QueryRejected, SchemaVersionError
from paa.storage.relational.like import JSONB_DEFAULT_PATTERN
from paa.storage.relational.schema_parser import (
    SchemaParseError,
    SchemaTable,
    parse_tables,
    parse_virtual_tables,
)

log = structlog.get_logger(__name__)

__all__ = [
    "ARRIVAL_SEQUENCES",
    "ARRIVAL_TRIGGERS",
    "BASE_SCHEMA_VERSION",
    "INSERT_VERSION_POSTGRES",
    "INSERT_VERSION_SQLITE",
    "JSONB_COLUMNS",
    "JSONB_COLUMN_COUNT",
    "MIGRATIONS",
    "SCHEMA_PLACEHOLDER",
    "SCHEMA_VERSION",
    "SESSION_WINDOW_INDEX",
    "VERSION_LOG_TABLE",
    "ArrivalSequence",
    "Engine",
    "EngineStep",
    "GuardedStatement",
    "Migration",
    "MigrationRunner",
    "MigrationStep",
    "MigrationTransport",
    "SchemaTable",
    "description_for",
    "pending",
    "runtime_tables",
    "schema_ddl",
    "schema_file",
]

#: The two relational engines this module speaks for.
#:
#: A closed set rather than a free string: the engine name picks a ``.sql``
#: file, a version-recording statement and a statement dialect, and a typo
#: in any of them is a runtime failure in the middle of a migration. Naming
#: the two values moves that failure to the type checker.
Engine = Literal["sqlite", "postgres"]

#: The schema version the ``.sql`` files describe.
#:
#: Version 1 is the initial PAA v4.1 schema — the shape the two ``.sql``
#: files were born with. Every version above it is a migration in
#: :data:`MIGRATIONS`.
BASE_SCHEMA_VERSION = 1

#: The table the schema version log lives in.
#:
#: It is the runner's own bookkeeping rather than one of the runtime's
#: tables, so it is not part of the set a database at the base version is
#: expected to have: a database that predates the log is still a database at
#: the base version, and the log is created for it when the first version
#: row is written.
VERSION_LOG_TABLE = "schema_migrations"

#: The token a PostgreSQL statement carries where the target schema goes.
#:
#: The schema is not known when the step is written — it is the
#: connection's ``search_path`` that decides where an unqualified name
#: would land, so it is resolved from the connection when the migration
#: runs. The statement carries this token where the schema belongs, and
#: the runner replaces it with the schema it resolved, so the guard and
#: the statement the guard guards act on the same object.
SCHEMA_PLACEHOLDER = "$schema$"

#: How a version is recorded, per engine.
#:
#: The two spellings differ because the engines' conflict syntax differs, not
#: because the meaning does: one row per version, the version it reached, and
#: what that version changed.
#:
#: The PostgreSQL spelling carries the schema placeholder, like the migration
#: statements do. The log has to be the log of the schema the migration is
#: carrying: a log that lives in another schema describes another schema's
#: shape, and a runner that believed it would skip the migrations that
#: repair this one.
INSERT_VERSION_SQLITE = (
    "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
    "VALUES (?, ?, ?)"
)
INSERT_VERSION_POSTGRES = (
    "INSERT INTO $schema$.schema_migrations(version, applied_at, description) "
    "VALUES (?, ?, ?) ON CONFLICT (version) DO NOTHING"
)

#: The version-recording statement, by engine.
_RECORD_VERSION_SQL: dict[Engine, str] = {
    "sqlite": INSERT_VERSION_SQLITE,
    "postgres": INSERT_VERSION_POSTGRES,
}

#: The statement that lists the tables a database holds, by engine.
#:
#: SQLite has one schema, so the question has one answer; PostgreSQL has as
#: many as the search path names, and the answer is the schema the
#: unqualified names resolve to — the same one the guards ask about and the
#: DDL names.
_LIST_TABLES_SQL: dict[Engine, str] = {
    "sqlite": (
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ),
    "postgres": "SELECT tablename FROM pg_tables WHERE schemaname = ?",
}

#: The statement that reads the version log, by engine.
#:
#: The same on both engines, except that PostgreSQL names the schema the log
#: lives in: the log describes the shape of one schema, and the runner has
#: to read the log of the schema it is carrying.
_VERSION_ROWS_SQL: dict[Engine, str] = {
    "sqlite": "SELECT version FROM schema_migrations ORDER BY version",
    "postgres": "SELECT version FROM $schema$.schema_migrations ORDER BY version",
}

#: The statement that resolves the schema an unqualified name lands in.
#:
#: ``current_schema()`` is the first schema in the search path that exists,
#: which is exactly where an unqualified ``CREATE TABLE`` puts its table and
#: exactly where an unqualified ``SELECT`` reads it from.
_CURRENT_SCHEMA_SQL = "SELECT current_schema()"

#: The schema file each engine's DDL comes from.
_SCHEMA_FILES: dict[Engine, Path] = {
    "sqlite": Path(__file__).with_name("schema_sqlite.sql"),
    "postgres": Path(__file__).with_name("schema_postgres.sql"),
}


#: PostgreSQL's SQLSTATE for "undefined table" — the code the server reports
#: when the statement names a relation that does not exist.
_UNDEFINED_TABLE_SQLSTATE = "42P01"


def _is_absent_version_log(exc: QueryRejected) -> bool:
    """Whether a rejected version-log read means only "the table is absent".

    ``_version_rows`` reads the absence of the version-log table as "no
    log", and every other rejection as a real failure. The two engines
    report the missing table in their own vocabularies, and each arrives
    here already translated, so the discriminator is per engine:

    * PostgreSQL: ``_translate_postgres_error`` stores the SQLSTATE in the
      neutral error's ``details``, so ``undefined_table`` is read back from
      there (``42P01``).
    * SQLite: ``translate_sqlite_error`` keeps the driver's wording in the
      message, and a missing table is always reported as "no such table" —
      a missing *view* or *index* would arrive on the version-log read only
      if the log were never a table at all, which the absence reading also
      covers.

    Everything else — a rejected read on a log that *exists*, a contention
    failure, a malformed statement — is a real failure, and the caller
    re-raises it: a database whose log cannot be read is not a database
    that needs creating.
    """
    if exc.details.get("sqlstate") == _UNDEFINED_TABLE_SQLSTATE:
        return True
    return "no such table" in exc.message.lower()


@dataclass(frozen=True, slots=True)
class GuardedStatement:
    """Statements that run only when the guard says they are still needed.

    ``guard`` is a statement that returns a row when the guarded work has
    **not** been done yet, and no row when it has. It takes the parameters in
    ``guard_params`` and is expected to take no more than a handful — a
    table name and a column name, usually.

    ``statements`` are applied in order when the guard comes back with a row.
    An empty tuple means "this engine has nothing to do for this part".

    The guard tests the **effect** the statements have, and only that
    effect. A guard that some *other* statement is responsible for
    producing would be satisfied by that statement's work and would stop
    this block from ever running — the failure this rule prevents is
    concrete: a step that adds a column and then fills it has two states to
    repair, "the column does not exist" and "the column exists but was
    never filled", and one guard for both would be satisfied by the
    statement that adds the column, so the backfill would never run.

    Several statements may share **one** guard when they are steps towards
    one effect rather than repairs of separate states, and when the guard
    asks about the *finished* effect rather than an intermediate one. The
    PostgreSQL ``arrival_seq`` step is that case: its six statements — add
    the column, number the rows that are there, forbid nulls, drop any
    identity, attach an identity, and move the sequence past the rows that
    are there — all serve the single effect "this table has a monotonic
    insertion order", and the guard asks whether that effect is present:
    the column is there, it is an identity, it was generated *always*, and
    it is not nullable. The six therefore run together or not at all, and
    they are ordered so that the last of them leaves the finished effect
    the guard asks about. A guard on an *intermediate* state — "the column
    exists" — would be the mistake: the add would satisfy it and the
    backfill would never run.

    ``schema_scoped`` marks a guard that reads the catalog of one named
    schema — every ``information_schema`` guard on PostgreSQL, because that
    catalog spans every schema the user can see, while the statement the
    guard guards acts on one. Such a guard names the schema through
    :data:`SCHEMA_PLACEHOLDER`, exactly as the statement it guards does,
    and the runner renders the schema into it.

    The schema is *in the statement* rather than appended to the
    parameters because a parameter is a **value** and a schema is an
    **identifier**: it cannot be bound, it has to be written in. And a
    guard whose parameters and whose placeholders could disagree — the
    schema last, the guard's own parameters first — is a silent trap: a
    mis-ordered guard matches no row, so the step is skipped, and the
    version row is written anyway. A database that claims a shape it does
    not have is exactly what this module exists to prevent.

    Where the schema appears in the statement it appears in one of two
    forms, and the form follows what the schema is *doing* there. A
    statement that **names** an object — ``ALTER TABLE
    $schema$.queue_messages …`` — carries the schema as a quoted
    identifier. A guard that **compares** the catalog's ``table_schema``
    column against the schema it means carries it as a quoted
    **literal**: ``AND table_schema = '<schema>'``, because ``"paa"`` in
    that position would name a *column* called ``paa``, and the
    comparison would fail with "column does not exist" rather than match.
    Both are rendered into the statement; see
    :meth:`MigrationRunner._render` and
    :meth:`MigrationRunner._render_comparison`.
    """

    guard: str
    guard_params: tuple[Any, ...]
    statements: tuple[str, ...]
    schema_scoped: bool = False
    #: An optional Python-executed action for effects no SQL can express.
    #:
    #: PLAN:integration-fix:P003 (ADR-0029): the stored normalisation
    #: backfill folds in Python via :func:`fold_case` - an SQL
    #: ``lower()`` backfill would reintroduce the engine fold this
    #: migration exists to close. When set, the runner calls it with
    #: the migration transaction connection after the guard fires,
    #: before (and in addition to) any ``statements``. It must be
    #: re-runnable: re-running it on a database the guard says is
    #: finished changes nothing.
    python: Callable[[TransactionConnection], Awaitable[None]] | None = None


@dataclass(frozen=True, slots=True)
class EngineStep:
    """One engine's half of a migration step.

    An ordered list of guarded statements. The order matters: a step that
    adds a column and then fills it needs the add to come first.
    """

    guarded: tuple[GuardedStatement, ...] = ()

    def __bool__(self) -> bool:
        """Whether this engine has anything to do for the step."""
        return bool(self.guarded)


@dataclass(frozen=True, slots=True)
class MigrationStep:
    """One unit of work inside a migration.

    ``table`` and ``column`` name what the step is about, and they are
    **interpolated into the statements** — the SQL a step carries is written
    from these two names rather than spelling them out a second time, so
    there is one source of truth for what the step touches and a renamed
    column cannot leave the SQL pointing at the old one. They are also what
    a reader, a test, and the shape comparison use to describe the step.
    """

    description: str
    table: str
    column: str
    sqlite: EngineStep
    postgres: EngineStep

    def for_engine(self, engine: Engine) -> EngineStep:
        """The half of this step that belongs to ``engine``."""
        if engine == "sqlite":
            return self.sqlite
        if engine == "postgres":
            return self.postgres
        raise ValueError(f"unknown relational engine: {engine!r}")


@dataclass(frozen=True, slots=True)
class Migration:
    """One schema version, and the steps that reach it."""

    version: int
    description: str
    steps: tuple[MigrationStep, ...]


def pending(current: int) -> tuple[Migration, ...]:
    """The migrations a database at ``current`` still needs.

    Ordered by version, and contiguous: a database at version *n* runs every
    migration above *n* in turn.
    """
    return tuple(m for m in MIGRATIONS if m.version > current)


def description_for(version: int) -> str:
    """What changed in schema version ``version``.

    The description is a property of the *version*, not of the act of
    migrating: a database created fresh from the ``.sql`` file conforms to
    every version at once, and a database that was migrated forward one
    version at a time conforms to the same versions. The two must read the
    same, or the log stops being a description of the database and starts
    being a description of how the database was born.
    """
    if version == BASE_SCHEMA_VERSION:
        return "initial PAA v4.1 schema"
    for migration in MIGRATIONS:
        if migration.version == version:
            return migration.description
    raise KeyError(f"unknown schema version: {version}")


# ---------------------------------------------------------------------------
# The schema files
# ---------------------------------------------------------------------------


def schema_file(engine: Engine) -> Path:
    """The ``.sql`` file that describes a fresh database on ``engine``."""
    try:
        return _SCHEMA_FILES[engine]
    except KeyError:
        raise ValueError(f"unknown relational engine: {engine!r}") from None


@cache
def schema_ddl(engine: Engine) -> str:
    """The DDL that creates a fresh database on ``engine``."""
    return schema_file(engine).read_text(encoding="utf-8")


@cache
def schema_tables(engine: Engine) -> dict[str, SchemaTable]:
    """Every table the engine's schema file declares.

    The reader is :func:`paa.storage.relational.schema_parser.parse_tables`,
    and it is a lexer rather than a regular expression: a string literal, a
    block comment or a nested expression is all a place where a reader can
    mistake text for code, and a *phantom* table is a table the runtime
    would refuse a whole database over.
    """
    path = schema_file(engine)
    return parse_tables(schema_ddl(engine), source=path.name)


@cache
def runtime_tables(engine: Engine) -> frozenset[str]:
    """The tables a database at the base version has.

    Read from the schema file rather than written out here, so that a table
    added to the schema cannot be forgotten here — a forgotten table is a
    database that is refused as incomplete, or one that is migrated as if it
    were whole when it is not.

    The version log is not one of them: it is the runner's own bookkeeping,
    and a database that predates it is still a database at the base version.
    """
    return frozenset(schema_tables(engine)) - {VERSION_LOG_TABLE}


@cache
def schema_virtual_tables(engine: Engine) -> frozenset[str]:
    """The virtual tables the engine's schema file declares.

    A virtual table (SQLite's FTS5) is a table the file declares but the
    reader does not report: it has no PostgreSQL equivalent, and the shadow
    tables the engine creates beside it are the engine's own bookkeeping.

    The runner needs the names anyway — to tell those shadow tables from a
    table nobody declared, when it compares the catalog against the schema.
    """
    path = schema_file(engine)
    return parse_virtual_tables(schema_ddl(engine), source=path.name)


@cache
def version_log_ddl(engine: Engine) -> str:
    """The ``CREATE TABLE`` for the version log, as the schema file writes it.

    Taken from the file — and from the file's *own text*, comments and all
    — so the log the runner writes into is the log the schema describes:
    same columns, same types, same strictness, and the same statement a
    fresh database was built from. A statement read from a stripped copy
    of the file would create a table whose recorded SQL differed from the
    one a fresh database gets: the same table, described two ways.
    """
    return schema_tables(engine)[VERSION_LOG_TABLE].statement


# ---------------------------------------------------------------------------
# Step builders
# ---------------------------------------------------------------------------

#: A note on the ``S608`` suppression markers below.
#:
#: Ruff's bandit rule fires on a statement that is *built* rather than
#: written, and a migration's statements are built: a step names its table
#: and its column, and the SQL is written from those two names so a
#: renamed column cannot leave the SQL pointing at the old one. The
#: marker goes where ruff **reports** the finding — which is the first
#: line of the statement, not necessarily the line that does the
#: interpolating. A line ruff does not report needs no marker, and adding
#: one would be reported itself as an unused ``noqa``.


@dataclass(frozen=True, slots=True)
class ArrivalSequence:
    """How one table's insertion-order column is produced.

    ``column`` is the column's name, ``trigger`` is the SQLite trigger that
    fills it, and ``order_column`` is the PostgreSQL column the backfill
    orders the rows that already exist by.

    All three live in one record because they are one fact about one table:
    the column, and the two engine-specific mechanisms that fill it. A
    migration that named the wrong ``order_column`` would still run, and
    would silently number the rows in the wrong order — so the name is not
    a parameter that can be mistyped at a call site, it is a value looked up
    from a table that has to exist.
    """

    column: str
    trigger: str
    order_column: str


#: The tables that carry an insertion-order column, and how each is filled.
#:
#: SQLite has no identity column, so the value is filled by a trigger that
#: copies the row's ``rowid``. A ``rowid`` is reused once the row that held
#: it is deleted — but it is reused only *after* being freed, so no two live
#: rows ever carry the same one, and the order among the live rows is still
#: the order they were written in. The backfill therefore uses ``rowid`` too:
#: the column has to mean the same thing before and after the migration, or
#: a row written before the migration could be given an arrival order that a
#: later row reuses.
#:
#: PostgreSQL has a real sequence behind an identity column, which is
#: monotonic and never reused by construction. That asymmetry is the reason
#: the two engines cannot share one statement, and it is the reason the
#: dialect seam exists at all.
ARRIVAL_SEQUENCES: dict[str, ArrivalSequence] = {
    "cold_lake_signals": ArrivalSequence(
        column="arrival_seq",
        trigger="trg_cold_signals_arrival",
        order_column="received_at",
    ),
    "queue_messages": ArrivalSequence(
        column="arrival_seq",
        trigger="trg_queue_messages_arrival",
        order_column="enqueued_at",
    ),
}

#: The trigger that fills each table's ``arrival_seq``, on SQLite.
#:
#: Named here rather than derived, because the same name appears in
#: ``schema_sqlite.sql`` — the schema file and the migration both create the
#: trigger, and a database created one way and a database migrated the other
#: way have to end up with the same trigger under the same name. The names
#: are also exported so the test that locks the two together reads them from
#: one place.
ARRIVAL_TRIGGERS: dict[str, str] = {
    table: sequence.trigger for table, sequence in ARRIVAL_SEQUENCES.items()
}


def _arrival_seq_step(table: str) -> MigrationStep:
    """The step that gives ``table`` a monotonic insertion-order column.

    The backfill numbers the rows that already exist, so that the column
    means the same thing for a row written before the migration as for one
    written after it. It cannot reconstruct the original insertion order —
    no column records it — so each engine uses its own native proxy for it:
    the rowid on SQLite, and the timestamp the row carries on PostgreSQL.
    What the backfill guarantees, on both engines, is a *total* order over
    the rows that exist, which is what the ``LIMIT`` cut needs.

    Three guarded statements on SQLite, one on PostgreSQL. The split matters:
    a column that exists but was never backfilled is a different state from
    a column that does not exist, and only the first of the three repairs
    the second.

    The PostgreSQL half names the schema through :data:`SCHEMA_PLACEHOLDER`: the
    statements act on one schema, and the guard that decides whether they
    are needed reads that same schema's catalog.

    Its six statements share **one** guard, and the guard asks about the
    finished effect — "this table has a monotonic insertion order" — rather
    than about an intermediate state. See :class:`GuardedStatement` for why
    that is the rule and what the alternative would break.

    The PostgreSQL half adds the column with ``ALTER TABLE ... ADD
    COLUMN``, which appends it. The migrated table's column order therefore
    matches the fresh schema's only because ``arrival_seq`` is the *last*
    column declared in ``schema_postgres.sql``; a column added to the schema
    file above it would leave a migrated database with a different column
    order from a fresh one. A test holds that position down.
    """
    sequence = ARRIVAL_SEQUENCES[table]
    column = sequence.column
    trigger = sequence.trigger
    return MigrationStep(
        description=f"{table} gains a monotonic insertion-order column",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM pragma_table_info(?) WHERE name = ?"
                        ")"
                    ),
                    guard_params=(table, column),
                    statements=(
                        f"ALTER TABLE {table} "
                        f"ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0",
                    ),
                ),
                GuardedStatement(
                    guard=f"SELECT 1 FROM {table} WHERE {column} = 0 LIMIT 1",  # noqa: S608
                    guard_params=(),
                    statements=(f"UPDATE {table} SET {column} = rowid",),  # noqa: S608
                ),
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'trigger' AND name = ?"
                        ")"
                    ),
                    guard_params=(trigger,),
                    statements=(
                        f"DROP TRIGGER IF EXISTS {trigger}",
                        (
                            f"CREATE TRIGGER {trigger} "  # noqa: S608
                            f"AFTER INSERT ON {table} "
                            "BEGIN "
                            f"  UPDATE {table} SET {column} = NEW.rowid "
                            "WHERE rowid = NEW.rowid; "
                            "END"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER} "
                        "    AND is_identity = 'YES' AND is_nullable = 'NO' "
                        "    AND identity_generation = 'ALWAYS'"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN IF NOT EXISTS {column} BIGINT",
                        (
                            f"UPDATE {SCHEMA_PLACEHOLDER}.{table} AS s "  # noqa: S608
                            f"SET {column} = ranked.rn "
                            "FROM ("
                            "  SELECT id, ROW_NUMBER() OVER (ORDER BY "
                            f"{sequence.order_column}, id) AS rn"
                            f"  FROM {SCHEMA_PLACEHOLDER}.{table}"
                            ") AS ranked "
                            "WHERE ranked.id = s.id"
                        ),
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ALTER COLUMN {column} SET NOT NULL",
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ALTER COLUMN {column} DROP IDENTITY IF EXISTS",
                        (
                            f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                            f"ALTER COLUMN {column} ADD GENERATED ALWAYS AS IDENTITY"
                        ),
                        (
                            "SELECT setval("  # noqa: S608
                            "  pg_get_serial_sequence('"
                            f"{SCHEMA_PLACEHOLDER}.{table}'"
                            f", '{column}'),"
                            f"  (SELECT COALESCE(MAX({column}), 0) + 1 "
                            f"  FROM {SCHEMA_PLACEHOLDER}.{table}),"
                            "  false)"
                        ),
                    ),
                ),
            )
        ),
    )


#: The JSON columns that were ``JSONB`` in schema version 1.
#:
#: A ``JSONB`` column re-serialises its value: the key order is normalised,
#: the numeric literals are re-rendered, and the whitespace is the server's.
#: The ledger hashes its payload and re-verifies it on read, so a round trip
#: through ``JSONB`` would make ``verify_chain`` report false tampering on
#: every event. The cold lake scans ``raw_payload``'s raw bytes for hostile
#: control characters, and ``JSONB`` would have re-serialised them out of
#: sight. Both columns are therefore text on both engines, and the bytes a
#: writer produced are the bytes that are stored.
#:
#: The third element of each row is the column's default, in the text form
#: the new schema uses. The type conversion carries the old default across
#: as a ``'{}'::jsonb`` literal, which casts to the right value but leaves
#: the catalog describing a default in terms of a type the column no longer
#: has. The default is therefore restated, so a migrated database and a
#: fresh one are identical down to the catalog.
#:
#: A column with no default has no default to restate, and gets no second
#: guarded block for one: a guard that can never fire is a statement that
#: can never run, and a statement that can never run is a place a bug can
#: hide.
JSONB_COLUMNS: tuple[tuple[str, str, str | None], ...] = (
    ("system_state_ledger", "payload", "{}"),
    ("system_state_snapshots", "projection", None),
    ("cold_lake_signals", "raw_payload", None),
    ("hot_serving_entity_index", "aliases", "[]"),
    ("hot_serving_entity_index", "attributes", "{}"),
    ("hot_serving_active_facts", "provenance", "{}"),
    ("hot_serving_unresolved_buffer", "incumbent_fact", None),
    ("hot_serving_unresolved_buffer", "challenger_fact", None),
    ("hot_serving_sessions", "metadata", "{}"),
    ("hot_serving_skill_registry", "input_schema", None),
    ("hot_serving_skill_registry", "output_schema", None),
    ("hot_serving_skill_registry", "required_permissions", "[]"),
    ("hot_serving_skill_registry", "invocation", "{}"),
    ("hot_serving_agent_registry", "allowed_tools", "[]"),
    ("hot_serving_agent_registry", "granted_permissions", "[]"),
    ("hot_serving_execution_runs", "telemetry", "{}"),
    ("hot_serving_evaluation_results", "findings", "[]"),
    ("hot_serving_recovery_marks", "manifest", None),
    ("queue_messages", "payload", None),
    ("marketplace_packages", "manifest", None),
)

#: How many columns version 3 converts.
#:
#: A fact about schema version 1 — the shape the repository was born with —
#: and not a fact about the list above: the two are held together by a test
#: that asserts the list has exactly this many entries and that every one
#: of them names a column the current schema still has.
JSONB_COLUMN_COUNT: Final[int] = 20


def _json_to_text_step(table: str, column: str, default: str | None) -> MigrationStep:
    """The step that retypes one ``JSONB`` column to text.

    SQLite's half is empty: its columns were always text, and its
    ``json_valid`` CHECK is the validity guarantee the server column no
    longer has. The server's half converts the column in place, and the
    default with it — a ``'{}'::jsonb`` default becomes a ``'{}'::text``
    default, which is the same value written the same way.

    Two guarded blocks, because they repair two different states: a column
    that is still ``jsonb``, and a column that is text but whose default is
    still expressed in terms of a type the column no longer has. One guard
    for both would let the first satisfy the second, and the default would
    keep naming ``jsonb`` forever.

    A column with no default has only the first state, and so only the
    first block.

    The second block's guard looks for ``::jsonb`` in the catalog's
    description of the default. That is a LIKE pattern, and it is bound as
    a parameter rather than written into the statement — the pattern itself
    lives in :mod:`paa.storage.relational.like` with every other one. The
    schema is named in the statement rather than appended to the
    parameters, for the reason :class:`GuardedStatement` gives.
    """
    guarded: list[GuardedStatement] = [
        GuardedStatement(
            guard=(
                "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                "  SELECT 1 FROM information_schema.columns "
                "  WHERE table_name = ? AND column_name = ? "
                f"    AND table_schema = {SCHEMA_PLACEHOLDER} AND data_type = 'text'"
                ")"
            ),
            guard_params=(table, column),
            schema_scoped=True,
            statements=(
                f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                f"ALTER COLUMN {column} TYPE TEXT USING {column}::text",
            ),
        )
    ]
    if default is not None:
        guarded.append(
            GuardedStatement(
                guard=(
                    "SELECT 1 FROM information_schema.columns "  # noqa: S608
                    "WHERE column_default LIKE ? "
                    "  AND table_name = ? AND column_name = ? "
                    f"  AND table_schema = {SCHEMA_PLACEHOLDER} "
                    "LIMIT 1"
                ),
                guard_params=(JSONB_DEFAULT_PATTERN, table, column),
                schema_scoped=True,
                statements=(
                    f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                    f"ALTER COLUMN {column} SET DEFAULT '{default}'",
                ),
            )
        )
    return MigrationStep(
        description=f"{table}.{column} stores its JSON as text, not as a parsed document",
        table=table,
        column=column,
        sqlite=EngineStep(),
        postgres=EngineStep(guarded=tuple(guarded)),
    )


def _trace_id_step(table: str, column: str) -> MigrationStep:
    """The step that puts every trace id in the same form on both substrates.

    A trace id is a UUID. SQLite stores it as text — whatever text it was
    given — and PostgreSQL's ``UUID`` column normalises whatever it is
    given to the hyphenated form. So a trace id written as 32 hex
    characters was stored in two different forms by the two substrates, and
    a join between a run row and the span that belongs to it matched on one
    and not on the other.

    The fix is at the source: trace ids are *written* in the hyphenated
    form, which both substrates then store identically. This step brings
    the rows that predate that in line — on SQLite, where the unhyphenated
    form is what is on disk. PostgreSQL needs nothing: its column has
    always normalised.
    """
    return MigrationStep(
        description="trace ids are stored in the canonical hyphenated form",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        f"SELECT 1 FROM {table} "  # noqa: S608
                        f"WHERE length({column}) = 32 LIMIT 1"
                    ),
                    guard_params=(),
                    statements=(
                        (
                            f"UPDATE {table} SET {column} = "  # noqa: S608
                            f"  substr({column}, 1, 8) || '-' || "
                            f"substr({column}, 9, 4) || '-' || "
                            f"substr({column}, 13, 4) || '-' || "
                            f"substr({column}, 17, 4) || '-' || "
                            f"substr({column}, 21, 12) "
                            f"WHERE length({column}) = 32"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(),
    )


def _tier_step(table: str, column: str) -> MigrationStep:
    """The step that gives ``table`` its tier ladder position (ADR-0037).

    PLAN:integration-fix:P009 — the columns exist only on
    ``hot_serving_active_facts``, in both schemas. The migration backfills
    every pre-existing row to **T2**, the 90-day default, deterministically
    and in the migration itself: no Settings flag, because a flag would let
    two deployments backfill differently under one schema version.

    Two guarded blocks per engine, one per effect. The order matters:

    1. add the column — ``TEXT NOT NULL DEFAULT 'T2'`` with the named CHECK
       ``ck_fact_tier`` so a hostile tier is refused by the schema, not by
       the sweeper's goodwill.
    2. backfill — ``UPDATE ... SET tier = 'T2' WHERE tier IS NULL``.

    The backfill assigns *only* rows that never got a tier: pre-existing
    rows already read ``'T2'`` through the column default the moment the
    add commits, and a row already at T0-T4 (moved by the sweeper) must
    never be reset to T2 by a repaired hole in the migration. Its part in
    the step is to repair the one state the add cannot reach — the column
    exists but the rows were never assigned a tier, which is exactly the
    crash-mid-step state the guard-on-effect rule exists for. A single
    guard over both effects would be satisfied by the add, and the backfill
    would never run. ``tier_updated_at`` is deliberately left NULL on
    backfilled rows: NULL is the "never moved" mark the sweeper reads.

    The add uses the ``pragma_table_info`` guard on SQLite (which has no
    ``ADD COLUMN IF NOT EXISTS``) and the ``information_schema`` guard with
    ``schema_scoped=True`` on PostgreSQL, following ``_arrival_seq_step``.
    The backfill's guard is a data guard, not a catalog guard — it asks
    whether any row still lacks a tier — so it carries no schema placeholder
    on either engine. That is *not* the ``_arrival_seq_step`` PostgreSQL
    shape: that step has a single ``schema_scoped`` catalog guard covering
    all of its statements, with no separate data guard. On PostgreSQL the
    backfill guard's unqualified name resolves through the ``search_path``
    the runner resolved the schema through, while the backfill statement
    itself is placeholder-qualified — guard and statement act on the same
    table for the single-schema deployments this migration targets. A
    multi-schema ``search_path`` with a same-named table elsewhere could
    in principle guard one schema and write another; ``_guard_for`` only
    renders ``schema_scoped`` guards, so a qualified data guard is not
    constructible today, and no behaviour is changed by this note.

    The named CHECK lands in the same position on a migrated table as in
    the ``.sql`` files: SQLite splices a new column's definition before the
    table constraints in the stored statement, so a column-level constraint
    reads first on a migrated database too — which is why the schemas
    declare it on the column rather than as a trailing table constraint.
    """
    return MigrationStep(
        description=f"{table} gains the T0-T4 tier ladder position (ADR-0037)",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM pragma_table_info(?) WHERE name = ?"
                        ")"
                    ),
                    guard_params=(table, column),
                    statements=(
                        f"ALTER TABLE {table} "
                        f"ADD COLUMN {column} TEXT NOT NULL DEFAULT 'T2' "
                        f"CONSTRAINT ck_fact_tier "
                        f"CHECK ({column} IN ('T0', 'T1', 'T2', 'T3', 'T4'))",
                    ),
                ),
                GuardedStatement(
                    guard=f"SELECT 1 FROM {table} WHERE {column} IS NULL LIMIT 1",  # noqa: S608
                    guard_params=(),
                    statements=(f"UPDATE {table} SET {column} = 'T2' WHERE {column} IS NULL",),  # noqa: S608
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER}"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN {column} TEXT NOT NULL DEFAULT 'T2' "
                        f"CONSTRAINT ck_fact_tier "
                        f"CHECK ({column} IN ('T0', 'T1', 'T2', 'T3', 'T4'))",
                    ),
                ),
                GuardedStatement(
                    # A data guard: the finished effect is "no row lacks a
                    # tier", asked the same way on both engines. It carries
                    # no schema placeholder — unqualified resolution follows
                    # the search path the runner resolved — so _render never
                    # turns it into a quoted literal in name position.
                    guard=f"SELECT 1 FROM {table} WHERE {column} IS NULL LIMIT 1",  # noqa: S608
                    guard_params=(),
                    statements=(
                        f"UPDATE {SCHEMA_PLACEHOLDER}.{table} "  # noqa: S608
                        f"SET {column} = 'T2' WHERE {column} IS NULL",
                    ),
                ),
            )
        ),
    )


def _tier_updated_at_step(table: str, column: str) -> MigrationStep:
    """The step that adds the tier-move timestamp column (ADR-0037).

    ``tier_updated_at`` is nullable by design: NULL is the mark of a fact
    that has never moved, which is what every backfilled row is. It is its
    own step, with its own guard, so a crashed first half of the migration
    never silently skips it behind the tier column's guard. In the schema
    files this column is declared last so the fresh column order and the
    migrated one agree — the same discipline the ``arrival_seq`` steps
    follow.
    """
    return MigrationStep(
        description=f"{table} records when a fact last moved tiers (ADR-0037)",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM pragma_table_info(?) WHERE name = ?"
                        ")"
                    ),
                    guard_params=(table, column),
                    statements=(
                        f"ALTER TABLE {table} ADD COLUMN {column} TEXT",
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER}"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN {column} TIMESTAMPTZ",
                    ),
                ),
            )
        ),
    )


def _span_parent_id_step(table: str, column: str) -> MigrationStep:
    """The step that makes a parent *span* id storable on the server.

    A span id is 64 bits — sixteen hex characters — and is not a UUID. The
    column that holds it was a ``UUID`` on PostgreSQL, which refused the
    only value it was ever given. It is text on both substrates now.
    """
    return MigrationStep(
        description="a parent span id is text, because a span id is not a UUID",
        table=table,
        column=column,
        sqlite=EngineStep(),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER} "
                        "    AND data_type = 'text'"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        (
                            f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                            f"ALTER COLUMN {column} TYPE TEXT "
                            f"USING {column}::text"
                        ),
                    ),
                ),
            )
        ),
    )


#: PLAN:integration-fix:P003 - name the FTS trigger step's triggers.
#:
#: The names match the schema file's triggers so a fresh database and a
#: migrated one end up with the same triggers under the same names. They
#: are literals here rather than read from the file, for the same reason
#: the arrival triggers are: the schema file and the migration both
#: create them, and the shape comparison holds the two together.
_FTS_TRIGGERS: tuple[str, ...] = (
    "trg_entity_fts_insert",
    "trg_entity_fts_delete",
    "trg_entity_fts_update",
)

#: The FTS5 query the contentless-index rebuild's guard probes with: the
#: OR of every three-character prefix a ``json.dumps`` ``ensure_ascii=True``
#: escape sequence can begin with (``\\u0`` .. ``\\uf``).
#:
#: Those grams are the fingerprint of *raw-text* trigrams — the tokens the
#: v5 sync indexed from the raw ``aliases`` blob, where every non-ASCII
#: alias was stored as its ``\\uXXXX`` escape. A freshly-built store's
#: index is populated from the normalised columns (``ensure_ascii=False``
#: text, so an alias is indexed as its own characters), and it can never
#: hold an escape-prefix gram; an index that still carries one is an index
#: the v5 sync populated and nothing rebuilt. Case-only differences are
#: deliberately not probed: the trigram tokenizer folds case on both the
#: indexed text and the query, so raw ``"Widget"`` and normalised
#: ``"widget"`` produce the same tokens and a raw-indexed row is already
#: indistinguishable from a fresh one.
_FTS_ESCAPE_GRAMS: str = " OR ".join(
    f'"\\u{digit}"' for digit in "0123456789abcdef"
)


def _entity_norm_column_step(table: str, column: str) -> MigrationStep:
    """The step that adds one stored-normalisation column (ADR-0029).

    PLAN:integration-fix:P003 - ``canonical_name_norm`` and
    ``aliases_norm`` on ``hot_serving_entity_index``, in both schemas.
    Nullable ``TEXT`` with no default and no CHECK: NULL is the
    "unnormalised" mark the backfill guard asks for, and no folded
    text can violate a constraint. ``NOT NULL`` would block the
    ``ADD COLUMN`` on a non-empty table without a default, and a
    default would be a lie about what the fold is.
    """
    return MigrationStep(
        description=f"{table} gains the stored-normalisation column {column}",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM pragma_table_info(?) WHERE name = ?"
                        ")"
                    ),
                    guard_params=(table, column),
                    statements=(
                        f"ALTER TABLE {table} ADD COLUMN {column} TEXT",
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER}"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN {column} TEXT",
                    ),
                ),
            )
        ),
    )


def _entity_fts_norm_step(table: str, column: str) -> MigrationStep:
    """The step that points the FTS5 sync at the normalised text.

    PLAN:integration-fix:P003 - the SQLite FTS table keeps its
    ``canonical_name, aliases`` column names, but the triggers now
    insert the normalised values into them. The candidate query is
    still ``MATCH`` over the same table; the tokens it searches are
    now the grams of the Python-folded, non-escaped text, so the
    SQLite candidate set is the same set PostgreSQL draws with
    ``LIKE`` over the normalised columns. The backfill runs after
    this step, but it does **not** rebuild the index row by row:
    the backfill's ``UPDATE`` fires this step's update trigger,
    whose ``'delete'`` half is handed the row's *old* normalised
    values — ``NULL`` for a row that has never been normalised —
    and a contentless FTS table's ``'delete'`` removes exactly
    the tokens it is handed, no more. The index is rebuilt by the
    dedicated step registered immediately after the backfill,
    :func:`_entity_fts_rebuild_step` (migrations.py:1482).
    PostgreSQL has no FTS table; its half is empty.
    """
    insert_trigger = "trg_entity_fts_insert"
    delete_trigger = "trg_entity_fts_delete"
    update_trigger = "trg_entity_fts_update"
    return MigrationStep(
        description=f"{table} FTS sync indexes the stored-normalised text",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'trigger' AND name = ? "
                        "  AND sql LIKE '%canonical_name_norm%'"
                        ")"
                    ),
                    guard_params=(insert_trigger,),
                    statements=(
                        f"DROP TRIGGER IF EXISTS {insert_trigger}",
                        (
                            f"CREATE TRIGGER {insert_trigger} "  # noqa: S608
                            f"AFTER INSERT ON {table} "
                            "BEGIN "
                            "  INSERT INTO hot_serving_entity_fts"
                            "(rowid, canonical_name, aliases) "
                            "  VALUES "
                            "(new.rowid, new.canonical_name_norm, "
                            "new.aliases_norm); "
                            "END"
                        ),
                    ),
                ),
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'trigger' AND name = ? "
                        "  AND sql LIKE '%canonical_name_norm%'"
                        ")"
                    ),
                    guard_params=(delete_trigger,),
                    statements=(
                        f"DROP TRIGGER IF EXISTS {delete_trigger}",
                        (
                            f"CREATE TRIGGER {delete_trigger} "  # noqa: S608
                            f"AFTER DELETE ON {table} "
                            "BEGIN "
                            "  INSERT INTO hot_serving_entity_fts"
                            "(hot_serving_entity_fts, rowid, "
                            "canonical_name, aliases) "
                            "  VALUES ('delete', old.rowid, "
                            "old.canonical_name_norm, "
                            "old.aliases_norm); "
                            "END"
                        ),
                    ),
                ),
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'trigger' AND name = ? "
                        "  AND sql LIKE '%canonical_name_norm%'"
                        ")"
                    ),
                    guard_params=(update_trigger,),
                    statements=(
                        f"DROP TRIGGER IF EXISTS {update_trigger}",
                        (
                            f"CREATE TRIGGER {update_trigger} "  # noqa: S608
                            f"AFTER UPDATE ON {table} "
                            "BEGIN "
                            "  INSERT INTO hot_serving_entity_fts"
                            "(hot_serving_entity_fts, rowid, "
                            "canonical_name, aliases) "
                            "  VALUES ('delete', old.rowid, "
                            "old.canonical_name_norm, "
                            "old.aliases_norm); "
                            "  INSERT INTO hot_serving_entity_fts"
                            "(rowid, canonical_name, aliases) "
                            "  VALUES "
                            "(new.rowid, new.canonical_name_norm, "
                            "new.aliases_norm); "
                            "END"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(),
    )


async def _backfill_entity_norm(conn: TransactionConnection) -> None:
    """Fill the stored-normalisation columns, folding in Python.

    PLAN:integration-fix:P003 - the backfill is Python-executed,
    never an SQL ``lower()`` backfill: the two engines' ``lower()``
    are the divergence this migration exists to close, and folding
    here with :func:`fold_case` is the one place the fold is
    decided. ``aliases_norm`` is the folded alias list as JSON
    text with ``ensure_ascii=False`` so a non-ASCII alias is
    visible to the count proxy; the raw ``aliases`` blob keeps
    its escaped form via ``database.dumps``. A corrupt alias blob
    (not JSON, or not a list) backfills to ``'[]'`` - the gate's
    view via ``loads`` with its fail-soft default - so the alias
    rung sees an empty list rather than an error.

    Re-runnable by construction: only rows whose normalised
    columns are ``NULL`` are read, and writing the same folded
    values again changes nothing. A crash mid-backfill rolls
    back with the migration transaction; a hand-built partial
    state (some rows filled, some ``NULL``) is repaired on
    re-run by filling the rest.
    Called only for rows whose normalised columns are ``NULL`` — i.e. rows
    the guard still sees as unnormalised. If a row's ``aliases`` blob is
    unparseable, it is still written as ``'[]'`` (the gate's fail-soft
    view), but the row is counted and the count is logged as
    ``migration.backfill_alias_corrupt`` so the loss is visible rather
    than silent. A fully-corrupt row never wedges the migration.
    """
    async with conn.execute(
        "SELECT id, canonical_name, aliases "
        "FROM hot_serving_entity_index "
        "WHERE canonical_name_norm IS NULL OR aliases_norm IS NULL"
    ) as cur:
        rows = await cur.fetchall()
    corrupt_alias_rows = 0
    for row in rows:
        canonical = str(row["canonical_name"])
        canonical_norm = fold_case(canonical)
        raw_aliases = row["aliases"]
        parsed: Any = []
        corrupt = False
        try:
            parsed = json.loads(raw_aliases) if isinstance(raw_aliases, str) else []
            if not isinstance(parsed, list):
                corrupt = True
        except (json.JSONDecodeError, UnicodeDecodeError):
            corrupt = True
        if corrupt:
            parsed = []
            corrupt_alias_rows += 1
        folded_aliases = [fold_case(str(alias)) for alias in parsed]
        aliases_norm = json.dumps(
            folded_aliases, ensure_ascii=False, separators=(",", ":")
        )
        await conn.execute(
            "UPDATE hot_serving_entity_index "
            "SET canonical_name_norm = ?, aliases_norm = ? WHERE id = ?",
            (canonical_norm, aliases_norm, str(row["id"])),
        )
    if corrupt_alias_rows:
        log.warning(
            "migration.backfill_alias_corrupt",
            corrupt_rows=corrupt_alias_rows,
            total_rows=len(rows),
        )


def _entity_norm_backfill_step(table: str, column: str) -> MigrationStep:
    """The Python-executed backfill for the stored-normalisation columns.

    PLAN:integration-fix:P003 - the guard asks about the finished
    effect ("no row is unnormalised") and the action is the
    Python loop above. Separate from the add-column guards so the
    crash-mid-step state (column exists, rows never filled) is
    repaired rather than skipped behind an add-column guard.
    The guard is a data guard, unqualified, on both engines -
    the same shape as the tier backfill's - so it never renders
    the schema as a quoted literal in name position.
    """
    return MigrationStep(
        description=f"{table} backfills the stored-normalisation columns",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 FROM hot_serving_entity_index "
                        "WHERE canonical_name_norm IS NULL "
                        "OR aliases_norm IS NULL LIMIT 1"
                    ),
                    guard_params=(),
                    statements=(),
                    python=_backfill_entity_norm,
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 FROM hot_serving_entity_index "
                        "WHERE canonical_name_norm IS NULL "
                        "OR aliases_norm IS NULL LIMIT 1"
                    ),
                    guard_params=(),
                    statements=(),
                    python=_backfill_entity_norm,
                ),
            )
        ),
    )


def _entity_pk_rebuild_step(table: str, column: str) -> MigrationStep:
    """The step that pins the entity rowid with an INTEGER PRIMARY KEY (#96).

    The FTS join (``dialect.py``'s candidates SQL, ``e.rowid = f.rowid``)
    and the three sync triggers all key on the entity table's rowid — and
    an *implicit* rowid is not VACUUM-stable on a table without an INTEGER
    PRIMARY KEY: SQLite documents that VACUUM may renumber such rowids,
    which would silently re-point every search result at the wrong row.
    ``entity_seq INTEGER PRIMARY KEY`` is a rowid alias, so the join and
    trigger text stay byte-identical and the correspondence becomes a
    guarantee instead of an engine courtesy.

    SQLite cannot change a PRIMARY KEY in place, so the table is rebuilt
    under the classic dance (rename, create, copy, drop) — with one extra
    hazard the marketplace rebuild does not have: three child tables hold
    FOREIGN KEY references to this table, a parent RENAME rewrites their
    FK text to follow it, and DROP TABLE cascades through those FKs
    (``PRAGMA foreign_keys=OFF`` is a no-op inside the migration
    transaction and ``defer_foreign_keys`` does not prevent the cascade —
    both verified empirically). So each child is rebuilt in the same
    block, with its FK text naming the rebuilt parent, and the old parent
    is dropped only after nothing references it: no cascade ever fires.
    The copies are rowid-preserving (``INSERT ... SELECT rowid, ...``), so
    the FTS table's contentless rows — which cannot be rebuilt from
    themselves — stay in exact correspondence with the entity rowids the
    triggers keep writing. ``defer_foreign_keys`` carries the facts copy
    past its self-referencing ``superseded_by`` forward references.

    One guarded block: the migration transaction is the crash-safety
    boundary (a crash rolls the whole dance back to the pre-state, and the
    guard on the finished effect — "the stored CREATE names entity_seq" —
    then re-runs it whole). The rebuilt CREATE statements match the
    ``.sql`` file's shapes exactly, so a migrated table and a fresh one
    expose the same columns, constraints and STRICT flag.
    The facts child's rebuild carries the fact row's stored-
    normalisation columns (#95) along with the rest: the step runs
    after that migration, so a v8 database hands its folds to the copy.
    """
    legacy = f"{table}_v7_old"
    return MigrationStep(
        description=f"{table} pins its rowid as {column} INTEGER PRIMARY KEY",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'table' AND name = 'hot_serving_entity_index' "
                        "  AND sql LIKE '%entity_seq%')"
                    ),
                    guard_params=(),
                    statements=(
                        "PRAGMA defer_foreign_keys=ON",
                        "DROP TRIGGER IF EXISTS trg_entity_fts_insert",
                        "DROP TRIGGER IF EXISTS trg_entity_fts_delete",
                        "DROP TRIGGER IF EXISTS trg_entity_fts_update",
                        f"ALTER TABLE {table} RENAME TO {legacy}",
                        (
                            f"CREATE TABLE {table} ("
                            "    entity_seq        INTEGER PRIMARY KEY,"
                            "    id                TEXT NOT NULL UNIQUE,"
                            "    class             TEXT NOT NULL,"
                            "    canonical_name    TEXT NOT NULL UNIQUE,"
                            "    aliases           TEXT NOT NULL DEFAULT '[]',"
                            "    importance_weight REAL NOT NULL DEFAULT 0.5,"
                            "    confidence_rating REAL NOT NULL DEFAULT 1.0,"
                            "    attributes        TEXT NOT NULL DEFAULT '{}',"
                            "    created_at        TEXT NOT NULL,"
                            "    updated_at        TEXT NOT NULL,"
                            "    canonical_name_norm TEXT,"
                            "    aliases_norm        TEXT,"
                            "    CONSTRAINT ck_entity_importance CHECK (importance_weight BETWEEN "
                            "0.0 AND 1.0),"
                            "    CONSTRAINT ck_entity_confidence CHECK (confidence_rating BETWEEN "
                            "0.0 AND 1.0),"
                            "    CONSTRAINT ck_entity_aliases_json CHECK (json_valid(aliases)),"
                            "    CONSTRAINT ck_entity_attrs_json CHECK (json_valid(attributes))"
                            ") STRICT"
                        ),
                        (
                            f"INSERT INTO {table} ("  # noqa: S608
                            "entity_seq, id, class, canonical_name, aliases,"
                            " importance_weight, confidence_rating, attributes,"
                            " created_at, updated_at, canonical_name_norm,"
                            " aliases_norm) "
                            f"SELECT rowid, id, class, canonical_name, aliases,"
                            " importance_weight, confidence_rating, attributes,"
                            " created_at, updated_at, canonical_name_norm,"
                            f" aliases_norm FROM {legacy}"
                        ),
                        # -- the three FK children: their references must name
                        # -- the rebuilt parent, so each is rebuilt in turn --
                        "ALTER TABLE hot_serving_active_facts RENAME TO "
                        "hot_serving_active_facts_v7_old",
                        (
                            "CREATE TABLE hot_serving_active_facts ("
                            "    id                 TEXT PRIMARY KEY,"
                            "    entity_id          TEXT NOT NULL REFERENCES "
                            "hot_serving_entity_index(id) ON DELETE CASCADE,"
                            "    predicate          TEXT NOT NULL,"
                            "    object_value       TEXT NOT NULL,"
                            "    memory_domain      TEXT NOT NULL DEFAULT 'semantic',"
                            "    memory_scope       TEXT NOT NULL DEFAULT 'global',"
                            "    initial_confidence REAL NOT NULL DEFAULT 1.0,"
                            "    importance         REAL NOT NULL DEFAULT 0.5,"
                            "    use_count          INTEGER NOT NULL DEFAULT 0,"
                            "    source_signal_id   TEXT REFERENCES cold_lake_signals(id) "
                            "ON DELETE SET NULL,"
                            "    provenance         TEXT NOT NULL DEFAULT '{}',"
                            "    embedding_status   TEXT NOT NULL DEFAULT 'pending',"
                            "    created_at         TEXT NOT NULL,"
                            "    last_queried_at    TEXT NOT NULL,"
                            "    superseded_by      TEXT REFERENCES hot_serving_active_facts(id) "
                            "ON DELETE SET NULL,"
                            "    tier               TEXT NOT NULL DEFAULT 'T2'"
                            "                       CONSTRAINT ck_fact_tier CHECK (tier IN ('T0',"
                            " 'T1', 'T2', 'T3', 'T4')),"
                            "    tier_updated_at    TEXT,"
                        # The fact row's v8 stored-normalisation columns (#95)
                        # ride along: this step runs after v8, and the CREATE
                        # matches the .sql file's shape exactly.
                            "    predicate_norm     TEXT,"
                            "    object_value_norm  TEXT,"
                            "    CONSTRAINT ck_fact_conf CHECK (initial_confidence BETWEEN 0.0 AND "
                            "1.0),"
                            "    CONSTRAINT ck_fact_imp CHECK (importance BETWEEN 0.0 AND 1.0),"
                            "    CONSTRAINT ck_fact_embed CHECK (embedding_status IN ('pending',"
                            " 'indexed', 'failed', 'skipped')),"
                            "    CONSTRAINT ck_fact_prov_json CHECK (json_valid(provenance))"
                            ") STRICT"
                        ),
                        (
                            "INSERT INTO hot_serving_active_facts ("
                            "rowid, id, entity_id, predicate, object_value,"
                            " memory_domain, memory_scope, initial_confidence,"
                            " importance, use_count, source_signal_id, provenance,"
                            " embedding_status, created_at, last_queried_at,"
                            " superseded_by, tier, tier_updated_at,"
                            " predicate_norm, object_value_norm) "
                            "SELECT rowid, id, entity_id, predicate, object_value,"
                            " memory_domain, memory_scope, initial_confidence,"
                            " importance, use_count, source_signal_id, provenance,"
                            " embedding_status, created_at, last_queried_at,"
                            " superseded_by, tier, tier_updated_at,"
                            " predicate_norm, object_value_norm "
                            "FROM hot_serving_active_facts_v7_old"
                        ),
                        "DROP TABLE hot_serving_active_facts_v7_old",
                        (
                            "CREATE INDEX IF NOT EXISTS idx_facts_entity_predicate"
                            " ON hot_serving_active_facts(entity_id, predicate)"
                        ),
                        (
                            "CREATE INDEX IF NOT EXISTS idx_facts_decay_sweep"
                            " ON hot_serving_active_facts(memory_domain, last_queried_at ASC)"
                            " WHERE superseded_by IS NULL"
                        ),
                        (
                            "CREATE INDEX IF NOT EXISTS idx_facts_pending_embedding"
                            " ON hot_serving_active_facts(created_at ASC)"
                            " WHERE embedding_status = 'pending'"
                        ),
                        "ALTER TABLE hot_serving_relationships RENAME TO "
                        "hot_serving_relationships_v7_old",
                        (
                            "CREATE TABLE hot_serving_relationships ("
                            "    id                 TEXT PRIMARY KEY,"
                            "    from_entity_id     TEXT NOT NULL REFERENCES "
                            "hot_serving_entity_index(id) ON DELETE CASCADE,"
                            "    to_entity_id       TEXT NOT NULL REFERENCES "
                            "hot_serving_entity_index(id) ON DELETE CASCADE,"
                            "    rel_type           TEXT NOT NULL,"
                            "    weight             REAL NOT NULL DEFAULT 0.5,"
                            "    confidence_decay   REAL NOT NULL DEFAULT 0.004,"
                            "    evidence_count     INTEGER NOT NULL DEFAULT 1,"
                            "    contradiction_score REAL NOT NULL DEFAULT 0.0,"
                            "    source_memory_id   TEXT,"
                            "    origin_signal_id   TEXT,"
                            "    created_by_agent   TEXT NOT NULL DEFAULT 'memory_creator',"
                            "    valid_from         TEXT NOT NULL,"
                            "    valid_to           TEXT,"
                            "    CONSTRAINT uq_relationship UNIQUE (from_entity_id, to_entity_id,"
                            " rel_type, valid_from),"
                            "    CONSTRAINT ck_rel_weight CHECK (weight BETWEEN 0.0 AND 1.0),"
                            "    CONSTRAINT ck_rel_type CHECK (rel_type IN ("
                            "        "
                            "'DEPENDS_ON','PART_OF','DERIVED_FROM','INVOLVES','BLOCKS','CAUSES',"
                            "        "
                            "'SUPPORTS','CONTRADICTS','REFERS_TO','TRIGGERED_BY','SIMILAR_TO','MUTATES'"
                            "    ))"
                            ") STRICT"
                        ),
                        (
                            "INSERT INTO hot_serving_relationships ("
                            "rowid, id, from_entity_id, to_entity_id, rel_type,"
                            " weight, confidence_decay, evidence_count,"
                            " contradiction_score, source_memory_id, origin_signal_id,"
                            " created_by_agent, valid_from, valid_to) "
                            "SELECT rowid, id, from_entity_id, to_entity_id, rel_type,"
                            " weight, confidence_decay, evidence_count,"
                            " contradiction_score, source_memory_id, origin_signal_id,"
                            " created_by_agent, valid_from, valid_to "
                            "FROM hot_serving_relationships_v7_old"
                        ),
                        "DROP TABLE hot_serving_relationships_v7_old",
                        (
                            "CREATE INDEX IF NOT EXISTS idx_rel_from"
                            " ON hot_serving_relationships(from_entity_id, rel_type)"
                        ),
                        (
                            "CREATE INDEX IF NOT EXISTS idx_rel_to"
                            " ON hot_serving_relationships(to_entity_id, rel_type)"
                        ),
                        (
                            "CREATE INDEX IF NOT EXISTS idx_rel_live"
                            " ON hot_serving_relationships(weight DESC)"
                            " WHERE valid_to IS NULL"
                        ),
                        "ALTER TABLE hot_serving_task_workspaces_vault RENAME TO "
                        "hot_serving_task_workspaces_vault_v7_old",
                        (
                            "CREATE TABLE hot_serving_task_workspaces_vault ("
                            "    id                TEXT PRIMARY KEY,"
                            "    task_id           TEXT NOT NULL REFERENCES "
                            "hot_serving_entity_index(id) ON DELETE CASCADE,"
                            "    filename          TEXT NOT NULL,"
                            "    file_content      TEXT NOT NULL DEFAULT '',"
                            "    checksum          TEXT NOT NULL,"
                            "    last_mutation_by  TEXT NOT NULL,"
                            "    revision          INTEGER NOT NULL DEFAULT 1,"
                            "    synchronized_at   TEXT NOT NULL,"
                            "    CONSTRAINT uq_task_file_mapping UNIQUE (task_id, filename),"
                            "    CONSTRAINT ck_vault_mutator CHECK ("
                            "        last_mutation_by IN "
                            "('HUMAN_USER','SYSTEM_KERNEL','WORKER_CELL','MEMORY_CURATOR')"
                            "    )"
                            ") STRICT"
                        ),
                        (
                            "INSERT INTO hot_serving_task_workspaces_vault ("
                            "rowid, id, task_id, filename, file_content, checksum,"
                            " last_mutation_by, revision, synchronized_at) "
                            "SELECT rowid, id, task_id, filename, file_content,"
                            " checksum, last_mutation_by, revision, synchronized_at "
                            "FROM hot_serving_task_workspaces_vault_v7_old"
                        ),
                        "DROP TABLE hot_serving_task_workspaces_vault_v7_old",
                        # The old parent is unreferenced now: dropping it takes
                        # its stale FTS triggers and no cascade can fire.
                        f"DROP TABLE {legacy}",
                        (
                            "CREATE INDEX IF NOT EXISTS idx_hot_entity_lookup"
                            " ON hot_serving_entity_index(class)"
                        ),
                        (
                            "CREATE INDEX IF NOT EXISTS idx_hot_entity_updated"
                            " ON hot_serving_entity_index(updated_at DESC)"
                        ),
                        (
                            "CREATE TRIGGER trg_entity_fts_insert "
                            "AFTER INSERT ON hot_serving_entity_index BEGIN "
                            "    INSERT INTO hot_serving_entity_fts(rowid, canonical_name, aliases)"
                            "    VALUES (new.rowid, new.canonical_name_norm, new.aliases_norm);"
                            " END"
                        ),
                        (
                            "CREATE TRIGGER trg_entity_fts_delete "
                            "AFTER DELETE ON hot_serving_entity_index BEGIN "
                            "    INSERT INTO hot_serving_entity_fts(hot_serving_entity_fts, rowid,"
                            " canonical_name, aliases)"
                            "    VALUES ('delete', old.rowid, old.canonical_name_norm,"
                            " old.aliases_norm);"
                            " END"
                        ),
                        (
                            "CREATE TRIGGER trg_entity_fts_update "
                            "AFTER UPDATE ON hot_serving_entity_index BEGIN "
                            "    INSERT INTO hot_serving_entity_fts(hot_serving_entity_fts, rowid,"
                            " canonical_name, aliases)"
                            "    VALUES ('delete', old.rowid, old.canonical_name_norm,"
                            " old.aliases_norm);"
                            "    INSERT INTO hot_serving_entity_fts(rowid, canonical_name, aliases)"
                            "    VALUES (new.rowid, new.canonical_name_norm, new.aliases_norm);"
                            " END"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER} "
                        "    AND is_identity = 'YES' AND is_nullable = 'NO' "
                        "    AND identity_generation = 'ALWAYS'"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN {column} BIGINT "
                        "GENERATED ALWAYS AS IDENTITY NOT NULL",
                    ),
                ),
            )
        ),
    )


async def _backfill_fact_norm(conn: TransactionConnection) -> None:
    """Fill the fact table's stored-normalisation columns, folding in Python.

    The entity backfill's fact-side twin (issue #95): the fold is decided
    in one place (:func:`fold_case`), never an SQL ``lower()`` — the two
    engines' ``lower()`` are the divergence this migration exists to
    close. Only rows whose normalised columns are ``NULL`` are read, so
    the backfill is re-runnable by construction; a crash mid-backfill
    rolls back with the migration transaction, and a partial state is
    repaired on re-run. The fold is computed from the *stored* raw pair,
    so a stripped predicate and its fold can never disagree.
    """
    async with conn.execute(
        "SELECT id, predicate, object_value "
        "FROM hot_serving_active_facts "
        "WHERE predicate_norm IS NULL OR object_value_norm IS NULL"
    ) as cur:
        rows = await cur.fetchall()
    for row in rows:
        await conn.execute(
            "UPDATE hot_serving_active_facts "
            "SET predicate_norm = ?, object_value_norm = ? WHERE id = ?",
            (
                fold_case(str(row["predicate"])),
                fold_case(str(row["object_value"])),
                str(row["id"]),
            ),
        )


def _fact_norm_backfill_step(table: str) -> MigrationStep:
    """The Python-executed backfill for the fact table's normalisation columns.

    The guard asks about the finished effect ("no row is unnormalised"),
    the same shape as the entity backfill's, so the crash-mid-step state
    (columns exist, rows never filled) is repaired rather than skipped
    behind an add-column guard.
    """
    guard = (
        "SELECT 1 FROM hot_serving_active_facts "
        "WHERE predicate_norm IS NULL OR object_value_norm IS NULL LIMIT 1"
    )
    return MigrationStep(
        description=f"{table} backfills the stored-normalisation columns",
        table=table,
        column="predicate_norm",
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=guard,
                    guard_params=(),
                    statements=(),
                    python=_backfill_fact_norm,
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=guard,
                    guard_params=(),
                    statements=(),
                    python=_backfill_fact_norm,
                ),
            )
        ),
    )


#: The channel whose rows carry a session identity, both in the payload and
#: in the ``external_id`` prefix (version 10, #107). The value is the one
#: ``paa.chat.session.CHAT_CHANNEL`` documents; it is spelled out here rather
#: than imported because the migration layer sits below the chat package — a
#: storage module that imported a chat module would hand the chat package a
#: say in the database's version machinery. This comment is the drift
#: contract: if the channel is ever renamed, this constant follows it.
_SESSION_BACKFILL_CHANNEL: Final = "chat.turn"

#: The index that serves the session-scoped episodic window (version 10, #107).
#: Named here for the same reason the arrival triggers are: the schema files
#: and the migration both create it, and a database created one way and a
#: database migrated the other way have to end up with the same index under
#: the same name.
SESSION_WINDOW_INDEX: Final = "idx_cold_signals_session"


def _session_from_row(raw_payload: Any, external_id: Any) -> str | None:
    """The session a pre-v10 chat row names, from its payload or its id prefix.

    Payload first: the channel's documented contract is that each signal's
    payload carries the session id, so any writer's row is covered, not just
    the two this runtime writes. The ``external_id`` prefix (split at the
    first ``:``) is the fallback for rows whose payload cannot be read — an
    offloaded payload's stub names the CAS, not the session — and it is the
    only identity those rows carry. A row that names no session either way
    returns ``None``: unattributable is a state, not an error, and the row
    stays invisible to session-scoped reads exactly as it was before the
    column existed.
    """
    try:
        payload: Any = json.loads(raw_payload) if isinstance(raw_payload, str) else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = None
    if isinstance(payload, Mapping):
        session = payload.get("session_id")
        if isinstance(session, str) and session:
            return session
    if isinstance(external_id, str) and external_id:
        head, sep, _rest = external_id.partition(":")
        if sep and head:
            return head
    return None


async def _backfill_signal_session(conn: TransactionConnection) -> None:
    """Fill the session column for chat rows written before version 10 (#107).

    Only rows that name a session somewhere are touched: the channel's
    contract puts the session in the payload, the runtime's two writers also
    put it in the ``external_id`` prefix, and a chat row that names no
    session either way is honestly unattributable — writing a placeholder
    session would be a lie the session-filtered reads would then honour, so
    the row is left NULL and the count is logged rather than swallowed.

    Re-runnable by construction: only rows whose ``session_id`` is still
    ``NULL`` are read, and a re-run writes the same values again. A crash
    mid-backfill rolls back with the migration transaction, and a partial
    state (some rows filled, some NULL) is repaired on re-run by filling
    the rest.
    """
    async with conn.execute(
        "SELECT id, external_id, raw_payload FROM cold_lake_signals "
        "WHERE channel = ? AND session_id IS NULL",
        (_SESSION_BACKFILL_CHANNEL,),
    ) as cur:
        rows = list(await cur.fetchall())
    unattributable = 0
    for row in rows:
        session = _session_from_row(row["raw_payload"], row["external_id"])
        if session is None:
            unattributable += 1
            continue
        await conn.execute(
            "UPDATE cold_lake_signals SET session_id = ? "
            "WHERE id = ? AND session_id IS NULL",
            (session, str(row["id"])),
        )
    if unattributable:
        log.warning(
            "migration.signal_session_unattributable",
            unattributable_rows=unattributable,
            total_rows=len(rows),
        )


def _signal_session_column_step(table: str, column: str) -> MigrationStep:
    """The step that adds the session column to the signal row (version 10).

    Nullable ``TEXT`` with no default and no CHECK — the same shape the
    stored-normalisation columns use (v6/v8): NULL is the "unattributed"
    mark the backfill guard asks about, no session value can violate a
    constraint, and ``NOT NULL`` would block the ``ADD COLUMN`` on a
    non-empty table without a default.
    """
    return MigrationStep(
        description=f"{table} gains the session column {column}",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM pragma_table_info(?) WHERE name = ?"
                        ")"
                    ),
                    guard_params=(table, column),
                    statements=(
                        f"ALTER TABLE {table} ADD COLUMN {column} TEXT",
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM information_schema.columns "
                        "  WHERE table_name = ? AND column_name = ? "
                        f"    AND table_schema = {SCHEMA_PLACEHOLDER}"
                        ")"
                    ),
                    guard_params=(table, column),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        f"ADD COLUMN {column} TEXT",
                    ),
                ),
            )
        ),
    )


def _signal_session_index_step(table: str, column: str) -> MigrationStep:
    """The step that creates the session-scoped window index (version 10).

    The guard asks the catalog for the index by name — on SQLite through
    ``sqlite_master``, on PostgreSQL through ``pg_class`` joined to
    ``pg_namespace`` (information_schema has no view for indexes), and is
    separate from the add-column guard because a crash between the two
    statements leaves the column there and the index not. The key carries
    all four terms of the total order — the ``id DESC`` tiebreak included:
    with the tiebreak only in the query the engine sorts the session's
    rows for the last term, and the read reverts to O(session rows) on ties.
    """
    index = SESSION_WINDOW_INDEX
    return MigrationStep(
        description=f"{table} gains the session-scoped window index {index}",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "  SELECT 1 FROM sqlite_master "
                        "  WHERE type = 'index' AND name = ?"
                        ")"
                    ),
                    guard_params=(index,),
                    statements=(
                        f"CREATE INDEX IF NOT EXISTS {index} "
                        f"ON {table}(channel, {column}, received_at DESC, id DESC)",
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("  # noqa: S608
                        "  SELECT 1 FROM pg_class c "
                        "  JOIN pg_namespace n ON c.relnamespace = n.oid "
                        "  WHERE c.relname = ? AND c.relkind = 'i' "
                        f"  AND n.nspname = {SCHEMA_PLACEHOLDER}"
                        ")"
                    ),
                    guard_params=(index,),
                    schema_scoped=True,
                    statements=(
                        f"CREATE INDEX IF NOT EXISTS {index} "
                        f"ON {SCHEMA_PLACEHOLDER}.{table}"
                        f"(channel, {column}, received_at DESC, id DESC)",
                    ),
                ),
            )
        ),
    )


def _signal_session_backfill_step(table: str, column: str) -> MigrationStep:
    """The Python-executed backfill for the session column (version 10).

    The guard asks about the finished effect ("no chat row is
    unattributed") — the same shape the stored-normalisation backfills
    use — and the action is the Python loop above, so the payload-first
    rule and the external-id fallback live in one place for both engines.
    A chat row that names no session at all is not a state the backfill can
    repair, so it stays NULL; the guard will see it again on a re-run, read
    it again, and write nothing — an idempotent no-op, not a wedge.
    """
    guard = (
        f"SELECT 1 FROM {table} WHERE channel = ? AND {column} IS NULL LIMIT 1"  # noqa: S608
    )
    return MigrationStep(
        description=f"{table} backfills the session column {column}",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=guard,
                    guard_params=(_SESSION_BACKFILL_CHANNEL,),
                    statements=(),
                    python=_backfill_signal_session,
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=guard,
                    guard_params=(_SESSION_BACKFILL_CHANNEL,),
                    statements=(),
                    python=_backfill_signal_session,
                ),
            )
        ),
    )


def _entity_fts_rebuild_step(table: str, column: str) -> MigrationStep:
    """The step that rebuilds the contentless FTS index from the row's text.

    WS-H8 - ``hot_serving_entity_fts`` is a *contentless* FTS5 table
    (``content=''``): it keeps no copy of the text it indexes, so nothing
    can rebuild it from itself — the only record of a row's trigrams is
    the text the sync triggers were handed when the row was written. On
    the migrate-forward path that record is the wrong one: a database at
    version 5 carries rows the v5 sync indexed from the **raw** columns
    (the raw ``aliases`` blob is ``ensure_ascii=True`` text, so a
    non-ASCII alias was indexed as its ``\\uXXXX`` *escape sequence*),
    and the trigger swap above re-points the sync at the normalised
    columns without ever removing what the old sync wrote. The backfill's
    ``UPDATE`` fires the new update trigger, but its ``'delete'`` half is
    handed the row's *old* normalised values — ``NULL``, for a row that
    has never been normalised — and a contentless table's ``'delete'``
    removes exactly the tokens it is handed, no more. The raw-text
    trigrams therefore stay in the index as ghost entries no fresh
    database holds, and because every later ``UPDATE``/``DELETE`` fires
    the *norm* triggers — which only ever remove the normalised tokens —
    they stay there permanently: a trigram query whose grams overlap the
    escaped blob is answered by the migrated store and not by a fresh
    one, forever.

    The repair is the only honest move a contentless table has: clear it
    outright (FTS5's ``'delete-all'`` command) and re-populate it in full
    with ``(rowid, text)`` inserts from the normalised columns — which
    the preceding backfill step has just filled for every row — so the
    migrated index holds exactly the tokens a freshly-built store's
    triggers would have written. The step runs *after* the backfill for
    that reason, and because the ``'delete-all'`` wipes whatever the
    backfill's trigger-fires indexed, leaving the re-population as the
    only writer and the result free of duplicates. A database whose
    entity table is empty rebuilds nothing: the guard's probe matches no
    document, so the statements never run.

    The guard probes the index itself, because no catalog marker can
    witness it: the trigger swap has already happened earlier in the same
    transaction, so by the time this step runs the catalog describes the
    *new* sync whether or not the *old* sync's tokens are still in the
    index. The probe is the escape-prefix gram query (:data:`_FTS_ESCAPE_GRAMS`)
    — the one class of raw-text trigrams that survives in a stale index
    and that a clean index can never hold (see the constant's note for
    why case-only raw text is deliberately not probed). Re-running the
    step against a rebuilt index finds no escape gram and changes
    nothing, which is the guard-on-effect rule the rest of the list
    follows. PostgreSQL has no FTS table; its half is empty, for the same
    reason the trigger swap's is.
    """
    return MigrationStep(
        description=(
            f"{table} rebuilds the contentless FTS index from the "
            "stored-normalised text"
        ),
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE EXISTS ("
                        "  SELECT 1 FROM hot_serving_entity_fts "
                        "  WHERE hot_serving_entity_fts MATCH ?"
                        ")"
                    ),
                    guard_params=(_FTS_ESCAPE_GRAMS,),
                    statements=(
                        (
                            "INSERT INTO hot_serving_entity_fts"
                            "(hot_serving_entity_fts) VALUES ('delete-all')"
                        ),
                        (
                            "INSERT INTO hot_serving_entity_fts"  # noqa: S608
                            "(rowid, canonical_name, aliases) "
                            "SELECT rowid, canonical_name_norm, aliases_norm "
                            f"FROM {table}"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(),
    )


async def _pre_repair_corrupt_aliases(conn: TransactionConnection) -> None:
    """Rewrite the blobs the ``json_valid`` CHECK rejects to ``'[]'``.

    W4-FIX-01 - SQLite's ``ALTER TABLE ADD COLUMN`` on a STRICT table
    re-validates the table's CHECK constraints over existing rows, so a
    ``aliases`` blob written behind the runtime's back (via ``PRAGMA
    ignore_check_constraints=ON``) pins a v5 database at v5 forever:
    the add-column step fails, the single migration transaction rolls
    back, and :func:`_backfill_entity_norm` — the only code that would
    have counted the row — is never reached. This repair runs FIRST in
    the v6 step list, before any add: it rewrites every blob
    ``json_valid`` rejects to ``'[]'`` — the gate's fail-soft residue,
    the same value ``_backfill_entity_norm`` writes for a corrupt blob
    and the same value ``loads`` returns for one — so the adds validate
    cleanly and the backfill then treats the row as the empty alias
    list it already saw. Valid-JSON-but-not-a-list blobs pass
    ``json_valid`` and so do not wedge; they stay the backfill's to
    count. The count is logged as
    ``migration.backfill_alias_corrupt`` with the same keys the backfill
    uses, so a crash before the backfill still names the loss. The
    repair is inside the migration transaction, so a crash rolls the
    rewrites back with everything else, and re-running rewrites nothing
    because the guard — no row fails ``json_valid`` any more — is
    false. A fresh database has no rows, so the guard is false there
    too. The v5 raw FTS triggers are what is active at this point in
    the step order (the norm triggers land after the adds), so each
    UPDATE indexes the cleaned blob, not the corrupt one.
    """
    await _rewrite_blobs_failing_json_valid(
        conn,
        table="hot_serving_entity_index",
        column="aliases",
        residue="[]",
        event="migration.backfill_alias_corrupt",
    )


async def _rewrite_blobs_failing_json_valid(
    conn: TransactionConnection,
    *,
    table: str,
    column: str,
    residue: str,
    event: str,
) -> None:
    """The pre-repair every STRICT ``json_valid`` CHECK re-validation needs.

    W4-FIX-01 generalised - SQLite's ``ALTER TABLE ADD COLUMN`` re-validates
    the altered table's CHECK constraints over the rows that already exist,
    so a JSON blob written behind the runtime's back wedges any later
    migration whose step list adds a column to that table: the add fails,
    the whole migration transaction rolls back, and start-up refuses the
    database forever. This repair runs BEFORE any such add: it rewrites
    every blob ``json_valid`` rejects to the column's fail-soft residue —
    the same value the runtime's ``loads`` default produces for a corrupt
    blob and, where a backfill exists, the same value that backfill writes —
    so the adds validate cleanly. Valid-JSON-but-wrong-shape blobs pass
    ``json_valid`` and so do not wedge; they stay whoever reads them's to
    answer. The count is logged under ``event`` with the same keys the
    alias repair has always used, so the damage is visible rather than
    silent. The repair runs inside the migration transaction, so a crash
    rolls the rewrites back with everything else, and re-running rewrites
    nothing because the guard — no row fails ``json_valid`` any more — is
    false. The ``table`` and ``column`` are module-internal constants, never
    caller input.
    """
    async with conn.execute(
        f"SELECT id FROM {table} WHERE json_valid({column}) = 0"  # noqa: S608
    ) as cur:
        rows = await cur.fetchall()
    for row in rows:
        await conn.execute(
            f"UPDATE {table} SET {column} = ? WHERE id = ?",  # noqa: S608
            (residue, str(row["id"])),
        )
    if rows:
        log.warning(
            event,
            corrupt_rows=len(rows),
            total_rows=len(rows),
            table=table,
            column=column,
        )


async def _pre_repair_corrupt_entity_attributes(conn: TransactionConnection) -> None:
    """Repair corrupt ``attributes`` blobs before v6's add-column steps.

    The sibling of the ``aliases`` repair on the same table: the v6 step
    list adds columns to ``hot_serving_entity_index``, whose
    ``ck_entity_attrs_json`` CHECK (``json_valid(attributes)``) re-validates
    on exactly the same ALTER TABLE that the ``aliases`` repair exists to
    unblock. The fail-soft residue is ``'{}'`` — the column's declared
    default and the value ``loads`` returns for a corrupt object.
    """
    await _rewrite_blobs_failing_json_valid(
        conn,
        table="hot_serving_entity_index",
        column="attributes",
        residue="{}",
        event="migration.backfill_attrs_corrupt",
    )


async def _pre_repair_corrupt_fact_provenance(conn: TransactionConnection) -> None:
    """Repair corrupt ``provenance`` blobs before v5's and v8's add-column steps.

    v5 adds ``tier``/``tier_updated_at`` and v8 adds the
    stored-normalisation columns to ``hot_serving_active_facts``, and the
    table's ``ck_fact_prov_json`` CHECK (``json_valid(provenance)``)
    re-validates over existing rows when the first ADD COLUMN of either
    migration lands — v8's step list reuses this repair as its first step
    for exactly that reason. The fail-soft residue is ``'{}'`` — the
    column's declared default and the value the facts reader's ``loads``
    default produces.
    """
    await _rewrite_blobs_failing_json_valid(
        conn,
        table="hot_serving_active_facts",
        column="provenance",
        residue="{}",
        event="migration.backfill_prov_corrupt",
    )


async def _pre_repair_corrupt_signal_payload(conn: TransactionConnection) -> None:
    """Repair corrupt ``raw_payload`` blobs before v2's add-column steps.

    v2 adds ``arrival_seq`` to ``cold_lake_signals``, whose
    ``ck_signal_json`` CHECK (``json_valid(raw_payload)``) re-validates over
    existing rows when that ALTER TABLE lands. The fail-soft residue is
    ``'{}'`` — the value ``loads`` returns for a corrupt payload; the row's
    ``content_hash`` then honestly stops verifying, which is what a damaged
    payload is.
    """
    await _rewrite_blobs_failing_json_valid(
        conn,
        table="cold_lake_signals",
        column="raw_payload",
        residue="{}",
        event="migration.backfill_payload_corrupt",
    )


async def _pre_repair_corrupt_queue_payload(conn: TransactionConnection) -> None:
    """Repair corrupt queue ``payload`` blobs before v2's add-column steps.

    The sibling of the signal repair: v2 also adds ``arrival_seq`` to
    ``queue_messages``, whose ``ck_queue_payload_json`` CHECK re-validates
    the same way. The residue is ``'{}'`` — the value ``_row_to_message``'s
    ``loads`` default already produces for a corrupt payload.
    """
    await _rewrite_blobs_failing_json_valid(
        conn,
        table="queue_messages",
        column="payload",
        residue="{}",
        event="migration.backfill_payload_corrupt",
    )


def _json_valid_pre_repair_step(
    table: str,
    column: str,
    *,
    repair: Callable[[TransactionConnection], Awaitable[None]],
) -> MigrationStep:
    """The guarded pre-repair step one corrupt-JSON column needs.

    The guard asks about the effect the adds need ("no row fails
    ``json_valid`` on this column") and the action is the Python loop the
    repair hook runs. It must be the FIRST step of its migration: after any
    add the CHECK re-validation has already wedged. PostgreSQL's half is
    deliberately empty — its schema declares no ``json_valid`` CHECK and
    ``ADD COLUMN`` does not re-validate existing rows, so there is no wedge
    to repair there (the same choice the aliases pre-repair makes).
    """
    return MigrationStep(
        description=(
            f"{table} pre-repairs corrupt {column} blobs before the "
            "add-column steps land"
        ),
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        f"SELECT 1 FROM {table} "  # noqa: S608
                        f"WHERE json_valid({column}) = 0 LIMIT 1"
                    ),
                    guard_params=(),
                    statements=(),
                    python=repair,
                ),
            )
        ),
        postgres=EngineStep(),
    )


def _entity_norm_pre_repair_step(table: str, column: str) -> MigrationStep:
    """Repair corrupt raw aliases blobs before the STRICT CHECK re-validation.

    W4-FIX-01 - the guard asks about the effect the adds need ("no row
    fails ``json_valid(aliases)``") and the action is the Python loop
    above. It is the FIRST step of the v6 list: after any add the CHECK
    re-validation has already wedged. The guard is a data guard like
    the backfill's, unqualified, on SQLite. PostgreSQL's half is
    deliberately empty: its schema declares no ``json_valid`` CHECK
    (``schema_postgres.sql`` carries only the importance/confidence
    CHECKs) and ``ADD COLUMN`` does not re-validate existing rows, so
    there is no wedge to repair — the backfill already counts the row
    and writes ``aliases_norm = '[]'``, and readers see the raw blob
    through the fail-soft ``loads`` default. Rewriting the raw blob on
    PostgreSQL would change stored data without unblocking anything,
    so the raw residue differs by engine while the migrated norms —
    the columns reads measure — agree. The ``attributes`` CHECK
    (``ck_entity_attrs_json``) on the same table wedges identically and
    is repaired the same way by the sibling pre-repair step that follows
    this one in the v6 list — this step covers ``aliases`` only.
    """
    return MigrationStep(
        description=(
            f"{table} pre-repairs corrupt aliases blobs before "
            "the stored-normalisation columns land"
        ),
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 FROM hot_serving_entity_index "
                        "WHERE json_valid(aliases) = 0 LIMIT 1"
                    ),
                    guard_params=(),
                    statements=(),
                    python=_pre_repair_corrupt_aliases,
                ),
            )
        ),
        postgres=EngineStep(),
    )


def _market_kind_step(table: str, column: str) -> MigrationStep:
    """The step that admits the ``pipeline`` package kind (W8, C8.6).

    ``ck_market_kind`` is a closed vocabulary, and version 7 extends it by
    one word: ``'pipeline'`` — the pipeline-package kind, whose payload is
    a pipeline declaration plus its implementation (SPEC 2 Wave 8, the
    pipeline spec's P5-lite). A CHECK constraint is the right place for a
    vocabulary and the wrong place to change it in place, so the two
    engines each get the dialect's one honest move:

    * SQLite cannot touch a table's CHECK at all — the table is rebuilt
      under the classic dance (rename, create, copy, drop), which is a
      whole-table statement and so lands in one guarded block inside the
      migration transaction. The rebuild recreates the table **exactly**
      as the ``.sql`` file declares it — same columns, same constraints,
      same STRICT flag — with ``'pipeline'`` in the kind list, and
      re-creates the one declared index the drop takes with the old
      table. SQLite renumbers the constraint-backed autoindexes by table
      name, so the rebuilt table's ``sqlite_autoindex_*`` rows carry the
      same names a fresh database's do — the shape a migrated database
      must not differ on.
    * PostgreSQL replaces the constraint: drop, then add the same name
      with the extended list. Its DDL is transactional, so the pair is
      one guarded block.

    The guard asks the *finished effect* on both engines — "no stored
    definition of this table's kind vocabulary names ``pipeline``" —
    which is satisfied by a fresh v7 database's schema and by a completed
    rebuild alike, so a re-run of the step changes nothing. The word
    ``pipeline`` cannot appear in a v6 ``marketplace_packages`` DDL by
    accident: the kind column's CHECK is the only list in it.

    The guards and the copy statement are written as **static SQL** —
    no interpolation anywhere in them — which is why this step carries
    no ``S608`` marker where the built guards elsewhere in this module
    do: nothing in a guard is ever caller input, and here the text says
    so by construction rather than by marker. The server guard names the
    schema through ``SCHEMA_PLACEHOLDER``'s own value (``$schema$`` —
    written unquoted: the comparison renderer writes the schema in as a
    quoted *literal*, so quotes in the source text would double up), and
    the placeholder's linkage is enforced, not assumed:
    ``test_every_schema_scoped_guard_names_its_schema`` in
    ``tests/storage/test_migrations.py`` fails this step's guard if the
    constant's value ever changes underneath the literal.
    """
    legacy = f"{table}_v6"
    return MigrationStep(
        description=f"{table}.{column} admits the 'pipeline' package kind (C8.6)",
        table=table,
        column=column,
        sqlite=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "SELECT 1 FROM sqlite_master "
                        "WHERE type = 'table' AND name = 'marketplace_packages' "
                        "AND sql LIKE '%pipeline%')"
                    ),
                    guard_params=(),
                    statements=(
                        f"ALTER TABLE {table} RENAME TO {legacy}",
                        (
                            f"CREATE TABLE {table} ("
                            "    id              TEXT PRIMARY KEY,"
                            "    package_name    TEXT NOT NULL,"
                            "    version         TEXT NOT NULL,"
                            f"    {column}        TEXT NOT NULL,"
                            "    publisher       TEXT NOT NULL,"
                            "    publisher_key   TEXT,"
                            "    description     TEXT NOT NULL DEFAULT '',"
                            "    manifest        TEXT NOT NULL,"
                            "    content_hash    TEXT NOT NULL,"
                            "    signature       TEXT,"
                            "    signature_state TEXT NOT NULL DEFAULT 'unverified',"
                            "    source_registry TEXT,"
                            "    installed_at    TEXT,"
                            "    trust_score     REAL NOT NULL DEFAULT 0.0,"
                            "    CONSTRAINT uq_marketplace_pkg"
                            "      UNIQUE (package_name, version),"
                            "    CONSTRAINT ck_market_kind CHECK (kind IN"
                            "      ('skill','agent','playbook','config','bundle','pipeline')),"
                            "    CONSTRAINT ck_market_sig CHECK (signature_state IN"
                            "      ('unverified','valid','invalid','untrusted_key')),"
                            "    CONSTRAINT ck_market_manifest_json"
                            "      CHECK (json_valid(manifest))"
                            ") STRICT"
                        ),
                        (
                            "INSERT INTO marketplace_packages "
                            "(id, package_name, version, kind, publisher, publisher_key, "
                            "description, manifest, content_hash, signature, "
                            "signature_state, source_registry, installed_at, trust_score) "
                            "SELECT id, package_name, version, kind, publisher, "
                            "publisher_key, description, manifest, content_hash, "
                            "signature, signature_state, source_registry, installed_at, "
                            "trust_score FROM marketplace_packages_v6"
                        ),
                        f"DROP TABLE {legacy}",
                        (
                            "CREATE INDEX IF NOT EXISTS idx_marketplace_installed"
                            f"    ON {table}(installed_at DESC)"
                            " WHERE installed_at IS NOT NULL"
                        ),
                    ),
                ),
            )
        ),
        postgres=EngineStep(
            guarded=(
                GuardedStatement(
                    guard=(
                        "SELECT 1 WHERE NOT EXISTS ("
                        "SELECT 1 FROM information_schema.check_constraints "
                        "WHERE constraint_name = 'ck_market_kind' "
                        "AND constraint_schema = $schema$ "
                        "AND check_clause LIKE '%pipeline%')"
                    ),
                    guard_params=(),
                    schema_scoped=True,
                    statements=(
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        "DROP CONSTRAINT IF EXISTS ck_market_kind",
                        f"ALTER TABLE {SCHEMA_PLACEHOLDER}.{table} "
                        "ADD CONSTRAINT ck_market_kind CHECK (kind IN"
                        "  ('skill','agent','playbook','config','bundle','pipeline'))",
                    ),
                ),
            )
        ),
    )


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=2,
        description="insertion-order columns on the cold lake and the queue",
        steps=(
            # The pre-repairs run first: the arrival_seq ADD COLUMNs
            # re-validate the two tables' json_valid CHECKs over the rows
            # that already exist, and a corrupt blob behind the runtime's
            # back would otherwise pin the database at v1 (see
            # _rewrite_blobs_failing_json_valid).
            _json_valid_pre_repair_step(
                "cold_lake_signals",
                "raw_payload",
                repair=_pre_repair_corrupt_signal_payload,
            ),
            _json_valid_pre_repair_step(
                "queue_messages",
                "payload",
                repair=_pre_repair_corrupt_queue_payload,
            ),
            _arrival_seq_step("cold_lake_signals"),
            _arrival_seq_step("queue_messages"),
        ),
    ),
    Migration(
        version=3,
        description="JSON documents stored as text rather than as parsed documents",
        steps=tuple(
            _json_to_text_step(table, column, default) for table, column, default in JSONB_COLUMNS
        ),
    ),
    Migration(
        version=4,
        description="the run record's identifiers, in one form on both substrates",
        steps=(
            _trace_id_step("hot_serving_execution_runs", "trace_id"),
            _span_parent_id_step("hot_serving_execution_runs", "span_parent_id"),
        ),
    ),
    Migration(
        version=5,
        description="the T0-T4 tier layer on the fact row (ADR-0037)",
        steps=(
            # Before the tier ADD COLUMN: that ALTER TABLE re-validates
            # ck_fact_prov_json over the rows that already exist.
            _json_valid_pre_repair_step(
                "hot_serving_active_facts",
                "provenance",
                repair=_pre_repair_corrupt_fact_provenance,
            ),
            _tier_step("hot_serving_active_facts", "tier"),
            _tier_updated_at_step("hot_serving_active_facts", "tier_updated_at"),
        ),
    ),
    Migration(
        version=6,
        description=(
            "stored normalisation on the entity row (ADR-0029 a-d, P003)"
        ),
        steps=(
            _entity_norm_pre_repair_step("hot_serving_entity_index", "aliases"),
            # The attributes CHECK on the same table wedges the same adds
            # identically; this is the repair the W4-FIX-01 step used to
            # record as a residual out of scope.
            _json_valid_pre_repair_step(
                "hot_serving_entity_index",
                "attributes",
                repair=_pre_repair_corrupt_entity_attributes,
            ),
            _entity_norm_column_step(
                "hot_serving_entity_index", "canonical_name_norm"
            ),
            _entity_norm_column_step("hot_serving_entity_index", "aliases_norm"),
            _entity_fts_norm_step(
                "hot_serving_entity_index", "canonical_name_norm"
            ),
            _entity_norm_backfill_step(
                "hot_serving_entity_index", "canonical_name_norm"
            ),
            _entity_fts_rebuild_step(
                "hot_serving_entity_index", "canonical_name_norm"
            ),
        ),
    ),
    Migration(
        version=7,
        description=(
            "the marketplace kind vocabulary admits 'pipeline' (W8, C8.6)"
        ),
        steps=(_market_kind_step("marketplace_packages", "kind"),),
    ),
    Migration(
        version=8,
        description=(
            "stored normalisation on the fact row for keyword search (#95)"
        ),
        steps=(
            # Before the norm ADD COLUMNs: that ALTER TABLE re-validates
            # ck_fact_prov_json over the rows that already exist (the
            # same wedge the v5 tier step documents).
            _json_valid_pre_repair_step(
                "hot_serving_active_facts",
                "provenance",
                repair=_pre_repair_corrupt_fact_provenance,
            ),
            _entity_norm_column_step(
                "hot_serving_active_facts", "predicate_norm"
            ),
            _entity_norm_column_step(
                "hot_serving_active_facts", "object_value_norm"
            ),
            _fact_norm_backfill_step("hot_serving_active_facts"),
        ),
    ),
    Migration(
        version=9,
        description=(
            "the entity rowid is pinned as an INTEGER PRIMARY KEY (#96)"
        ),
        steps=(
            _entity_pk_rebuild_step("hot_serving_entity_index", "entity_seq"),
        ),
    ),
    Migration(
        version=10,
        description=(
            "the session column on the chat signal row, for bounded episodic "
            "recall (#107)"
        ),
        steps=(
            _signal_session_column_step("cold_lake_signals", "session_id"),
            _signal_session_index_step("cold_lake_signals", "session_id"),
            _signal_session_backfill_step("cold_lake_signals", "session_id"),
        ),
    ),
)

#: The schema version this build expects a database to be at.
SCHEMA_VERSION = MIGRATIONS[-1].version if MIGRATIONS else BASE_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# The runner
# ---------------------------------------------------------------------------


class MigrationTransport(Protocol):
    """What the shared runner needs from a relational backend.

    The runner's rules are engine-independent, so what it asks of a backend
    is engine-independent too: a way to read a statement's rows outside a
    write transaction, a way to open an all-or-nothing write transaction,
    a way to apply a DDL script all-or-nothing, and a way to release
    whatever the transport held while the migration ran. Everything else —
    the SQL, the version bookkeeping, the refusal rules — lives in the
    runner, so the two backends cannot drift apart on them.

    A transport is expected to hold **one** connection for the whole
    migration, and to keep the migration serialised against other
    processes while it does. PostgreSQL's transport takes an advisory lock
    for the duration; SQLite's needs none, because every write it opens
    is an exclusive one.
    """

    async def read(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        """Run one statement outside a write transaction, and return its rows."""
        ...

    def transaction(self) -> AbstractAsyncContextManager[TransactionConnection]:
        """Open an all-or-nothing write transaction."""
        ...

    async def apply_ddl(self, ddl: str) -> None:
        """Apply a DDL script — all of it, or none of it."""
        ...

    async def aclose(self) -> None:
        """Release whatever the transport held for the migration."""
        ...


def _quote_identifier(name: str) -> str:
    """A PostgreSQL identifier, quoted.

    A schema name is an identifier, not a value, so it cannot be bound as a
    parameter — it has to be written into the statement, and the only safe
    way to write one is to quote it.
    """
    return '"' + name.replace('"', '""') + '"'


def _quote_literal(value: str) -> str:
    """A PostgreSQL string literal, quoted.

    The counterpart of :func:`_quote_identifier`, for the one place the
    schema appears as a **value** rather than as a name: a guard that
    compares the catalog's ``table_schema`` column against the schema it
    means. There, ``"paa"`` would name a *column* called ``paa``, and the
    comparison would fail with "column does not exist" rather than match.
    """
    return "'" + value.replace("'", "''") + "'"


def _plural(count: int, noun: str) -> str:
    """``3 tables`` — ``1 table``.

    A refusal that says "1 tables" is a refusal nobody reads, and the
    refusals are read by an operator at the worst possible moment.
    """
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _applied_at() -> str:
    """The timestamp a version row carries.

    The format is :func:`paa.storage.relational.database.to_iso`'s, and it
    is borrowed rather than re-spelled: that module imports this one, so
    the import has to happen at call time rather than at import time, or
    the two would be an import cycle.
    """
    from paa.storage.relational.database import to_iso, utc_now

    return to_iso(utc_now())


class MigrationRunner:
    """Carries a database to the schema version this build expects.

    One algorithm, two engines. The runner reads the version log, decides
    what the database is, and carries it forward one version at a time. The
    engine-specific parts are the DDL, the version-recording statement, the
    substrate string and the engine name; everything else is shared, so a
    change to the rules lands on both substrates at once.

    The rules, in the order they are checked. There are **six** outcomes,
    and each one says what the database *is* rather than what the log says:

    1. the recorded version is **newer** than this build's — refused. An
       older build writing to a newer schema is how a ledger is corrupted,
       and the refusal says so rather than failing later in a way that
       blames the data.
    2. the recorded versions are **not contiguous** — refused. A gap means
       the highest version no longer describes the shape, and taking it at
       face value would skip the migration that would have repaired the
       database.
    3. the recorded version is **not the shape's** — refused. The log
       claims a version the catalog does not corroborate: the database
       records version 4 and is missing a table the runtime needs. The log
       is a claim about the database, and a claim is only worth as much as
       the evidence behind it.
    4. there are **no version rows** and the database holds **no runtime
       table** — a fresh database. The ``.sql`` file is applied, and every
       version up to the current one is recorded.
    5. there are **no version rows** and the database holds **every**
       runtime table — a database at the base version whose version was
       never recorded down. It is migrated forward.
    6. there are **no version rows** and the database holds **some** of
       the runtime tables — an incomplete schema, which is refused by name
       rather than migrated. Migrating it would produce a version log that
       describes a shape the database does not have.

    Cases 4, 5 and 6 are the three answers the catalog can give to a
    database with no version log, and they are the reason the runner asks
    the catalog rather than the log: a log that is empty is not the same
    thing as a database that is empty. Case 3 is the same question asked
    of a database that *does* have a log.

    A table the runtime does **not** use is not a refusal, in any of the
    six. It is named in the refusal when something *is* missing — a
    refusal that names half of what it found reads as a partial report —
    and reported at info level when the database is accepted. An extra
    table is not evidence of a broken schema; a missing one is.

    Every refusal is a :class:`~paa.storage.relational.errors.SchemaVersionError`,
    so a caller that catches that class catches every way the runner can
    refuse a database.
    """

    def __init__(
        self,
        *,
        engine: Engine,
        substrate: str,
        log_prefix: str,
        transport: MigrationTransport,
        log: Any,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self._engine = engine
        self._substrate = substrate
        self._log_prefix = log_prefix
        self._transport = transport
        self._log = log
        self._details = dict(details or {})
        self._schema: str | None = None

    # -- the whole job -----------------------------------------------------

    async def run(self) -> None:
        """Bring the database to the schema version this build expects."""
        try:
            await self._run()
        finally:
            # The transport holds a connection and a lock for the duration
            # of the migration; a refusal must release them too, or the
            # next start finds the database locked by a process that has
            # already gone.
            await self._transport.aclose()

    async def _run(self) -> None:
        """The migration itself, with the transport's resources held."""
        self._schema = await self._target_schema()
        versions = await self._version_rows()
        current = versions[-1] if versions else 0

        if current > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"database schema version {current} is newer than the "
                f"{SCHEMA_VERSION} this build understands; upgrade the "
                "runtime, or point it at a database it can read",
                substrate=self._substrate,
                schema_version=current,
                **self._error_details(),
            )
        if versions and versions != list(range(1, current + 1)):
            # A gap in the log means a version was recorded without the
            # migration that produced it — or the log was edited. Either
            # way the highest version no longer describes the shape, and
            # taking it at face value would skip the migration that would
            # have repaired the database.
            raise SchemaVersionError(
                f"the schema version log has a gap: it records {versions}, "
                f"which is not a contiguous run from 1 to {current}. The "
                "database's shape is not described by its version, so it is "
                "not migrated",
                substrate=self._substrate,
                schema_version=current,
                **self._error_details(),
            )

        if versions:
            # The log is not the only evidence. A log that claims a
            # version the *shape* does not have is refused as well: the
            # highest version in the log is the only thing the build would
            # otherwise use to decide what to run, and a log that lies
            # about it is worse than no log.
            await self._refuse_an_incomplete_shape(self._expected_tables(), current)
            for migration in pending(current):
                await self._run_migration(migration)
            return

        # No version rows. Either the database is brand new, or it was
        # created by a build that applied the schema and was interrupted
        # before it recorded the version. The second case is a real
        # database, and treating it as new would stamp it with a version
        # its shape does not have — so the tables are asked about directly.
        present = await self._present_tables()
        expected = self._expected_tables()

        if not present & expected:
            # No runtime table at all: the schema is created outright. A
            # table the runtime does not use is not evidence of a broken
            # schema and is never a refusal — but the database was not
            # empty, and the operator is the only one who can say what the
            # extra table is, so it is named rather than passed over in
            # silence.
            self._log_extra_tables(self._extra_tables(present, expected))
            await self._create_schema()
            await self._record_versions(range(1, SCHEMA_VERSION + 1))
            self._log.info(f"{self._log_prefix}.schema_applied", version=SCHEMA_VERSION)
            return

        missing = expected - present
        extra = self._extra_tables(present, expected)
        if missing:
            # Some of the tables are there and some are not. This is what a
            # schema application leaves behind when it is interrupted half-
            # way, and it is not a database at any version: migrating it
            # would produce a version log that describes a shape the
            # database does not have.
            #
            # The refusal is a ``SchemaVersionError`` like the other two:
            # a caller that catches that class catches every way the
            # runner can refuse a database, rather than having to know
            # that one of the three arrives as a bare storage error.
            #
            # The extra tables are named too. They are not the reason for
            # the refusal — a table the runtime does not use is not
            # evidence of a broken schema — but they are what the
            # operator needs to see to understand *which* database they
            # are looking at, and a refusal that names half of what it
            # found is a refusal that reads as a partial report.
            raise SchemaVersionError(
                "the database's schema is incomplete: "
                f"{len(missing)} of the {len(expected)} tables the runtime "
                "needs are missing ("
                + ", ".join(sorted(missing))
                + ")"
                + self._describe_extra_tables(extra)
                + ". The schema was applied only part of the way, so the "
                "database is not at any schema version and is not migrated. "
                "Restore it from a backup, or point the runtime at a "
                "database it can create from scratch",
                substrate=self._substrate,
                missing_tables=sorted(missing),
                extra_tables=extra,
                **self._error_details(),
            )

        # Every runtime table is present and the log is empty: a database at
        # the base version whose version was never written down.
        self._log_extra_tables(extra)
        await self._record_versions(range(1, BASE_SCHEMA_VERSION + 1))
        for migration in pending(BASE_SCHEMA_VERSION):
            await self._run_migration(migration)

    def _extra_tables(self, present: set[str], expected: frozenset[str]) -> list[str]:
        """The tables the database holds that the runtime does not use.

        Two kinds of table are not extras:

        * the **version log**, which is the runner's own bookkeeping; and
        * a **virtual table** and the shadow tables the engine creates
          beside it (``fts_data``, ``fts_idx`` and the rest), which are
          the engine's own bookkeeping. The schema file declares the
          virtual table and none of its shadow tables, so a catalog that
          holds them is a catalog that matches the schema.
        """
        ignored = {VERSION_LOG_TABLE}
        for virtual in schema_virtual_tables(self._engine):
            ignored.add(virtual)
            ignored.update(name for name in present if name.startswith(f"{virtual}_"))
        return sorted(present - expected - ignored)

    def _describe_extra_tables(self, extra: Sequence[str]) -> str:
        """How the refusal names the tables the runtime does not use.

        An empty list is an empty string, so the refusal reads the same
        whether or not the database holds anything extra.
        """
        if not extra:
            return ""
        return (
            f", and it holds {_plural(len(extra), 'table')} the runtime does "
            f"not use ({', '.join(extra)})"
        )

    def _log_extra_tables(self, extra: Sequence[str]) -> None:
        """Report the tables the runtime does not use, and carry on.

        An extra table is **not** evidence of a broken schema: a database
        may carry a table this build does not know about — one written by
        a later build, or one an operator added — and a missing table is
        evidence, and a missing table is refused. So the extra tables are
        reported at info level and the database is migrated.

        A refusal that named them as well would be wrong: it would make
        a database the runtime can work with look broken.
        """
        if not extra:
            return
        self._log.info(
            f"{self._log_prefix}.schema_extra_tables",
            tables=list(extra),
        )

    def _expected_tables(self) -> frozenset[str]:
        """The tables a database at the base version has.

        Read from the schema file rather than written out, so a table
        added to the schema cannot be forgotten here.

        A schema file the reader cannot understand is a defect in the
        build, and it is reported as one: a ``StorageError``, so a caller
        that catches ``PaaError`` catches it, carrying the reader's own
        message about which file and which construct.
        """
        try:
            return runtime_tables(self._engine)
        except SchemaParseError as exc:
            raise StorageError(
                f"the {self._engine} schema file could not be read: {exc}",
                substrate=self._substrate,
                **self._error_details(),
            ) from exc

    async def _refuse_an_incomplete_shape(self, expected: frozenset[str], current: int) -> None:
        """Refuse a database whose shape is not the one its version claims.

        The version log is a claim about the database, and a claim is only
        worth as much as the evidence behind it. The evidence here is the
        catalog: a database that records version 4 but is missing a table
        the runtime needs is not a database at version 4, and migrating it
        would write a version row over a shape that does not exist.

        The tables the runtime does *not* use are named in the refusal too,
        and reported at info level when the shape is the one the log
        claims. An extra table is not evidence of a broken schema — a
        missing one is — so it is never a refusal on its own.
        """
        present = await self._present_tables()
        missing = expected - present
        extra = self._extra_tables(present, expected)
        if not missing:
            # The shape is the one the log claims. The tables the runtime
            # does not use are reported, and the database is migrated: an
            # extra table is not evidence of a broken schema.
            self._log_extra_tables(extra)
            return
        raise SchemaVersionError(
            f"the schema version log records version {current}, but the "
            f"database does not have the shape that version describes: "
            f"{len(missing)} of the {len(expected)} tables the runtime needs "
            "are missing (" + ", ".join(sorted(missing)) + ")"
            + self._describe_extra_tables(extra)
            + ". The log is not believed, and the database is not migrated",
            substrate=self._substrate,
            schema_version=current,
            missing_tables=sorted(missing),
            extra_tables=extra,
            **self._error_details(),
        )

    def _error_details(self) -> dict[str, Any]:
        """The details every refusal carries.

        The schema the runner resolved is one of them: a server holds
        several databases and each of them several schemas, and a refusal
        that does not say which one it is about leaves the operator
        looking at the wrong database.
        """
        details = dict(self._details)
        if self._schema is not None:
            details.setdefault("schema", self._schema)
        return details

    # -- the pieces --------------------------------------------------------

    async def _target_schema(self) -> str | None:
        """The schema an unqualified name in this database resolves to.

        SQLite has one schema, so there is nothing to resolve. PostgreSQL
        has as many as the search path names, and a name written without a
        schema lands in the first one that exists — which is therefore the
        schema the guards must ask about and the DDL must name, so that
        the guard and the statement it guards act on the same object.

        The schema is read on the transport's own connection, and so is
        everything the migration then does: the DDL is applied on the same
        connection, which is what makes the unqualified ``CREATE TABLE`` in
        the schema file land in the schema this method resolved. A
        *pooled* connection would not do: the pool does not reset a
        connection's session state when it hands it back, so one
        ``SET search_path`` anywhere would move the resolution and the DDL
        together, into a schema nobody chose.
        """
        if self._engine != "postgres":
            return None
        rows = await self._transport.read(_CURRENT_SCHEMA_SQL)
        if not rows or rows[0][0] is None:
            raise StorageError(
                "the database's search path names no schema that exists, so "
                "the tables the runtime needs cannot be found",
                substrate=self._substrate,
                **self._error_details(),
            )
        return str(rows[0][0])

    async def _present_tables(self) -> set[str]:
        """Every table the database holds."""
        if self._engine == "postgres":
            rows = await self._transport.read(
                _LIST_TABLES_SQL["postgres"],
                (self._schema,) if self._schema is not None else (),
            )
        else:
            rows = await self._transport.read(_LIST_TABLES_SQL["sqlite"])
        return {str(row[0]) for row in rows}

    async def _version_rows(self) -> list[int]:
        """Every version the log records, in order.

        A database with no version log at all is not an error: the log is
        created by the schema, and a database that predates it — or one
        whose schema was applied and then interrupted before the log was
        written — has none. Only the *absence of the table* is read as "no
        log"; every other failure is a real failure and propagates, because
        a database that cannot be read is not a database that needs
        creating.

        The read happens on the transport's own connection, outside a write
        transaction, and that is deliberate:

        * the read is finished before any transaction is opened, so the two
          are never held at once and there is nothing to deadlock over;
        * every statement the migration issues names the schema explicitly
          — the placeholder is rendered into it — and the base DDL is
          applied on the *same* connection the schema was resolved on, so
          the unqualified names in it land in the schema the runner
          resolved whatever the session's ``search_path`` says;
        * under READ COMMITTED the read can only be *stale* if another
          process is migrating the same database at the same moment. The
          transport holds an advisory lock for the whole migration, so the
          two cannot be inside it at once: a process that read the log
          before the other committed waits, and then re-runs only the steps
          whose guards say the work is still outstanding. Every guard tests
          the *effect* of its step rather than a counter, so a re-run of a
          step another process has already completed changes nothing, and
          the version row is written with ``ON CONFLICT DO NOTHING``. A
          stale read therefore costs a redundant re-run, not a wrong shape
          — and the re-run cannot fail the second process's start-up,
          because the other process's work has already committed by the
          time the second one looks.
        """
        try:
            rows = await self._transport.read(self._render(_VERSION_ROWS_SQL[self._engine]))
        except QueryRejected as exc:
            if not _is_absent_version_log(exc):
                # The log exists but the read was refused for some other
                # reason — a misread must not be swallowed as "no log",
                # because that reading would send the runner off to
                # create a schema over one that already exists.
                raise
            return []  # the table is absent => no version log
        versions: list[int] = []
        for row in rows:
            try:
                versions.append(int(row[0]))
            except (TypeError, ValueError) as exc:
                # The log is a file an operator can edit. A row that is not
                # a version is not a version this build can reason about,
                # and reading it as one would be a guess.
                raise StorageError(
                    f"the schema version log holds a row that is not a "
                    f"version: {row[0]!r}. The log is not read, and the "
                    "database is not migrated",
                    substrate=self._substrate,
                    **self._error_details(),
                ) from exc
        return versions

    async def _create_schema(self) -> None:
        """Create the database's tables from the engine's ``.sql`` file.

        The whole file, all of it or none of it: a schema that was applied
        half-way is not a database at any version, and the only way to be
        sure the file was applied whole is to apply it whole.
        """
        await self._transport.apply_ddl(schema_ddl(self._engine))

    async def _record_versions(self, versions: Iterable[int]) -> None:
        """Write a version row for each of ``versions``."""
        async with self._transport.transaction() as conn:
            await self._ensure_version_log(conn)
            for version in versions:
                await self._record_version(conn, version, description_for(version))

    async def _ensure_version_log(self, conn: TransactionConnection) -> None:
        """Make sure the version log exists before a row is written to it.

        The log is created by the schema file, but a database that predates
        the log has the tables and not the log — and the log is what says
        which version the database is at, so it has to be there before the
        first version can be recorded. The statement is the one the schema
        file uses, so the table it creates is the table the schema
        describes.
        """
        await self._execute(conn, version_log_ddl(self._engine))

    async def _run_migration(self, migration: Migration) -> None:
        """Carry the database one version forward.

        The whole migration runs in one transaction, so a step that fails
        leaves the database at the version it was at — the version row is
        written last, and a database whose version row is behind its shape
        is re-migrated rather than trusted.

        A failure is reported as a :class:`~paa.core.errors.StorageError`.
        The driver error that caused it is the *cause*, not the message a
        caller sees: a caller that catches ``PaaError`` at the edge of the
        runtime must not have to know that SQLite and PostgreSQL report
        their failures in different vocabularies.
        """
        try:
            async with self._transport.transaction() as conn:
                for step in migration.steps:
                    await self._run_step(conn, step.for_engine(self._engine))
                await self._record_version(conn, migration.version, migration.description)
        except StorageError:
            raise
        except Exception as exc:
            raise StorageError(
                f"schema migration to version {migration.version} failed: {exc}",
                substrate=self._substrate,
                **self._error_details(),
            ) from exc
        self._log.info(f"{self._log_prefix}.schema_migrated", version=migration.version)

    async def _run_step(self, conn: TransactionConnection, step: EngineStep) -> None:
        for guarded in step.guarded:
            if not await self._still_needed(conn, guarded):
                continue
            if guarded.python is not None:
                await guarded.python(conn)
            for statement in self._statements_for(guarded):
                await self._execute(conn, statement)

    async def _still_needed(
        self, conn: TransactionConnection, guarded: GuardedStatement
    ) -> bool:
        """Whether the guarded work has not been done yet.

        The guard returns a row when the work is still outstanding. Anything
        else — no rows — means it is done, or was never applicable.
        """
        guard, params = self._guard_for(guarded)
        async with conn.execute(guard, params) as cur:
            return await cur.fetchone() is not None

    async def _execute(self, conn: TransactionConnection, sql: str) -> None:
        """Run one statement.

        Nothing is fetched: a migration's statements are DDL, and a DDL
        cursor has no rows to fetch — asking for them is an error on one of
        the two engines.
        """
        async with conn.execute(sql):
            pass

    async def _record_version(
        self, conn: TransactionConnection, version: int, description: str
    ) -> None:
        """Write the version row.

        It is written last, after the shape it describes — a version row is
        a claim about the database, and a claim made before the fact is a
        lie the next start believes.
        """
        async with conn.execute(
            self._render(_RECORD_VERSION_SQL[self._engine]),
            (version, _applied_at(), description),
        ):
            pass

    # -- rendering ---------------------------------------------------------

    def _render(self, sql: str) -> str:
        """Write the resolved schema into a statement that *names* an object.

        A statement that names a table has to name the *schema* the table is
        in, or it names a table in whichever schema the search path happens
        to resolve — and the guard that decides whether the statement is
        needed at all reads one schema's catalog, which spans all of them.

        The schema is an identifier here, so it is quoted as one.
        """
        if self._schema is None:
            return sql
        return sql.replace(SCHEMA_PLACEHOLDER, _quote_identifier(self._schema))

    def _render_comparison(self, sql: str) -> str:
        """Write the resolved schema into a statement that *compares* one.

        The counterpart of :meth:`_render`, for the one place the schema
        appears as a value rather than as a name: a guard that compares the
        catalog's ``table_schema`` column against the schema it means. A
        quoted *identifier* would name a column there, and the comparison
        would fail rather than match.

        It is written into the statement rather than bound as a parameter
        because a parameter's position is a promise — the guard's own
        parameters come first, the schema last — and a guard that breaks
        that promise matches no row and skips its step in silence.
        """
        if self._schema is None:
            return sql
        return sql.replace(SCHEMA_PLACEHOLDER, _quote_literal(self._schema))

    def _guard_for(self, guarded: GuardedStatement) -> tuple[str, tuple[Any, ...]]:
        """The guard's SQL and parameters, with the schema written in if it needs one.

        A guard that reads the catalog of one schema *names* that schema
        in its statement: the catalog spans every schema the user can see,
        so a guard that does not say which schema it means is satisfied by
        another schema's table — and the migration it guards is then
        skipped while the version row is written anyway.

        The schema is written in rather than bound, because a schema is an
        identifier and an identifier cannot be a parameter. It is written
        into the *statement* rather than appended to the parameter list
        because the two can then never disagree: a guard whose ``?``
        placeholders and whose parameters did not line up would match no
        row, and a guard that matches no row skips its step in silence.
        """
        if not guarded.schema_scoped:
            return guarded.guard, guarded.guard_params
        if self._schema is None:
            raise StorageError(
                "a schema-scoped guard cannot run without a target schema",
                substrate=self._substrate,
                **self._error_details(),
            )
        return self._render_comparison(guarded.guard), guarded.guard_params

    def _statements_for(self, guarded: GuardedStatement) -> tuple[str, ...]:
        """The statements of a guarded block, with the schema written in.

        A PostgreSQL statement names the schema it acts on, so that it
        acts on the same object the guard asked about.
        """
        return tuple(self._render(statement) for statement in guarded.statements)
