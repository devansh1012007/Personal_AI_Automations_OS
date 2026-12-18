"""The error vocabulary — the contract between a repository and a substrate.

The contract
------------
:mod:`paa.storage.relational.errors` says that a repository catches a
*concept* rather than a driver's exception, and that the translation happens
at the substrate boundary, once. Two things make that claim testable:

* every failure a statement can produce is a
  :class:`~paa.core.errors.StorageError`, so a caller that catches
  ``PaaError`` catches a storage fault whichever engine produced it; and
* the *kind* of failure is preserved, because the kinds mean different
  things: a constraint violation is a statement about the data and will
  fail identically however often it is retried, while a serialization
  failure is contention and may well succeed next time.

Before this file, none of that was tested. The vocabulary, the two
translators and the SQLSTATE table were all untested, and the SQLite
classifier's message list named two errors the shipped SQLite never emits
— so the one place in the repository layer written to *fail closed* on a
bad query could not have caught it.

The tests below run without a server: the translators are pure functions of
a driver's exception, and the SQLSTATE table is a table of strings.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from paa.core.errors import LedgerError, StorageError
from paa.storage.graph.sqlite_backend import SqliteGraphStore
from paa.storage.relational.connection import (
    _SQLITE_CONTENTION_PATTERN,
    translate_sqlite_error,
)
from paa.storage.relational.database import Database
from paa.storage.relational.errors import (
    CheckViolation,
    ConstraintViolation,
    ForeignKeyViolation,
    MalformedDocument,
    NotNullViolation,
    ParameterCountMismatch,
    QueryRejected,
    SerializationFailure,
    UniqueViolation,
)
from paa.storage.relational.postgres import (
    _qmark_to_pyformat,
    _raise_driver_error,
    _translate_postgres_error,
)


class _FakePostgresError(Exception):
    """A driver error carrying a SQLSTATE and nothing else.

    psycopg's exception *class* differs between versions; its SQLSTATE does
    not. So the translation is tested against the portable part.
    """

    def __init__(self, sqlstate: str | None, message: str = "boom") -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


class ProgrammingError(Exception):
    """The driver's own ``ProgrammingError``, under its DB-API name.

    psycopg is an optional extra, so the translator cannot import the class
    to recognise it — it matches the name, which the DB-API fixes. The
    fake therefore has to carry the real name, and it has to carry no
    SQLSTATE, because a statement the driver refuses to send never has one.
    """

    sqlstate: str | None = None

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.sqlstate = None


class _FakePostgresDataError(Exception):
    """A driver error with no SQLSTATE, from the driver's own module.

    psycopg raises ``DataError`` for a NUL byte in a bound string — before
    the statement is sent, so there is no code to classify it by. The
    driver is recognised at the transaction boundary by the *module* its
    error came from, so the fake declares one; that is what makes it a
    driver error at all.
    """

    __module__ = "psycopg.errors"


# ---------------------------------------------------------------------------
# The SQLite classifier
# ---------------------------------------------------------------------------


class TestSqliteTranslation:
    def test_a_unique_violation_is_a_unique_violation(self) -> None:
        exc = sqlite3.IntegrityError("UNIQUE constraint failed: t.c")
        exc.sqlite_errorname = "SQLITE_CONSTRAINT_UNIQUE"  # type: ignore[attr-defined]
        assert isinstance(translate_sqlite_error(exc), UniqueViolation)

    def test_a_primary_key_violation_is_a_unique_violation(self) -> None:
        """SQLite reports a TEXT primary key under its own code."""
        exc = sqlite3.IntegrityError("UNIQUE constraint failed: t.id")
        exc.sqlite_errorname = "SQLITE_CONSTRAINT_PRIMARYKEY"  # type: ignore[attr-defined]
        assert isinstance(translate_sqlite_error(exc), UniqueViolation)

    def test_a_check_violation_is_a_check_violation(self) -> None:
        exc = sqlite3.IntegrityError("CHECK constraint failed: ck_x")
        exc.sqlite_errorname = "SQLITE_CONSTRAINT_CHECK"  # type: ignore[attr-defined]
        assert isinstance(translate_sqlite_error(exc), CheckViolation)

    def test_a_foreign_key_violation_is_a_foreign_key_violation(self) -> None:
        exc = sqlite3.IntegrityError("FOREIGN KEY constraint failed")
        exc.sqlite_errorname = "SQLITE_CONSTRAINT_FOREIGNKEY"  # type: ignore[attr-defined]
        assert isinstance(translate_sqlite_error(exc), ForeignKeyViolation)

    def test_a_not_null_violation_is_a_not_null_violation(self) -> None:
        exc = sqlite3.IntegrityError("NOT NULL constraint failed: t.c")
        exc.sqlite_errorname = "SQLITE_CONSTRAINT_NOTNULL"  # type: ignore[attr-defined]
        assert isinstance(translate_sqlite_error(exc), NotNullViolation)

    def test_contention_is_a_serialization_failure(self) -> None:
        """A locked database is contention, not a statement about the data.

        The wordings are every phrase the shipped ``libsqlite3`` emits, so a
        schema error whose text happens to contain "locked" is not mistaken
        for one — and a real contention is not missed, because a missed
        contention is a retryable failure reported as a generic error, and
        the repository layer only retries a serialization failure.
        """
        for message in (
            "database is locked",
            "database table is locked: hot_serving_ledger",
            "database schema is locked: main",
            "database is busy",
            # The *named* form: SQLite interpolates the name, so the wording
            # is not known in advance and only its shape is.
            "database main is locked",
            "database temp is locked",
            "database is deadlocked",
        ):
            assert isinstance(
                translate_sqlite_error(sqlite3.OperationalError(message)),
                SerializationFailure,
            ), message

    @pytest.mark.parametrize(
        "message",
        [
            "no such table: locked_users",
            "no such table: busy_flag",
            "no such table: unlocked_ledger",
        ],
    )
    def test_a_schema_error_is_not_contention(self, message: str) -> None:
        """A contention word inside a table name is not contention.

        The only consumer of the rejected-query class is written to *fail
        closed* — resolve nothing rather than take the ingestion batch
        down. Contention is retryable and is not caught there, so reading
        a missing table as contention would be exactly the batch-killing
        failure the fail-closed path exists to prevent.
        """
        translated = translate_sqlite_error(sqlite3.OperationalError(message))
        assert isinstance(translated, QueryRejected), message
        assert not isinstance(translated, SerializationFailure), message

    def test_a_placeholder_count_mismatch_is_a_rejected_query(self) -> None:
        """The one class of bug the placeholder translator can introduce.

        SQLite reports it as a ``ProgrammingError`` with no error code, so
        it used to fall through to the generic storage error — and the
        fail-closed path in the repository layer catches the rejected-query
        class, not the generic one.
        """
        exc = sqlite3.ProgrammingError(
            "Incorrect number of bindings supplied. "
            "The current statement uses 1, and there are 3 supplied."
        )
        translated = translate_sqlite_error(exc)
        assert isinstance(translated, ParameterCountMismatch)
        assert isinstance(translated, QueryRejected)

    def test_other_programming_errors_are_not_rejected_queries(self) -> None:
        """``sqlite3.ProgrammingError`` covers more than a count mismatch.

        "you can only execute one statement at a time" and the
        cross-thread guard are not a rejected query, so the
        classification has to be scoped to the wording that means the
        counts disagree.
        """
        for message in (
            "You can only execute one statement at a time.",
            "Objects created in a thread can only be used in that same thread.",
        ):
            translated = translate_sqlite_error(sqlite3.ProgrammingError(message))
            assert isinstance(translated, StorageError), message
            assert not isinstance(translated, QueryRejected), message

    @pytest.mark.parametrize(
        "message",
        [
            "no such table: t",
            "no such function: f",
            "no such column: c",
            "no such index: i",
            "unterminated string",
            "unknown special query: FTS5",
            "fts5: syntax error near \"x\"",
        ],
    )
    def test_a_statement_the_engine_cannot_answer_is_a_rejected_query(
        self, message: str
    ) -> None:
        assert isinstance(
            translate_sqlite_error(sqlite3.OperationalError(message)), QueryRejected
        )

    def test_the_fts5_errors_the_shipped_sqlite_actually_emits(self) -> None:
        """The two errors this classifier used to name, and SQLite never emits.

        A malformed ``MATCH`` expression is reported as "unterminated
        string" or "unknown special query". A classifier that looked for
        "malformed match expression" would never have caught either — and
        the catch it was written for would have stayed dead.
        """
        for message in ("unterminated string", "unknown special query: FTS5"):
            translated = translate_sqlite_error(sqlite3.OperationalError(message))
            assert isinstance(translated, QueryRejected), message

    @pytest.mark.parametrize(
        "message",
        ["malformed match expression", "no such view: v"],
    )
    def test_the_dead_wordings_are_not_carried(self, message: str) -> None:
        """Two wordings the classifier used to claim, and SQLite never emits.

        A malformed ``MATCH`` expression is reported as "fts5: syntax
        error" or "unterminated string", and a missing view is reported
        as "no such table" — both verified against the shipped SQLite.
        Carrying the dead wordings would suggest the classifier knows
        them, and a test that asserted them would lock them in.

        The pair is deliberately a *negative*: the wording the engine
        really uses for a missing view is "no such table", and that one
        **is** a rejected query — see the test above. Asserting the
        wording the engine cannot produce would put a dead string back
        into the vocabulary in the name of removing it.
        """
        translated = translate_sqlite_error(sqlite3.OperationalError(message))
        assert not isinstance(translated, QueryRejected), message

    def test_the_wording_the_engine_actually_uses_is_rejected(self) -> None:
        """The counterpart of the dead wording: the live one is a rejection.

        SQLite reports a missing view as "no such table", so the real
        wording has to be in the rejected-query set — otherwise a missing
        view would be a generic storage error while a missing table is a
        rejected query, which is not a distinction SQLite makes.
        """
        translated = translate_sqlite_error(sqlite3.OperationalError("no such table: v"))
        assert isinstance(translated, QueryRejected)

    def test_a_corrupt_json_row_is_the_data_s_fault_on_both_substrates(self) -> None:
        """The same corrupt row is the same *class* on both substrates.

        The JSON columns are text on both engines, and the server dialect
        casts them back to ``jsonb`` to expand them — so a row holding
        something that is not JSON fails on the server as ``22P02
        invalid_text_representation``. The embedded substrate's JSON
        functions say "malformed JSON" instead.

        Both are the *data's* fault, so both get the class that says so,
        and both are members of the rejected-query family so the
        repository layer's one fail-closed handler catches them. Before
        this, the same row was a named class on the server and an
        anonymous generic error here — and the fail-closed handler did
        not fire on this substrate.
        """
        translated = translate_sqlite_error(sqlite3.OperationalError("malformed JSON"))
        assert isinstance(translated, MalformedDocument), translated
        assert isinstance(translated, QueryRejected), translated

    def test_an_unclassified_error_is_still_a_storage_error(self) -> None:
        """The contract is that a repository never sees a driver exception.

        An error this function cannot classify is wrapped rather than
        passed through: a raw ``sqlite3.OperationalError`` escaping from a
        read would break the contract just as surely as a misclassified
        one, and the original is kept as the cause.
        """
        translated = translate_sqlite_error(sqlite3.OperationalError("something else"))
        assert isinstance(translated, StorageError)
        assert not isinstance(translated, ConstraintViolation)

    def test_the_translation_is_idempotent(self) -> None:
        """A wider boundary must not flatten a specific failure.

        The transaction control path catches everything the statement
        boundary already translated. If the translation were not
        idempotent, a unique violation would reach the caller as a vaguer
        storage error.
        """
        original = UniqueViolation("constraint violated: x", substrate="sqlite")
        assert translate_sqlite_error(original) is original

    def test_every_sqlite_error_is_a_storage_error(self) -> None:
        """The one invariant the vocabulary rests on."""
        for exc in (
            sqlite3.IntegrityError("x"),
            sqlite3.OperationalError("x"),
            sqlite3.DatabaseError("x"),
            sqlite3.InterfaceError("x"),
        ):
            assert isinstance(translate_sqlite_error(exc), StorageError)


# ---------------------------------------------------------------------------
# The contention pattern's shape
# ---------------------------------------------------------------------------


class TestTheContentionPattern:
    """The contention match is a *shape*, and the shape is the protection.

    The classifier above evaluates the rejected-query wordings first, so a
    schema error whose text happens to contain "locked" is caught there and
    never reaches the contention match. That ordering is what makes the
    bare-substring version harmless *today* — and it is also what makes it
    harmless by accident: the moment the ordering changes, a bare
    ``locked|deadlocked|busy`` would read "no such table: locked_users" as
    contention, and contention is not caught by the repository layer's
    fail-closed handler. A batch would go down over a missing table.

    So the shape is asserted here, against the pattern itself and not
    against the classifier's behaviour. A bare substring fails this test
    whatever the ordering is; a shape that only happens to work because of
    the ordering does not.

    The classifier matches against the *lowercased* message, so the
    wordings below are the lowercased ones.
    """

    @pytest.mark.parametrize(
        "message",
        [
            "database is locked",
            "database table is locked: hot_serving_ledger",
            "database schema is locked: main",
            "database main is locked",
            "database temp is locked",
            "database is deadlocked",
            "database is busy",
        ],
    )
    def test_the_pattern_matches_the_wordings_sqlite_actually_uses(self, message: str) -> None:
        """Every wording the shipped ``libsqlite3`` carries is contention.

        A contention missed here is a retryable failure reported as a
        generic error, and the repository layer only retries a
        serialization failure.
        """
        assert _SQLITE_CONTENTION_PATTERN.search(message) is not None, message

    @pytest.mark.parametrize(
        "message",
        [
            "no such table: locked_users",
            "no such table: busy_flag",
            "no such table: unlocked_ledger",
            "no such table: deadlocked_users",
            "no such table: lock",
            "the ledger is locked",
            "database table locked",
        ],
    )
    def test_the_pattern_does_not_match_an_identifier_that_merely_says_locked(
        self, message: str
    ) -> None:
        """A contention word inside a name is not contention.

        The match has to be the *whole phrase* SQLite uses — "database
        [name] is locked" — and not the word on its own. The name is
        interpolated by SQLite, so the wording is not known in advance and
        only its shape is; and a table called ``locked_users`` is a missing
        table, which is a rejected query and is caught by the handler that
        fails closed.
        """
        assert _SQLITE_CONTENTION_PATTERN.search(message) is None, message

    def test_the_pattern_is_not_a_bare_substring(self) -> None:
        """The shape, stated as the difference between two spellings.

        A bare ``locked|deadlocked|busy`` matches every positive case
        above and every negative one too. Asserting the difference
        directly names what would be lost: the phrase, and not the word.
        """
        bare = re.compile(r"locked|deadlocked|busy")
        assert bare.search("no such table: locked_users") is not None
        assert _SQLITE_CONTENTION_PATTERN.search("no such table: locked_users") is None


# ---------------------------------------------------------------------------
# The PostgreSQL classifier
# ---------------------------------------------------------------------------


class TestPostgresTranslation:
    def test_a_unique_violation_is_a_unique_violation(self) -> None:
        assert isinstance(
            _translate_postgres_error(_FakePostgresError("23505")), UniqueViolation
        )

    def test_a_check_violation_is_a_check_violation(self) -> None:
        assert isinstance(
            _translate_postgres_error(_FakePostgresError("23514")), CheckViolation
        )

    def test_a_foreign_key_violation_is_a_foreign_key_violation(self) -> None:
        assert isinstance(
            _translate_postgres_error(_FakePostgresError("23503")), ForeignKeyViolation
        )

    def test_a_not_null_violation_is_a_not_null_violation(self) -> None:
        assert isinstance(
            _translate_postgres_error(_FakePostgresError("23502")), NotNullViolation
        )

    @pytest.mark.parametrize("sqlstate", ["40001", "40P01", "25P02", "53300"])
    def test_a_retryable_failure_is_a_serialization_failure(self, sqlstate: str) -> None:
        """``25P02`` is the aborted-transaction state.

        It is what the server says when a statement is attempted inside a
        transaction an earlier failure has already aborted. It is a
        statement about the transaction, not the statement, and the remedy
        is the same: roll back and try again.
        """
        assert isinstance(
            _translate_postgres_error(_FakePostgresError(sqlstate)),
            SerializationFailure,
        )

    @pytest.mark.parametrize(
        "sqlstate", ["42P01", "42883", "42703", "42601"]
    )
    def test_a_statement_the_engine_cannot_answer_is_a_rejected_query(
        self, sqlstate: str
    ) -> None:
        assert isinstance(
            _translate_postgres_error(_FakePostgresError(sqlstate)), QueryRejected
        )

    def test_a_corrupt_document_is_its_own_class(self) -> None:
        """``22P02`` is the data's fault, and the vocabulary says so.

        The JSON columns are text on both engines and the server dialect
        casts them back to ``jsonb`` to expand them, so a row holding
        something that is not JSON raises it. That is a corrupt *row*, not
        a broken query, and the two must not be the same class.

        It is still a rejected query — a subclass of one — because the
        repository path written to fail closed on a bad query has to catch
        it: entity resolution must degrade to "no match" rather than take
        the ingestion batch down, and a corrupt row must not be the thing
        that stops it.
        """
        translated = _translate_postgres_error(_FakePostgresError("22P02"))
        assert isinstance(translated, MalformedDocument)
        assert isinstance(translated, QueryRejected)
        # and it is distinguishable from an ordinary rejected query
        assert not isinstance(
            _translate_postgres_error(_FakePostgresError("42P01")), MalformedDocument
        )

    def test_a_placeholder_count_mismatch_is_a_rejected_query(self) -> None:
        """psycopg's own wording for the bug the translator can introduce.

        The driver's ``ProgrammingError`` carries no SQLSTATE, so it used
        to fall through to the generic storage error — and the fail-closed
        path in the repository layer catches the rejected-query class.
        """
        exc = ProgrammingError("the query has 2 placeholders but 1 parameters were passed")
        translated = _translate_postgres_error(exc)
        assert isinstance(translated, ParameterCountMismatch)
        assert isinstance(translated, QueryRejected)

    def test_other_programming_errors_are_not_count_mismatches(self) -> None:
        """The driver's ``ProgrammingError`` covers more than the count.

        "incomplete placeholder" and "only '%s' ... are allowed" are
        malformed statements rather than a disagreement about how many
        parameters there are, and neither is the cross-thread guard.
        """
        for message in (
            "incomplete placeholder: '%'",
            "only '%s', '%b', '%t' are allowed as placeholders, got '%x'",
            "the object was created in a different thread",
        ):
            translated = _translate_postgres_error(ProgrammingError(message))
            assert isinstance(translated, StorageError), message
            assert not isinstance(translated, ParameterCountMismatch), message

    def test_an_error_with_no_sqlstate_is_still_a_storage_error(self) -> None:
        """psycopg raises ``DataError`` for a NUL in a bound string.

        It carries no SQLSTATE, so it cannot be classified — but it must
        not reach a repository as a driver exception.
        """
        translated = _translate_postgres_error(_FakePostgresError(None))
        assert isinstance(translated, StorageError)

    def test_the_translation_is_idempotent(self) -> None:
        """A wider boundary must not flatten a specific failure.

        The transaction boundary catches everything the statement
        boundary already translated, so the translation has to leave an
        error that is already neutral exactly as it found it.
        """
        original = UniqueViolation("constraint violated: x", substrate="postgres")
        assert _translate_postgres_error(original) is original

    def test_an_unknown_sqlstate_is_still_a_storage_error(self) -> None:
        translated = _translate_postgres_error(_FakePostgresError("99999"))
        assert isinstance(translated, StorageError)
        assert not isinstance(translated, ConstraintViolation)

    def test_every_postgres_error_is_a_storage_error(self) -> None:
        for sqlstate in ("23505", "23514", "23503", "23502", "40001", "42P01", "22P02"):
            assert isinstance(
                _translate_postgres_error(_FakePostgresError(sqlstate)), StorageError
            )


# ---------------------------------------------------------------------------
# The boundary itself
# ---------------------------------------------------------------------------


class TestTheOpenPathIsABoundary:
    """Opening the database is a substrate boundary too.

    The server substrate treats it as one: a DSN that names no reachable
    server arrives from ``PostgresDatabase.connect`` as a
    ``StorageError``. The embedded substrate did not — a path that cannot
    be opened escaped as the driver's own ``sqlite3.OperationalError``,
    so a repository that catches ``StorageError`` to report "the database
    is unhappy" caught nothing on the substrate that ships on every
    laptop.

    The failure is reachable without doing anything unusual: SQLite
    refuses to open a *directory*, and says so in its own vocabulary.
    """

    async def test_an_unopenable_path_raises_a_storage_error(self, tmp_path: Any) -> None:
        """A path SQLite cannot open is a neutral error, not a driver one.

        The path here is a directory. SQLite refuses it with "unable to
        open database file" — a driver exception, which is exactly what
        must not reach a repository.
        """
        unopenable = tmp_path / "a_directory"
        unopenable.mkdir()

        db = Database(unopenable)
        with pytest.raises(StorageError) as excinfo:
            await db.connect()

        assert not isinstance(excinfo.value, sqlite3.Error), excinfo.value

    async def test_the_driver_error_is_kept_as_the_cause(self, tmp_path: Any) -> None:
        """The translation does not lose the driver's own wording.

        The original is the ``__cause__``, so the operator can still read
        "unable to open database file" out of the traceback — the
        translation is a relabelling, not a replacement.
        """
        unopenable = tmp_path / "a_directory"
        unopenable.mkdir()

        db = Database(unopenable)
        with pytest.raises(StorageError) as excinfo:
            await db.connect()

        cause = excinfo.value.__cause__
        assert isinstance(cause, sqlite3.Error), cause
        assert "unable to open database file" in str(cause), cause

    async def test_a_failed_reader_open_leaks_no_connections(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A connect that fails half-way closes everything it opened.

        The write connection and the first reader open before a later
        reader fails; before the fix both stayed open with no owner, because
        the caller saw only the exception and had nothing it could close.
        Each aiosqlite connection owns a worker thread, so a connection
        leaked here is exactly the thread that outlives the event loop and
        surfaces at teardown as "Event loop is closed" noise.
        """
        db = Database(tmp_path / "paa.db")
        calls = {"n": 0}
        opened: list[Any] = []
        original_open = db._open

        async def flaky_open(*, readonly: bool) -> Any:
            calls["n"] += 1
            if calls["n"] == 3:  # the write connection and the first reader opened; the next fails
                # Translated the way ``_open`` itself would, so the failure
                # arrives at connect() in the neutral vocabulary.
                raise translate_sqlite_error(
                    sqlite3.OperationalError("the reader exploded")
                )
            conn = await original_open(readonly=readonly)
            opened.append(conn)
            return conn

        monkeypatch.setattr(db, "_open", flaky_open)
        with pytest.raises(StorageError):
            await db.connect()

        # Nothing the failed connect opened survives it. The failure path
        # runs ``close()``, which closes every reader it had opened and the
        # write connection — and aiosqlite's ``close`` nulls the worker's
        # ``_connection`` (core.py), so asserting on it reads the driver's
        # own state rather than this class's bookkeeping.
        assert db._write_conn is None
        assert db._all_reads == []
        assert len(opened) == 2
        for conn in opened:
            assert conn._connection is None

    async def test_overlapping_connects_open_one_set_of_connections(
        self, tmp_path: Any
    ) -> None:
        """Connects that race still open one set of connections.

        Two tasks may call ``connect()`` at once, and before the lock both
        would pass the fast-path check before either finished opening — each
        opening its own write connection and read pool while the first set
        leaked (every leaked aiosqlite connection holds a worker thread
        that outlives the loop). Three gathered connects leave exactly one
        write connection and one full read pool.
        """
        db = Database(tmp_path / "paa.db")
        try:
            await asyncio.gather(*(db.connect() for _ in range(3)))
            assert db._write_conn is not None
            assert db._read_pool is not None
            assert len(db._all_reads) == db._read_pool_size
            assert db._read_pool.qsize() == db._read_pool.maxsize == db._read_pool_size
        finally:
            await db.close()

    async def test_a_path_with_uri_metacharacters_opens_the_same_file(
        self, tmp_path: Any
    ) -> None:
        """A path holding URI syntax still opens one database.

        The read connections open as URI strings (``file:...?mode=ro``), so
        a path carrying ``?``, ``#`` or a bare ``%`` would otherwise be read
        as URI syntax and re-point the reads at a different file: the writer
        would write one database while every read answered from another, or
        failed to open at all. The path is percent-encoded before it becomes
        a URI, so the file below — whose name holds all three
        metacharacters — is one file for every connection, and the read
        pool sees the writer's schema.
        """
        db = Database(tmp_path / "we?ird#100%.db")
        await db.connect()
        try:
            await db.execute("CREATE TABLE probe (id INTEGER)")
            rows = await db.fetch_all(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name = 'probe'"
            )
            assert [r["name"] for r in rows] == ["probe"]
        finally:
            await db.close()


