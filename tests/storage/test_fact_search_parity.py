"""Cross-engine parity for the fact keyword search — one query, one answer.

Why this file exists
--------------------
:meth:`paa.memory.facts.FactRepository.search_facts_by_text` is the
keyword tier of recall, and until issue #95 its query was bound into the
LIKE pattern *unfolded* while the stored text was folded only where the
engine happened to fold it: SQLite's ``LIKE`` folds ASCII case and
PostgreSQL's does not, so "Atlas" found a fact stored as "atlas …" on
the embedded substrate and missed it on the server one. Recall that
depends on which backend served the request is not recall — it is the
same query answered two different ways.

The SQLite-only suite cannot see that class of defect. It can see one
substrate's answer; it can never see that the other substrate's answer
is different. This file puts the **same corpus** into both substrates
and runs the **same** query against both, the way
``tests/storage/test_entity_parity.py`` does for entity resolution.

What it proves
--------------
1. **The same answer.** For every query — mixed-case ASCII over each of
   the three LIKE arms, a metacharacter, a case-differing non-ASCII
   pair, and a miss — the two substrates return the same statements in
   the same order.
2. **The query is folded, not the engine's ``LIKE``.** The queries whose
   case differs from the stored text are answered identically by both
   substrates: the term is folded by
   :func:`paa.storage.relational.dialect.fold_case` and the searched
   arms are wrapped in ``lower()`` in the SQL, so the comparison folds
   on both substrates instead of only on the one whose ``LIKE`` does.
3. **The metacharacter semantics survive the fold.** A ``%`` or an ``_``
   in the query is still searched for literally on both substrates —
   the fold changes the *case* the comparison sees, not the pattern the
   helper escaped.

The corpus is written through the repository's own write path
(``upsert_entity`` / ``add_fact``), in **opposite orders** on the two
substrates, and with distinct confidences so the ranking that orders the
answers is decided by the data rather than by whichever way an engine
happened to arrange ties.

Pointing the suite at a server
------------------------------
The tests need a PostgreSQL server, named by ``PAA_TEST_POSTGRES_DSN``:

.. code-block:: bash

    docker run -d --name paa-test-pg \\
        -e POSTGRES_USER=paa -e POSTGRES_PASSWORD=paa \\
        -e POSTGRES_DB=postgres -p 127.0.0.1:55462:5432 postgres:16
    export PAA_TEST_POSTGRES_DSN="postgresql://paa:paa@127.0.0.1:55462/postgres"
    pytest tests/storage/test_fact_search_parity.py

Without that variable the module **skips**: the default suite has to stay
runnable on a laptop with no server. The DSN names a *server*, not a
database to write to — the fixtures in ``tests/storage/conftest.py``
create a database of the test's own and drop it afterwards, so a run can
never touch the database a deployment is using.

Where the SQLite half of each property lives
--------------------------------------------
Each property below has a counterpart in the ordinary suite, which needs
no server and therefore runs on every machine:

* *a mixed-case query finds the fact* —
  ``tests/memory/test_facts.py::TestSearchFactsByTextCaseFolding``
* *the query is folded rather than the engine* —
  ``tests/memory/test_facts.py::TestSearchFactsByTextCaseFolding``
* *a metacharacter query matches literally* —
  ``tests/coder/test_runtime_tools.py::TestSearchFactsByText``

The parity file is the one that can see the two substrates *disagree*.
"""

from __future__ import annotations

import importlib.util
import os
from typing import Final

import pytest

from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database
from paa.storage.relational.postgres import PostgresDatabase

#: The server the tests run against, or ``None`` when there is none.
#:
#: The environment variable is the house convention for a test-only switch:
#: it names the server, and the fixtures make their own database on it.
DSN = os.environ.get("PAA_TEST_POSTGRES_DSN")

#: The guard for the heavy dependency. ``psycopg`` is never imported at
#: module scope: a minimal install must be able to import this module (and
#: skip) without the extra.
HAS_PSYCOPG = (
    importlib.util.find_spec("psycopg") is not None
    and importlib.util.find_spec("psycopg_pool") is not None
)

pytestmark = [
    pytest.mark.requires_postgres,
    pytest.mark.skipif(
        not HAS_PSYCOPG or not DSN,
        reason="needs the 'postgres' extra and PAA_TEST_POSTGRES_DSN",
    ),
]

#: One fact of the corpus: the entity's class and name, the predicate and
#: object value of the fact, and the confidence that ranks it. The confidences
#: are distinct on purpose — the comparison is over ordered answers, and a tie
#: in the ranking would leave the order to the ids, which differ between the
#: two substrates.
_CorpusRow = tuple[str, str, str, str, float]

_CORPUS: Final[tuple[_CorpusRow, ...]] = (
    # The issue's own shape: a lowercase entity name the query capitalizes.
    ("project", "atlas", "deploys", "freeze on Fridays", 0.9),
    # A mixed-case stored name, so the case difference runs the other way.
    ("concept", "Widget", "is", "50% complete", 0.8),
    # Non-ASCII stored lowercase: the axis the *Python* fold of the query
    # covers and an engine's ASCII-only fold does not.
    ("place", "café", "serves", "espresso", 0.7),
    # Metacharacters in the stored text, so the escaping survives the fold.
    ("concept", "gauge", "reads", "a_b and back\\slash", 0.6),
)