class TestTheReadPathIsABoundary:
    """A read is a substrate boundary too.

    The repository layer has one place written to *fail closed* when a query
    is rejected — entity resolution, which must answer "no match" rather
    than take down the ingestion batch. That catch was dead code: a read
    raised the driver's own exception, which it cannot catch.
    """

    async def test_a_real_duplicate_is_a_unique_violation(self, tmp_path: Any) -> None:
        """The constraint table is exercised by a *real* violation.

        The classifier reads ``sqlite_errorname`` off the driver's
        exception, and the unit tests set that attribute by hand on a
        fabricated error. If the attribute were ever absent — a different
        SQLite build, a different Python — every constraint would fall
        through to the generic storage error, and the ledger's
        ``except UniqueViolation`` branch would silently stop firing: the
        duplicate would be reported as a generic failure instead of being
        suppressed, and every redelivery would look like a fault.

        So the classification is proved against a violation SQLite itself
        raises.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            # A table of the test's own, so the assertion is about the
            # classifier and not about the ledger's schema.
            await db.execute("CREATE TABLE dupes (id TEXT PRIMARY KEY, name TEXT UNIQUE)")
            await db.execute("INSERT INTO dupes (id, name) VALUES ('a', 'x')")
            with pytest.raises(UniqueViolation):
                await db.execute("INSERT INTO dupes (id, name) VALUES ('b', 'x')")
            with pytest.raises(UniqueViolation):
                await db.execute("INSERT INTO dupes (id, name) VALUES ('a', 'y')")
        finally:
            await db.close()

    async def test_a_missing_table_on_a_read_is_a_rejected_query(
        self, tmp_path: Any
    ) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(QueryRejected):
                await db.fetch_all("SELECT * FROM no_such_table")
        finally:
            await db.close()

    async def test_a_missing_column_on_a_read_is_a_rejected_query(
        self, tmp_path: Any
    ) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(QueryRejected):
                await db.fetch_one("SELECT no_such_column FROM system_state_ledger")
        finally:
            await db.close()

    async def test_a_missing_function_on_a_read_is_a_rejected_query(
        self, tmp_path: Any
    ) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(QueryRejected):
                await db.fetch_value("SELECT no_such_function(1)")
        finally:
            await db.close()

    async def test_a_read_never_raises_a_driver_exception(self, tmp_path: Any) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            for statement in (
                "SELECT * FROM no_such_table",
                "SELECT no_such_column FROM system_state_ledger",
                "SELECT no_such_function(1)",
            ):
                with pytest.raises(StorageError):
                    await db.fetch_all(statement)
        finally:
            await db.close()

    async def test_a_write_never_raises_a_driver_exception(self, tmp_path: Any) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(StorageError):
                await db.execute("INSERT INTO no_such_table (x) VALUES (?)", (1,))
        finally:
            await db.close()

    async def test_a_placeholder_count_mismatch_on_a_read_is_a_rejected_query(
        self, tmp_path: Any
    ) -> None:
        """The failure the placeholder translator can introduce, for real.

        A statement with one placeholder and three parameters is not a
        statement this engine can run, and the fail-closed path in the
        repository layer has to be able to catch it.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(QueryRejected):
                await db.fetch_all(
                    "SELECT * FROM system_state_ledger WHERE event_id = ?", (1, 2, 3)
                )
        finally:
            await db.close()

    async def test_a_placeholder_count_mismatch_on_a_write_is_a_rejected_query(
        self, tmp_path: Any
    ) -> None:
        """The same, through the transaction boundary rather than a read.

        The write path rolls the transaction back before the error leaves,
        so the failure must survive the rollback rather than be replaced
        by it.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(ParameterCountMismatch):
                await db.execute(
                    "INSERT INTO system_state_ledger (event_id) VALUES (?)", (1, 2, 3)
                )
        finally:
            await db.close()

    async def test_a_rolled_back_transaction_leaves_the_connection_usable(
        self, tmp_path: Any
    ) -> None:
        """A failure inside a transaction must not poison the connection.

        The rollback that undoes the failed transaction is itself a
        statement that can fail, and it must never replace the error the
        caller needs to see — nor leave the connection inside a
        transaction the next caller would inherit.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(StorageError):
                await db.execute("INSERT INTO no_such_table (x) VALUES (?)", (1,))
            # The next transaction must begin cleanly.
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e1", "concept", "E1", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
        finally:
            await db.close()

    async def test_a_read_in_flight_survives_a_close_underneath(
        self, tmp_path: Any
    ) -> None:
        """close() while a read holds a pool connection must not raise AttributeError.

        ``close()`` closes every read connection and tears the pool down while
        reads are in flight; a ``finally`` that re-read the pool attribute
        would put the connection back onto ``None`` (an ``AttributeError``
        replacing the read's own failure) or — after a close→connect cycle —
        put a connection aiosqlite has closed for good into the *new* queue,
        poisoning every later borrow. The reader captures the pool it borrowed
        from and only returns the connection to that pool.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        reader = db._reader()
        await reader.__aenter__()
        try:
            await db.close()
        finally:
            # The teardown must not re-queue a connection the close tore down.
            await reader.__aexit__(None, None, None)

        # A close→connect cycle inherits no dead connection.
        await db.connect()
        try:
            assert await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger") == 0
        finally:
            await db.close()


class TestTheTransactionControlPath:
    """The transaction-control statements are a substrate boundary too.

    ``BEGIN IMMEDIATE``, ``ROLLBACK`` and ``COMMIT`` are the substrate's
    own statements rather than the repository layer's, but they run on the
    same connection and fail the same way — a cross-process "database is
    locked" after the busy timeout, a deferred constraint at COMMIT — and
    a raw ``sqlite3`` error escaping from here would break the contract
    just as surely as one escaping from a read.
    """

    async def test_a_locked_begin_is_contention(self, tmp_path: Any) -> None:
        """The remedy is the same as for any contention: try again.

        It has to be distinguishable from a statement about the data,
        which will fail identically however often it is retried.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            conn = db._write_conn
            assert conn is not None
            original = conn.execute

            async def _locked(sql: str, *args: Any, **kwargs: Any) -> Any:
                if sql == "BEGIN IMMEDIATE":
                    raise sqlite3.OperationalError("database is locked")
                return await original(sql, *args, **kwargs)

            conn.execute = _locked  # type: ignore[method-assign]
            with pytest.raises(SerializationFailure):
                async with db.transaction():
                    pass
        finally:
            await db.close()

    async def test_a_failing_rollback_does_not_mask_the_original_error(
        self, tmp_path: Any
    ) -> None:
        """The statement that failed is the interesting failure.

        A rollback that fails must not replace it — and the connection
        must not be handed back holding an open transaction, or the next
        writer would be refused with "cannot start a transaction within a
        transaction".
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            conn = db._write_conn
            assert conn is not None
            original = conn.execute

            async def _rollback_fails(sql: str, *args: Any, **kwargs: Any) -> Any:
                if sql == "ROLLBACK":
                    raise sqlite3.OperationalError("database is locked")
                return await original(sql, *args, **kwargs)

            conn.execute = _rollback_fails  # type: ignore[method-assign]
            with pytest.raises(QueryRejected):
                await db.execute("INSERT INTO no_such_table (x) VALUES (?)", (1,))

            # And the connection is handed back in a usable state: the
            # failed rollback may have left the transaction open, and a
            # connection holding one refuses the next BEGIN.
            conn.execute = original  # type: ignore[method-assign]
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e1", "concept", "E1", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
            rows = await db.fetch_all("SELECT id FROM hot_serving_entity_index")
            assert [r["id"] for r in rows] == ["e1"]
        finally:
            await db.close()

    async def test_a_failing_commit_is_translated_and_leaves_the_connection_usable(
        self, tmp_path: Any
    ) -> None:
        """A commit-time failure is as real as a statement-time one.

        A deferred foreign key is only checked at COMMIT, and a caller
        that believes it committed when it did not is worse off than one
        that knows it did not. The write must be undone and the
        connection left usable.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            conn = db._write_conn
            assert conn is not None
            original = conn.execute

            async def _commit_fails(sql: str, *args: Any, **kwargs: Any) -> Any:
                if sql == "COMMIT":
                    raise sqlite3.OperationalError("cannot commit - no transaction is active")
                return await original(sql, *args, **kwargs)

            conn.execute = _commit_fails  # type: ignore[method-assign]
            with pytest.raises(StorageError):
                async with db.transaction() as tx:
                    await tx.execute(
                        "INSERT INTO hot_serving_entity_index "
                        "(id, class, canonical_name, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (
                            "e1",
                            "concept",
                            "E1",
                            "2026-01-01T00:00:00+00:00",
                            "2026-01-01T00:00:00+00:00",
                        ),
                    )

            # The connection is usable again, and the aborted write is gone.
            conn.execute = original  # type: ignore[method-assign]
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e2", "concept", "E2", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
            rows = await db.fetch_all("SELECT id FROM hot_serving_entity_index")
            assert [r["id"] for r in rows] == ["e2"]
        finally:
            await db.close()


# ---------------------------------------------------------------------------
# The boundary's narrowness
# ---------------------------------------------------------------------------


def _raise_through_the_driver_boundary(exc: Exception) -> None:
    """Re-raise ``exc`` through the server substrate's driver boundary.

    The boundary translates by re-raising, so it has to be called from
    inside an ``except`` block — which is exactly where the substrate
    calls it: the block it wraps is the repository's own code.
    """
    try:
        raise exc
    except Exception as caught:
        _raise_driver_error(caught)


class TestTheDriverBoundaryIsNarrow:
    """The transaction boundary translates the driver's errors and nothing else.

    The boundary is the one place where the boundary is *wider* than a
    single statement: the block it wraps contains the repository's own
    code, so the exception that comes out may be the driver's, one of
    ours, or a plain programming error. Only the first is the driver's to
    translate.

    This is asserted here, without a server. The guarantee used to be
    pinned only by ``tests/storage/test_postgres_contract.py``, which is
    skipped unless ``PAA_TEST_POSTGRES_DSN`` names a live server — so on
    a laptop the guarantee was unproven, and widening the boundary to
    translate *everything* left the whole default suite green. A rule that
    only a server can check is a rule nobody checks.
    """

    def test_the_ledgers_own_error_keeps_its_type(self) -> None:
        """A lost race is a ``LedgerError``, not a ``StorageError``.

        A caller that catches ``LedgerError`` to recognise a lost race
        would not catch a ``StorageError`` instead, so the two substrates
        would report the same domain failure with different exception
        types.
        """
        original = LedgerError("two writers raced for the same state_version")

        with pytest.raises(LedgerError) as excinfo:
            _raise_through_the_driver_boundary(original)

        assert excinfo.value is original

    def test_a_programming_error_keeps_its_type(self) -> None:
        """A ``TypeError`` in the repository is a bug in the repository.

        Reported as an infrastructure fault it sends the operator looking
        in the wrong place.
        """
        original = TypeError("a repository bug")

        with pytest.raises(TypeError) as excinfo:
            _raise_through_the_driver_boundary(original)

        assert excinfo.value is original

    def test_a_storage_error_is_returned_unchanged(self) -> None:
        """The translation is idempotent at the wider boundary too.

        The statement boundary has already translated the driver's error
        into a neutral one, and the transaction boundary catches it on
        the way out. Without the guard, a unique violation would be
        flattened into a vaguer storage error and the ledger's
        ``except UniqueViolation`` branch would stop firing.
        """
        original = UniqueViolation("constraint violated: x", substrate="postgres")

        with pytest.raises(UniqueViolation) as excinfo:
            _raise_through_the_driver_boundary(original)

        assert excinfo.value is original

    def test_a_driver_error_is_still_translated(self) -> None:
        """The boundary is not closed: the driver's errors are still ours.

        A statement the server refuses is a storage failure, and it has
        to arrive as one — otherwise a repository that catches
        ``StorageError`` catches nothing on the server.
        """
        with pytest.raises(UniqueViolation):
            _raise_through_the_driver_boundary(_FakePostgresError("23505"))

    def test_a_driver_error_without_a_sqlstate_is_still_a_storage_error(self) -> None:
        """psycopg's own ``DataError`` carries no SQLSTATE.

        It cannot be classified — there is no code to classify it by — but
        it must not reach a repository as a driver exception. The driver is
        recognised by the *module* its error came from, so the fake
        declares one.
        """
        with pytest.raises(StorageError):
            _raise_through_the_driver_boundary(_FakePostgresDataError("nul byte"))