#: The queries the parity assertions run over. Each one is there for a
#: reason, and the reason is in the comment.
_QUERIES: Final[tuple[str, ...]] = (
    # The issue's own shape — the entity's name in the statement arm.
    "Atlas",
    # The object arm, in the opposite case to the stored text.
    "FRIDAYS",
    # The predicate arm, in the opposite case to the stored text.
    "Deploys",
    # The statement arm again, stored "Widget", asked lowercase.
    "widget",
    # Non-ASCII, stored lowercase: found only because the *query* is folded.
    "CAFÉ",
    # A metacharacter, still searched for literally.
    "50%",
    "_",
    "\\",
    # Exact lowercase — the arm that was never broken, pinned so the fix
    # cannot regress it.
    "espresso",
    # A miss: "no match" has to be the same answer on both substrates too.
    "zzz",
)


async def _statements(repo: FactRepository, query: str) -> list[str]:
    """The answer to one query, as the rendered statements, in ranked order.

    The statement is the text the search actually matches against — the
    entity name, the predicate and the object value joined by spaces — so
    it names the arm that matched without naming the column.
    """
    return [fact.statement for fact in await repo.search_facts_by_text(query)]


@pytest.fixture
async def substrates(
    db: Database, postgres: PostgresDatabase
) -> tuple[FactRepository, FactRepository]:
    """The corpus in both substrates, written in opposite orders.

    The order is the same discipline the entity parity file uses: the two
    substrates hold the same rows, and an answer that depended on the
    physical order of the rows would be an answer that depended on which
    substrate served it. The ranking is decided by the distinct
    confidences, so the written order cannot leak into the answer.
    """
    sqlite_repo = FactRepository(db)
    postgres_repo = FactRepository(postgres)
    for class_, name, predicate, object_value, confidence in _CORPUS:
        entity_id = await sqlite_repo.upsert_entity(class_, name)
        await sqlite_repo.add_fact(
            entity_id, predicate, object_value, confidence=confidence
        )
    for class_, name, predicate, object_value, confidence in reversed(_CORPUS):
        entity_id = await postgres_repo.upsert_entity(class_, name)
        await postgres_repo.add_fact(
            entity_id, predicate, object_value, confidence=confidence
        )
    return sqlite_repo, postgres_repo


class TestTheSameAnswer:
    """One query, run against both backends, has to get one answer."""

    async def test_one_query_answers_the_same_on_both_backends(
        self, substrates: tuple[FactRepository, FactRepository]
    ) -> None:
        """The issue's own shape: "Atlas", asked of "atlas deploys …".

        Both halves are load-bearing: the two substrates must *agree*, and
        the answer must be *the fact* — a suite that only compared the two
        answers would pass on two empty ones, and the recall half is the
        half the issue was filed about.
        """
        sqlite_repo, postgres_repo = substrates

        sqlite_answer = await _statements(sqlite_repo, "Atlas")
        postgres_answer = await _statements(postgres_repo, "Atlas")

        assert sqlite_answer == postgres_answer, "recall depends on the backend"
        assert sqlite_answer == ["atlas deploys freeze on Fridays"]

    @pytest.mark.parametrize("query", _QUERIES)
    async def test_every_query_answers_identically_on_both_substrates(
        self, substrates: tuple[FactRepository, FactRepository], query: str
    ) -> None:
        """No query's answer is a function of which substrate served it."""
        sqlite_repo, postgres_repo = substrates

        assert await _statements(sqlite_repo, query) == await _statements(
            postgres_repo, query
        )

    async def test_the_folded_query_finds_the_fact_on_both_substrates(
        self, substrates: tuple[FactRepository, FactRepository]
    ) -> None:
        """Case-differing queries find their facts on both substrates.

        Every one of these used to be answered differently by the two
        substrates — matched on SQLite, whose ``LIKE`` folds ASCII case,
        and missed on PostgreSQL, whose does not. Each is asserted as a
        *find* rather than as an agreement, because the agreement alone
        could be two misses agreeing.
        """
        sqlite_repo, postgres_repo = substrates
        expected = {
            "Atlas": "atlas deploys freeze on Fridays",
            "FRIDAYS": "atlas deploys freeze on Fridays",
            "Deploys": "atlas deploys freeze on Fridays",
            "widget": "Widget is 50% complete",
            "CAFÉ": "café serves espresso",
        }
        for query, statement in expected.items():
            for repo in (sqlite_repo, postgres_repo):
                assert await _statements(repo, query) == [statement], query

    async def test_a_metacharacter_query_stays_literal_on_both_substrates(
        self, substrates: tuple[FactRepository, FactRepository]
    ) -> None:
        """The fold must not widen a metacharacter into a wildcard.

        A ``%``, an ``_`` and a backslash are each searched for literally
        on both substrates — the escaping is :func:`like_pattern`'s and
        happens *after* the fold, so the fold cannot un-escape anything.
        """
        sqlite_repo, postgres_repo = substrates
        for repo in (sqlite_repo, postgres_repo):
            assert await _statements(repo, "50%") == ["Widget is 50% complete"]
            assert await _statements(repo, "_") == ["gauge reads a_b and back\\slash"]
            assert await _statements(repo, "\\") == ["gauge reads a_b and back\\slash"]