class _FakeMigrationCursor:
    """The slice of a psycopg cursor the migration transport's ``read`` drives."""

    def __init__(self, error: Exception | None) -> None:
        self._error = error

    async def __aenter__(self) -> _FakeMigrationCursor:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, sql: str, params: Any = ()) -> None:
        if self._error is not None:
            raise self._error

    async def fetchall(self) -> list[Any]:
        raise TypeError("a row-mapping bug in the runner's own code")


class _FakeMigrationConnection:
    """The slice of a psycopg connection the migration transport drives.

    psycopg is an optional extra, so the transport is exercised against the
    two surfaces its boundaries actually touch — ``cursor()`` and
    ``transaction()``, both async context managers — with a scripted
    exception raised where the driver (or the runner's own code) would.
    """

    def __init__(self, cursor_error: Exception | None = None) -> None:
        self._cursor_error = cursor_error

    def cursor(self) -> _FakeMigrationCursor:
        return _FakeMigrationCursor(self._cursor_error)

    def transaction(self) -> Any:
        @asynccontextmanager
        async def _tx() -> AsyncIterator[None]:
            yield None

        return _tx()


def _migration_transport_with(conn: _FakeMigrationConnection) -> Any:
    """A migration transport whose dedicated connection is the fake.

    ``_connection()`` returns the connection it already holds, so presetting
    ``_conn`` bypasses the real connect (and the advisory lock) entirely —
    the transport never touches the ``db`` it was handed here.
    """
    from paa.storage.relational.postgres import _PostgresMigrationTransport

    transport = _PostgresMigrationTransport(db=object())  # type: ignore[arg-type]
    transport._conn = conn
    return transport


class TestTheMigrationTransportBoundaryIsNarrow:
    """The migration transport's boundaries translate the driver's errors and nothing else.

    ``_PostgresMigrationTransport.read`` and ``._transaction`` used to route
    every failure through ``_raise_translated``, which wraps a plain
    programming error as ``StorageError("postgres error: ...")`` — a bug in
    the runner's own code (the Python backfill hooks) mislabelled as an
    infrastructure fault, with the migration version the runner's wrapper
    adds on SQLite stripped away. The runtime ``transaction`` boundary already
    followed ``_raise_driver_error``; the migration transport does too, so one
    failure is reported one way on both engines. These run without a server.
    """

    async def test_a_programming_error_in_a_transaction_body_keeps_its_type(
        self,
    ) -> None:
        """A ``TypeError`` in a backfill hook is a bug, not an infrastructure fault."""
        transport = _migration_transport_with(_FakeMigrationConnection())

        with pytest.raises(TypeError, match="a backfill hook bug"):
            async with transport.transaction():
                raise TypeError("a backfill hook bug")

    async def test_a_driver_error_in_a_transaction_body_is_still_translated(
        self,
    ) -> None:
        """The boundary is not closed: the driver's errors still arrive as ours."""
        transport = _migration_transport_with(_FakeMigrationConnection())

        with pytest.raises(QueryRejected):
            async with transport.transaction():
                raise _FakePostgresError("42P01")

    async def test_a_driver_error_in_a_read_is_still_translated(self) -> None:
        """A statement the server refuses — a missing table — is a ``QueryRejected``."""
        transport = _migration_transport_with(
            _FakeMigrationConnection(cursor_error=_FakePostgresError("42P01"))
        )

        with pytest.raises(QueryRejected):
            await transport.read("SELECT 1 FROM schema_migrations", ())

    async def test_a_programming_error_in_a_read_keeps_its_type(self) -> None:
        """A row-mapping bug keeps its type and its message, as on SQLite."""
        transport = _migration_transport_with(_FakeMigrationConnection())

        with pytest.raises(TypeError, match="a row-mapping bug"):
            await transport.read("SELECT 1", ())


class TestTheTransactionBoundaryIsNarrow:
    """The same guarantee, on the embedded substrate.

    These are the SQLite counterparts of the two contracts in
    ``tests/storage/test_postgres_contract.py`` that had no counterpart
    anywhere: the ledger's own error keeps its type, and a programming
    error keeps its type. They are here, and driver-free, so the
    guarantee is proved on the substrate that ships on every laptop.

    The SQLite boundary is narrow for a different reason than the
    server's, and the difference is worth naming. The server's boundary
    has to *choose* what to translate, because it catches everything the
    block raises. SQLite's does not: the statement boundary only ever
    sees the driver's own errors (``connection.py`` catches
    ``sqlite3.Error`` and nothing else), and the transaction body's own
    exceptions are re-raised by a bare ``raise`` — the same exception,
    with its traceback.
    """

    async def test_the_ledgers_own_error_keeps_its_type(self, tmp_path: Any) -> None:
        """A ``LedgerError`` raised in a transaction body is still one.

        The ledger raises it when an insert is refused by a constraint
        that is not the idempotency key — another writer took the
        version first. A caller that catches that class to recognise the
        race has to catch it here too.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(LedgerError) as excinfo:
                async with db.transaction():
                    raise LedgerError(
                        "ledger append violated an integrity constraint that is not "
                        "the idempotency key"
                    )

            assert not isinstance(excinfo.value, StorageError), excinfo.value
        finally:
            await db.close()

    async def test_a_programming_error_keeps_its_type(self, tmp_path: Any) -> None:
        """A ``TypeError`` in a transaction body is still a ``TypeError``.

        The same argument as on the server: a programming error reported
        as an infrastructure fault sends the operator looking in the wrong
        place, and it makes the two substrates disagree about the same
        code.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(TypeError) as excinfo:
                async with db.transaction():
                    raise TypeError("a repository bug")

            assert not isinstance(excinfo.value, StorageError), excinfo.value
        finally:
            await db.close()

    async def test_the_failure_survives_the_rollback_and_the_connection_is_usable(
        self, tmp_path: Any
    ) -> None:
        """The error the caller needs to see is the one that comes out.

        The rollback that undoes the failed transaction is itself a
        statement that can fail, and it must never replace the failure
        that caused it — nor leave the connection inside a transaction
        the next caller would inherit.
        """
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            with pytest.raises(LedgerError):
                async with db.transaction():
                    raise LedgerError("a lost race")

            # The connection is handed back usable: the next transaction
            # begins cleanly and the write lands.
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e1", "concept", "E1", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
            rows = await db.fetch_all("SELECT id FROM hot_serving_entity_index")
            assert [r["id"] for r in rows] == ["e1"]
        finally:
            await db.close()


# ---------------------------------------------------------------------------
# The placeholder translator
# ---------------------------------------------------------------------------


class TestThePlaceholderTranslator:
    """The ``?``-to-``%s`` translator.

    The repository layer's SQL is written with ``?``; psycopg wants ``%s``.
    The translator is a lexer, and the two constructs it has to get right
    are the ones where a ``?`` is *not* a placeholder: inside a quoted
    literal, and inside a comment. Both engines parse neither, so neither
    may be treated as a placeholder — and a translator that got it wrong
    would produce a statement whose placeholder count disagrees with the
    parameter count, which psycopg refuses.
    """

    def test_a_placeholder_becomes_a_pyformat_placeholder(self) -> None:
        assert _qmark_to_pyformat("SELECT * FROM t WHERE a = ? AND b = ?") == (
            "SELECT * FROM t WHERE a = %s AND b = %s"
        )

    def test_a_question_mark_in_a_literal_is_not_a_placeholder(self) -> None:
        """A ``?`` inside a string is a character on both engines."""
        assert _qmark_to_pyformat("SELECT 'what?' FROM t WHERE a = ?") == (
            "SELECT 'what?' FROM t WHERE a = %s"
        )

    def test_a_percent_is_doubled(self) -> None:
        """psycopg scans the raw bytes, quoted literals included.

        A bare ``%`` would be read as a placeholder marker, so it is
        doubled — which is what psycopg expects, and which it un-doubles
        before sending the query.
        """
        assert _qmark_to_pyformat("SELECT '100%' FROM t WHERE a = ?") == (
            "SELECT '100%%' FROM t WHERE a = %s"
        )

    def test_a_question_mark_in_a_line_comment_is_not_a_placeholder(self) -> None:
        """A comment is not a statement, so a ``?`` in it is not a placeholder."""
        assert _qmark_to_pyformat("SELECT 1 FROM t -- what?\nWHERE b = ?") == (
            "SELECT 1 FROM t -- what?\nWHERE b = %s"
        )

    def test_a_question_mark_in_a_block_comment_is_not_a_placeholder(self) -> None:
        assert _qmark_to_pyformat("SELECT 1 /* what? */ FROM t WHERE b = ?") == (
            "SELECT 1 /* what? */ FROM t WHERE b = %s"
        )

    def test_an_apostrophe_in_a_comment_does_not_swallow_the_statement(self) -> None:
        """The trap the comment handling exists to close.

        An apostrophe inside a comment used to be read as the start of a
        quoted literal, and the literal never closed — so every later
        ``?`` in the statement went unconverted, and psycopg refused the
        query because the placeholder count and the parameter count
        disagreed.
        """
        assert _qmark_to_pyformat("SELECT 1 FROM t -- it's fine\nWHERE b = ?") == (
            "SELECT 1 FROM t -- it's fine\nWHERE b = %s"
        )

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1 FROM t -- what? it's fine\nWHERE b = ?",
            "SELECT 1 /* what? */ FROM t WHERE b = ?",
            "SELECT 'what?' FROM t WHERE b = ?",
            "SELECT 1 FROM t WHERE b = ?",
            # The percent sign is the load-bearing half of the translator:
            # psycopg scans the raw bytes and collapses ``%%`` to ``%``,
            # so a literal ``%`` has to be doubled on the way out or the
            # server receives something the caller never wrote.
            "SELECT '100%' FROM t WHERE b = ?",
            "SELECT 1 FROM t -- 50% done\nWHERE b = ?",
        ],
    )
    def test_the_placeholder_count_agrees_with_the_driver(self, sql: str) -> None:
        """Checked against psycopg's own parser, when psycopg is installed.

        psycopg counts the placeholders in the *raw* bytes — comments and
        quoted literals included — so a translator that disagreed with it
        about the count would produce a statement the driver refuses.

        The count is read as the number of *parts* psycopg returns, which
        is one more than the number of placeholders: the query, then one
        part per placeholder. psycopg's private helper has changed shape
        across versions — it returned a list of bytes before 3.3 and a list
        of part objects after — so the arithmetic is pinned here rather
        than inferred from whichever shape is installed.
        """
        queries = pytest.importorskip("psycopg._queries")
        translated = _qmark_to_pyformat(sql)
        parts = queries._split_query(translated.encode())
        assert len(parts) == 2, (sql, translated)


# ---------------------------------------------------------------------------
# The boundary's output shape
# ---------------------------------------------------------------------------


class _UuidValuedBackend:
    """A backend whose rows carry a ``uuid.UUID`` where SQLite carries text.

    The server substrate stores the entity index's id in a ``UUID`` column,
    so the row a graph read receives carries a ``uuid.UUID`` — a shape the
    embedded substrate never produces. The two shapes have to produce the
    same model, and only the UUID-valued one exercises the coercion.
    """

    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row

    async def fetch_all(self, sql: str, params: Any = ()) -> list[Any]:
        return [self._row]

    async def fetch_one(self, sql: str, params: Any = ()) -> Any:
        return self._row

    async def fetch_value(self, sql: str, params: Any = ()) -> Any:
        return None

    async def execute(self, sql: str, params: Any = ()) -> int:
        return 0

    async def execute_many(self, sql: str, rows: Any) -> None:
        return None

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def table_names(self) -> list[str]:
        return ["hot_serving_entity_index", "hot_serving_relationships"]


class TestTheGraphNeighbourRead:
    """A substrate boundary must produce a model, not a validation error.

    The graph store's one-hop neighbour query joins the entity index and
    reads its id. On the server substrate that id is a ``UUID`` column,
    so it arrives as a :class:`uuid.UUID` — and ``GraphEntity.id`` is a
    pydantic field declared as text. Handing the raw value over raises a
    ``pydantic.ValidationError``, which is not in the vocabulary at all
    and which no repository can catch.

    The graph store has no in-tree caller and the default graph backend
    is kuzu, so this is a public-API defect rather than a crash on the
    default deployment path. It is the same defect the identifier
    coercion exists to prevent, and it was the one read site the coercion
    sweep missed.
    """

    async def test_a_neighbour_id_from_a_uuid_column_arrives_as_text(self) -> None:
        entity_id = uuid.uuid4()
        row: dict[str, Any] = {
            "id": "edge-1",
            "from_entity_id": "e1",
            "to_entity_id": str(entity_id),
            "rel_type": "DEPENDS_ON",
            "weight": 0.5,
            "confidence_decay": 0.004,
            "evidence_count": 1,
            "contradiction_score": 0.0,
            "source_memory_id": None,
            "origin_signal_id": None,
            "created_by_agent": "memory_creator",
            "valid_from": datetime(2026, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "n_id": entity_id,
            "n_class": "concept",
            "n_name": "Beta",
        }
        store = SqliteGraphStore(_UuidValuedBackend(row))  # type: ignore[arg-type]

        neighbours = await store.neighbors("e1")

        assert [n.entity.id for n in neighbours] == [str(entity_id)]
        assert isinstance(neighbours[0].entity.id, str)


class TestTheClosedConnectionIsTranslated:
    """A bare ``ValueError`` from aiosqlite is a driver error, not ours.

    Closing an aiosqlite connection while a statement or fetch is in flight
    raises a bare ``ValueError`` ("Connection closed"), not an ``sqlite3``
    exception. The statement boundary catches ``Exception`` on the server
    substrate; the SQLite boundary catching only ``sqlite3.Error`` would be
    the one place a closed connection escaped translation and reached a
    repository as a raw driver error.
    """

    async def test_a_connection_closed_under_a_fetch_is_translated(self, tmp_path: Any) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            conn = db._write_conn
            assert conn is not None

            class _ClosedCursor:
                rowcount = -1

                async def fetchall(self) -> list[Any]:
                    raise ValueError("Connection closed")

                async def fetchone(self) -> Any:
                    raise ValueError("Connection closed")

                async def fetchmany(self, size: int) -> list[Any]:
                    raise ValueError("Connection closed")

                async def close(self) -> None:
                    return None

            async def _closing_execute(sql: str, params: Any = ()) -> _ClosedCursor:
                return _ClosedCursor()

            conn.execute = _closing_execute  # type: ignore[method-assign]
            with pytest.raises(StorageError):
                async with db.transaction() as tx, tx.execute("SELECT 1") as cur:
                    await cur.fetchall()
        finally:
            await db.close()


class TestTheCancelledRollback:
    """A cancellation landing *during* the ROLLBACK is the ambiguous state too.

    ``except Exception`` cannot see ``CancelledError`` (it is a
    ``BaseException`` since 3.8), so a cancellation during the undo used to
    leave the write connection's transaction state unknown and unreplaced —
    and the next writer refused with "cannot start a transaction within a
    transaction". The signal is re-raised (swallowing it turns task shutdown
    into a hang), but the connection is replaced the same way a failed
    rollback's is.
    """

    async def test_a_cancellation_during_the_rollback_propagates_and_replaces(
        self, tmp_path: Any
    ) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            stale = db._write_conn
            assert stale is not None
            original = stale.execute

            async def _rollback_is_cancelled(sql: str, *args: Any, **kwargs: Any) -> Any:
                if sql == "ROLLBACK":
                    raise asyncio.CancelledError()
                return await original(sql, *args, **kwargs)

            stale.execute = _rollback_is_cancelled  # type: ignore[method-assign]
            with pytest.raises(asyncio.CancelledError):
                async with db.transaction() as tx:
                    await tx.execute("INSERT INTO no_such_table (x) VALUES (?)", (1,))

            # The ambiguous connection is gone, not handed back to the next writer.
            assert db._write_conn is not stale

            stale.execute = original  # type: ignore[method-assign]
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e1", "concept", "E1", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
            rows = await db.fetch_all("SELECT id FROM hot_serving_entity_index")
            assert [r["id"] for r in rows] == ["e1"]
        finally:
            await db.close()


class TestVacuum:
    """VACUUM runs outside a transaction, on a connection taken under the lock.

    The connection is taken *under* the write lock — the same invariant
    ``transaction()`` follows — so a concurrent failed rollback's connection
    replacement cannot strand this VACUUM on a stale, closed connection.
    """

    async def test_vacuum_runs_and_leaves_the_database_usable(self, tmp_path: Any) -> None:
        db = Database(tmp_path / "paa.db")
        await db.connect()
        try:
            await db.execute(
                "INSERT INTO hot_serving_entity_index "
                "(id, class, canonical_name, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("e1", "concept", "E1", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )

            await db.vacuum()

            rows = await db.fetch_all("SELECT id FROM hot_serving_entity_index")
            assert [r["id"] for r in rows] == ["e1"]
        finally:
            await db.close()

    async def test_vacuum_before_a_connect_says_so_plainly(self, tmp_path: Any) -> None:
        db = Database(tmp_path / "paa.db")
        with pytest.raises(StorageError, match="not connected"):
            await db.vacuum()


class TestTheServerConnectLock:
    """The server substrate's ``connect()`` is serialised like the SQLite one's.

    Two tasks may call ``connect()`` at once — a runtime that shares the
    object across coroutines — and without the lock both would pass the
    fast-path check before either finished opening, each opening its own
    pool while the first leaked every connection in it. The lock is
    driver-free to prove: the pool construction needs psycopg, the
    check-then-act does not.
    """

    async def test_overlapping_connects_open_one_pool(self, monkeypatch: Any) -> None:
        from paa.storage.relational.postgres import PostgresDatabase

        db = PostgresDatabase("postgresql://paa:paa@127.0.0.1:1/postgres")
        calls = {"n": 0}

        async def fake_connect() -> None:
            calls["n"] += 1
            await asyncio.sleep(0.01)
            db._pool = object()

        monkeypatch.setattr(db, "_connect", fake_connect)
        await asyncio.gather(*(db.connect() for _ in range(3)))

        assert calls["n"] == 1, "each racing connect opened its own pool"
        assert db._pool is not None


class TestTheMigrationLockCursor:
    """The advisory-lock cursor is closed, like every cursor this layer takes.

    An advisory lock takes no result set, and an unclosed cursor is a
    connection resource held for the life of the session — the same rule the
    dialect's ``lock_correlation`` states for the session-held cursor it
    takes its own advisory lock through.
    """

    async def test_the_lock_takes_its_cursor_in_a_with_block(self) -> None:
        from paa.storage.relational.postgres import (
            PostgresDatabase,
            _PostgresMigrationTransport,
        )

        class _RecordingCursor:
            def __init__(self) -> None:
                self.executed: list[str] = []
                self.closed = False

            async def execute(self, sql: str, params: Any = ()) -> None:
                self.executed.append(sql)

            async def __aenter__(self) -> _RecordingCursor:
                return self

            async def __aexit__(self, *exc: object) -> None:
                self.closed = True

        class _RecordingConnection:
            def __init__(self) -> None:
                self._cursor = _RecordingCursor()

            def cursor(self) -> _RecordingCursor:
                return self._cursor

        transport = _PostgresMigrationTransport(
            PostgresDatabase("postgresql://paa:paa@127.0.0.1:1/postgres")
        )
        transport._conn = _RecordingConnection()

        await transport._lock()

        assert "pg_advisory_lock" in transport._conn._cursor.executed[0]
        assert transport._conn._cursor.closed, "the lock's cursor was left open"
