"""Vector recall layer.

The point of this file is *behavioural equivalence*. The runtime picks its
vector backend at boot from ``StorageSettings.backend_vector``, so an integrator
reading ``search()`` must not have to know which engine answered. Almost every
test here is therefore parametrised over both backends and asserts on the
contract, not the implementation — plus one test that runs both engines side by
side over the same data and diffs the results directly, because "each passed its
own copy of the suite" is a weaker claim than "they returned the same rows".

Qdrant tests are marked ``requires_vector`` and skip when the extra is absent.
"""

from __future__ import annotations

import importlib.util
import itertools
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from paa.config import ModelSettings, Settings, StorageSettings
from paa.core.errors import StorageError
from paa.storage.vector import (
    ABSOLUTE_FACTS_INDEX,
    ACTIVE_FACTS,
    RFC_COLLECTIONS,
    HashEmbedder,
    NumpyVectorStore,
    QdrantVectorStore,
    SearchHit,
    VectorPoint,
    VectorStore,
    cosine_similarity,
    get_embedder,
    get_vector_store,
)
from paa.storage.vector.store import check_rfc_collection_width, payload_matches

HAS_QDRANT = importlib.util.find_spec("qdrant_client") is not None
HAS_SENTENCE_TRANSFORMERS = importlib.util.find_spec("sentence_transformers") is not None

BACKENDS = [
    pytest.param("numpy", id="numpy"),
    pytest.param(
        "qdrant",
        id="qdrant",
        marks=[
            pytest.mark.requires_vector,
            pytest.mark.skipif(not HAS_QDRANT, reason="qdrant-client is not installed"),
        ],
    ),
]

DIM = 8
COLLECTION = "active_facts"

StoreOpener = Callable[[], Awaitable[VectorStore]]


def build_store(backend: str, root: Path) -> VectorStore:
    if backend == "numpy":
        return NumpyVectorStore(root / "numpy")
    return QdrantVectorStore(path=root / "qdrant")


def unit(*values: float) -> list[float]:
    """A DIM-wide unit vector from the leading components given."""
    vector = np.zeros(DIM, dtype=np.float32)
    vector[: len(values)] = values
    norm = float(np.linalg.norm(vector))
    assert norm > 0, "test vectors must not be degenerate"
    return (vector / norm).tolist()


def ids_of(hits: list[SearchHit]) -> list[str]:
    return [hit.id for hit in hits]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(params=BACKENDS)
def backend(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
async def open_store(backend: str, tmp_path: Path):
    """Open a store at a stable path; calling again reopens the same data.

    The previous handle is closed first. Embedded Qdrant holds an exclusive file
    lock on its directory, so a reopen test that left the old client alive would
    deadlock rather than fail informatively.
    """
    live: list[VectorStore] = []

    async def _open() -> VectorStore:
        for store in live:
            await store.close()
        live.clear()
        store = build_store(backend, tmp_path)
        live.append(store)
        return store

    yield _open

    for store in live:
        await store.close()


@pytest.fixture
async def store(open_store: StoreOpener) -> VectorStore:
    """A store with the ``active_facts`` collection already provisioned."""
    instance = await open_store()
    await instance.ensure_collection(COLLECTION, DIM)
    return instance


async def seed(store: VectorStore) -> None:
    """Four points along distinguishable axes with mixed payloads."""
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(
                id="fact-north",
                vector=unit(1.0, 0.0),
                payload={"entity_id": "e1", "memory_scope": "global", "predicate": "owns"},
            ),
            VectorPoint(
                id="fact-northeast",
                vector=unit(1.0, 1.0),
                payload={"entity_id": "e1", "memory_scope": "session-a", "predicate": "owns"},
            ),
            VectorPoint(
                id="fact-east",
                vector=unit(0.0, 1.0),
                payload={"entity_id": "e2", "memory_scope": "session-b", "predicate": "reads"},
            ),
            VectorPoint(
                id="fact-south",
                vector=unit(-1.0, 0.0),
                payload={"entity_id": "e2", "memory_scope": "global", "predicate": "reads"},
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Collection lifecycle
# ---------------------------------------------------------------------------


async def test_ensure_collection_is_idempotent(open_store: StoreOpener) -> None:
    store = await open_store()

    assert await store.collection_exists(COLLECTION) is False
    await store.ensure_collection(COLLECTION, DIM)
    assert await store.collection_exists(COLLECTION) is True

    await store.upsert(
        COLLECTION, [VectorPoint(id="p1", vector=unit(1.0), payload={"entity_id": "e1"})]
    )

    # A second ensure must be a no-op, not a truncate.
    await store.ensure_collection(COLLECTION, DIM)
    await store.ensure_collection(COLLECTION, DIM)
    assert await store.count(COLLECTION) == 1


async def test_ensure_collection_rejects_a_width_change(store: VectorStore) -> None:
    with pytest.raises(StorageError) as excinfo:
        await store.ensure_collection(COLLECTION, DIM * 2)
    assert excinfo.value.substrate in {"qdrant", "numpy"}


def test_a_collection_created_in_a_race_is_width_checked(tmp_path: Path) -> None:
    """The benign-race path runs the same width check as the pre-existence path.

    Embedded mode is single-process, so the create race is server-only — and
    a server is exactly where an independent writer exists. A process that
    loses the race used to accept whatever collection the winner had made;
    the same width refusal runs on both paths now, so a mismatched-width
    collection is refused as loudly as it would have been before the race.
    The client is a stub: the race needs no Qdrant, only the check-then-act
    around it.
    """

    class _RacingClient:
        """``collection_exists`` is False until ``create_collection`` loses the race."""

        def __init__(self) -> None:
            self.exists = False

        def collection_exists(self, name: str) -> bool:
            return self.exists

        def create_collection(self, **kwargs: Any) -> None:
            # Another writer created the collection between this process's
            # existence check and its create call.
            self.exists = True
            raise RuntimeError("simulated concurrent create")

        def get_collection(self, name: str) -> Any:
            # The collection the winner made is 768-wide; this process asked
            # for 384.
            return SimpleNamespace(
                config=SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=768)))
            )

        def close(self) -> None:
            pass

    class _AnyParams:
        """Stands in for the qdrant models the create call is built with."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    store = QdrantVectorStore(path=tmp_path / "qd")
    store._client = _RacingClient()
    store._models = SimpleNamespace(
        VectorParams=_AnyParams,
        Distance=SimpleNamespace(COSINE="cosine"),
        HnswConfigDiff=_AnyParams,
    )
    with pytest.raises(StorageError, match="different vector width") as excinfo:
        store._sync_ensure("active_facts", 384, hnsw_m=16, ef_construct=100)
    assert excinfo.value.details["existing_dimensions"] == 768
    assert excinfo.value.details["requested_dimensions"] == 384


async def test_rfc_collections_are_provisioned(open_store: StoreOpener) -> None:
    store = await open_store()
    await store.ensure_rfc_collections()

    for spec in RFC_COLLECTIONS:
        assert await store.collection_exists(spec.name) is True
        assert await store.count(spec.name) == 0


async def test_operations_on_a_missing_collection_raise(open_store: StoreOpener) -> None:
    store = await open_store()
    for operation in (
        store.count("nope"),
        store.search("nope", unit(1.0)),
        store.delete("nope", ["x"]),
        store.count_stale("nope", {"x"}),
    ):
        with pytest.raises(StorageError):
            await operation


async def test_invalid_collection_name_is_refused(open_store: StoreOpener) -> None:
    store = await open_store()
    with pytest.raises(StorageError):
        await store.ensure_collection("../escape", DIM)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


async def test_search_returns_nearest_first(store: VectorStore) -> None:
    await seed(store)

    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=3)

    assert ids_of(hits) == ["fact-north", "fact-northeast", "fact-east"]
    assert hits[0].score == pytest.approx(1.0, abs=1e-5)
    assert hits[1].score == pytest.approx(0.7071, abs=1e-3)
    assert hits[2].score == pytest.approx(0.0, abs=1e-5)
    # Scores must be monotonically non-increasing.
    assert all(a.score >= b.score for a, b in itertools.pairwise(hits))


async def test_search_respects_limit(store: VectorStore) -> None:
    await seed(store)
    assert len(await store.search(COLLECTION, unit(1.0, 0.0), limit=2)) == 2
    assert len(await store.search(COLLECTION, unit(1.0, 0.0), limit=99)) == 4


async def test_search_returns_payloads_verbatim(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=1)
    assert hits[0].payload == {
        "entity_id": "e1",
        "memory_scope": "global",
        "predicate": "owns",
    }


async def test_score_threshold_is_inclusive_and_drops_the_rest(store: VectorStore) -> None:
    await seed(store)

    strict = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, score_threshold=0.9)
    assert ids_of(strict) == ["fact-north"]

    loose = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, score_threshold=0.5)
    assert ids_of(loose) == ["fact-north", "fact-northeast"]

    # Nothing clears a threshold above the cosine ceiling.
    assert await store.search(COLLECTION, unit(1.0, 0.0), score_threshold=1.5) == []


async def test_search_on_an_empty_collection_is_empty(store: VectorStore) -> None:
    assert await store.search(COLLECTION, unit(1.0, 0.0)) == []


async def test_search_rejects_a_wrong_width_query(store: VectorStore) -> None:
    with pytest.raises(StorageError):
        await store.search(COLLECTION, [1.0, 0.0])


async def test_search_rejects_a_zero_limit(store: VectorStore) -> None:
    with pytest.raises(StorageError):
        await store.search(COLLECTION, unit(1.0), limit=0)


# ---------------------------------------------------------------------------
# Payload filters
# ---------------------------------------------------------------------------


async def test_filter_equality(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={"entity_id": "e2"})
    assert set(ids_of(hits)) == {"fact-east", "fact-south"}


async def test_filter_membership(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(
        COLLECTION,
        unit(1.0, 0.0),
        limit=10,
        filters={"memory_scope": ["global", "session-b"]},
    )
    assert set(ids_of(hits)) == {"fact-north", "fact-east", "fact-south"}


async def test_filter_matches_any_element_of_an_array_payload(store: VectorStore) -> None:
    """A stored array matches a scalar filter on any of its elements.

    A real Qdrant server matches a filter value against any element of a
    stored array payload; the numpy backend's evaluator fans the comparison
    out the same way, so a stored ``{"tags": ["a", "b"]}`` filters
    identically on both backends. Before the fan-out existed, the array
    matched on Qdrant and matched nothing on numpy — a backend-parity bug
    that silently changed which facts recall.
    """
    await seed(store)
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(
                id="fact-tagged",
                vector=unit(0.9, 0.1),
                payload={"tags": ["deploy", "platform"]},
            ),
        ],
    )
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={"tags": "deploy"})
    assert ids_of(hits) == ["fact-tagged"]
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={"tags": "platform"})
    assert ids_of(hits) == ["fact-tagged"]
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={"tags": "nope"})
    assert hits == []


def test_payload_matches_fans_out_over_array_payloads() -> None:
    """The numpy evaluator's fan-out, pinned at the unit level.

    Tuples are included with lists: a payload round-tripped from JSON
    arrives as a list, but Python callers hand tuples just as freely, and
    both shapes must see the same match.
    """
    accepted = {"tags": ("deploy",)}
    assert payload_matches({"tags": ["deploy", "platform"]}, accepted)
    assert payload_matches({"tags": ("deploy",)}, accepted)
    assert not payload_matches({"tags": ["invoice"]}, accepted)
    # a field absent from the payload never matches, array or not
    assert not payload_matches({}, accepted)


async def test_multiple_filter_fields_are_anded(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(
        COLLECTION,
        unit(1.0, 0.0),
        limit=10,
        filters={"entity_id": "e1", "memory_scope": ["session-a", "session-z"]},
    )
    assert ids_of(hits) == ["fact-northeast"]


async def test_filter_on_a_missing_field_matches_nothing(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(
        COLLECTION, unit(1.0, 0.0), limit=10, filters={"never_set": "anything"}
    )
    assert hits == []


async def test_empty_membership_list_matches_nothing(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={"entity_id": []})
    assert hits == []


async def test_empty_filter_dict_is_no_filter(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10, filters={})
    assert len(hits) == 4


async def test_filters_compose_with_threshold(store: VectorStore) -> None:
    await seed(store)
    hits = await store.search(
        COLLECTION,
        unit(1.0, 0.0),
        limit=10,
        score_threshold=0.5,
        filters={"predicate": "owns"},
    )
    assert ids_of(hits) == ["fact-north", "fact-northeast"]


async def test_float_filter_values_are_refused(store: VectorStore) -> None:
    """See normalise_filters: floats would make the two backends disagree."""
    await seed(store)
    with pytest.raises(StorageError):
        await store.search(COLLECTION, unit(1.0, 0.0), filters={"importance": 0.5})


async def test_bool_filter_values_are_refused(store: VectorStore) -> None:
    """Embedded Qdrant says ``True == 1``; a Qdrant server does not.

    Rather than pick a winner and have the meaning of a filter change on the day
    someone sets ``qdrant_url``, the ambiguous input is rejected. See
    ``normalise_filters``.
    """
    await seed(store)
    with pytest.raises(StorageError) as excinfo:
        await store.search(COLLECTION, unit(1.0, 0.0), filters={"pinned": True})
    assert "bool" in str(excinfo.value)


async def test_int_filters_work(store: VectorStore) -> None:
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(id="v1", vector=unit(1.0), payload={"version": 1}),
            VectorPoint(id="v2", vector=unit(0.0, 1.0), payload={"version": 2}),
        ],
    )
    assert ids_of(await store.search(COLLECTION, unit(1.0), filters={"version": 1})) == ["v1"]
    assert set(
        ids_of(await store.search(COLLECTION, unit(1.0), filters={"version": [1, 2]}))
    ) == {"v1", "v2"}
    # Ints and their string forms are distinct in both backends.
    assert await store.search(COLLECTION, unit(1.0), filters={"version": "1"}) == []


async def test_bool_inside_a_membership_list_is_refused(store: VectorStore) -> None:
    """A bool is refused inside a list for the same reason it is refused bare.

    The list form is not a loophole: ``{"scope": ["a", True]}`` has exactly
    the same ambiguity as ``{"scope": True}``, so the two backends would
    disagree about it in exactly the same way.
    """
    await seed(store)
    with pytest.raises(StorageError) as excinfo:
        await store.search(
            COLLECTION, unit(1.0, 0.0), filters={"memory_scope": ["global", True]}
        )
    assert "bool" in str(excinfo.value)


async def test_float_inside_a_membership_list_is_refused(store: VectorStore) -> None:
    """Floats are refused inside a list for the same reason they are refused bare."""
    await seed(store)
    with pytest.raises(StorageError):
        await store.search(
            COLLECTION, unit(1.0, 0.0), filters={"memory_scope": ["global", 0.5]}
        )


# ---------------------------------------------------------------------------
# Upsert, delete, count
# ---------------------------------------------------------------------------


async def test_upsert_replaces_by_id(store: VectorStore) -> None:
    await seed(store)
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(
                id="fact-north",
                vector=unit(0.0, 0.0, 1.0),
                payload={"entity_id": "e9", "memory_scope": "global"},
            )
        ],
    )

    assert await store.count(COLLECTION) == 4
    hits = await store.search(COLLECTION, unit(0.0, 0.0, 1.0), limit=1)
    assert hits[0].id == "fact-north"
    assert hits[0].score == pytest.approx(1.0, abs=1e-5)
    assert hits[0].payload["entity_id"] == "e9"


async def test_upsert_of_nothing_is_a_no_op(store: VectorStore) -> None:
    assert await store.upsert(COLLECTION, []) == 0
    assert await store.count(COLLECTION) == 0


async def test_upsert_rejects_a_wrong_width_vector(store: VectorStore) -> None:
    with pytest.raises(StorageError):
        await store.upsert(COLLECTION, [VectorPoint(id="bad", vector=[1.0, 0.0])])


async def test_upsert_rejects_a_zero_vector(store: VectorStore) -> None:
    with pytest.raises(StorageError):
        await store.upsert(COLLECTION, [VectorPoint(id="zero", vector=[0.0] * DIM)])


async def test_upsert_rejects_a_reserved_payload_key(store: VectorStore) -> None:
    with pytest.raises(StorageError):
        await store.upsert(
            COLLECTION,
            [VectorPoint(id="sneaky", vector=unit(1.0), payload={"__paa_point_id": "spoof"})],
        )


async def test_upsert_rejects_a_bool_payload_value(store: VectorStore) -> None:
    """Refusing bool *filter* values does not close the divergence hole alone.

    ``True == 1`` in Python and in embedded Qdrant, and a real server's
    typed payload index disagrees — so a stored bool quietly changes
    meaning the day ``qdrant_url`` is set. The filter rule is mirrored for
    payloads at the upsert boundary: a bool is refused bare or nested
    inside a list. Flags travel as "true"/"false" strings, or as ints
    used consistently.
    """
    with pytest.raises(StorageError, match="bool payload values are refused"):
        await store.upsert(
            COLLECTION,
            [VectorPoint(id="flagged", vector=unit(1.0), payload={"enabled": True})],
        )
    with pytest.raises(StorageError, match="bool payload values are refused"):
        await store.upsert(
            COLLECTION,
            [VectorPoint(id="flagged", vector=unit(1.0), payload={"flags": ["on", False]})],
        )


async def test_upsert_normalises_unnormalised_input(store: VectorStore) -> None:
    """Callers may hand over raw vectors; the store owns normalisation."""
    await store.upsert(
        COLLECTION, [VectorPoint(id="big", vector=[5.0] + [0.0] * (DIM - 1))]
    )
    hits = await store.search(COLLECTION, unit(1.0), limit=1)
    assert hits[0].score == pytest.approx(1.0, abs=1e-5)


async def test_upsert_accepts_a_numpy_vector(store: VectorStore) -> None:
    await store.upsert(
        COLLECTION,
        [VectorPoint(id="arr", vector=np.asarray(unit(1.0), dtype=np.float32))],
    )
    assert await store.count(COLLECTION) == 1


async def test_delete_removes_and_reports_what_existed(store: VectorStore) -> None:
    await seed(store)

    assert await store.delete(COLLECTION, ["fact-north", "never-existed"]) == 1
    assert await store.count(COLLECTION) == 3
    assert "fact-north" not in ids_of(await store.search(COLLECTION, unit(1.0, 0.0), limit=10))

    # Deleting again reports zero rather than failing.
    assert await store.delete(COLLECTION, ["fact-north"]) == 0
    assert await store.delete(COLLECTION, []) == 0


async def test_delete_leaves_the_rest_searchable(store: VectorStore) -> None:
    await seed(store)
    await store.delete(COLLECTION, ["fact-northeast", "fact-east"])

    hits = await store.search(COLLECTION, unit(1.0, 0.0), limit=10)
    assert ids_of(hits) == ["fact-north", "fact-south"]
    assert await store.count(COLLECTION) == 2


async def test_retain_only_removes_points_outside_the_live_set(store: VectorStore) -> None:
    await seed(store)

    removed = await store.retain_only(COLLECTION, {"fact-north", "fact-south"})

    assert removed == 2
    assert await store.count(COLLECTION) == 2
    assert ids_of(await store.search(COLLECTION, unit(1.0, 0.0), limit=10)) == [
        "fact-north",
        "fact-south",
    ]
    # Reconciliation is idempotent once the index matches the relational set.
    assert await store.retain_only(COLLECTION, {"fact-north", "fact-south"}) == 0


async def test_count_stale_previews_what_retain_only_would_remove(
    store: VectorStore,
) -> None:
    """count_stale is retain_only's read-only twin: same keep-set rules, no mutation.

    A preview that mutated would delete the very points it exists to warn
    about, so every case here also re-asserts the collection is untouched.
    """
    assert await store.count_stale(COLLECTION, set()) == 0
    await seed(store)

    # Two of the four seeded points sit outside the live set.
    assert await store.count_stale(COLLECTION, {"fact-north", "fact-south"}) == 2
    assert await store.count(COLLECTION) == 4
    assert len(await store.search(COLLECTION, unit(1.0, 0.0), limit=10)) == 4
    # Counting again reports the same drop set — idempotent, unlike the write.
    assert await store.count_stale(COLLECTION, {"fact-north", "fact-south"}) == 2
    # An empty live set counts the whole collection as stale (the contract's
    # "empty means empty the collection" rule, mirrored from retain_only).
    assert await store.count_stale(COLLECTION, set()) == 4
    # Keep ids the store never held contribute nothing.
    assert await store.count_stale(COLLECTION, {"fact-north", "ghost"}) == 3
    # A fully-live index previews zero.
    assert await store.count_stale(
        COLLECTION, {"fact-north", "fact-northeast", "fact-east", "fact-south"}
    ) == 0


async def test_qdrant_count_stale_scrolls_without_deleting(tmp_path: Path) -> None:
    """The Qdrant preview is the retain_only enumeration minus the delete.

    qdrant-client is not installed in this venv, so the client is a stub in
    the shape the race test above uses. What this pins is the protocol: the
    keep set is compared against *encoded* ids, the scroll paginates to
    exhaustion, and a read-only preview never reaches ``delete``.
    """
    from paa.storage.vector.qdrant_backend import _encode_id

    live = ["live-a", "live-b"]
    stale = ["stale-a", "stale-b"]
    encoded = [_encode_id(point_id) for point_id in live + stale]
    pages = [encoded[i : i + 2] for i in range(0, len(encoded), 2)]

    class _ScrollingClient:
        def __init__(self) -> None:
            self.scroll_calls = 0
            self.deleted: list[Any] = []

        def collection_exists(self, name: str) -> bool:
            return True

        def get_collection(self, name: str) -> Any:
            return SimpleNamespace(
                config=SimpleNamespace(
                    params=SimpleNamespace(vectors=SimpleNamespace(size=DIM))
                )
            )

        def scroll(self, **kwargs: Any) -> Any:
            self.scroll_calls += 1
            page = pages.pop(0)
            offset = object() if pages else None
            return [SimpleNamespace(id=point_id) for point_id in page], offset

        def delete(self, **kwargs: Any) -> None:
            self.deleted.append(kwargs)

        def close(self) -> None:
            pass

    client = _ScrollingClient()
    store = QdrantVectorStore(path=tmp_path / "qd")
    store._client = client
    store._models = SimpleNamespace()

    assert await store.count_stale(COLLECTION, live) == 2
    assert client.scroll_calls == 2  # pagination ran to exhaustion
    assert client.deleted == []  # read-only: the preview never deletes


async def test_count_tracks_writes(store: VectorStore) -> None:
    assert await store.count(COLLECTION) == 0
    await seed(store)
    assert await store.count(COLLECTION) == 4
    await store.upsert(COLLECTION, [VectorPoint(id="fact-north", vector=unit(1.0))])
    assert await store.count(COLLECTION) == 4


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


async def test_data_survives_a_reopen(open_store: StoreOpener) -> None:
    store = await open_store()
    await store.ensure_collection(COLLECTION, DIM)
    await seed(store)
    await store.delete(COLLECTION, ["fact-south"])

    reopened = await open_store()

    assert await reopened.collection_exists(COLLECTION) is True
    assert await reopened.count(COLLECTION) == 3

    hits = await reopened.search(COLLECTION, unit(1.0, 0.0), limit=10)
    assert ids_of(hits) == ["fact-north", "fact-northeast", "fact-east"]
    assert hits[0].payload == {
        "entity_id": "e1",
        "memory_scope": "global",
        "predicate": "owns",
    }
    # Filters must still work against payloads that came off disk.
    filtered = await reopened.search(
        COLLECTION, unit(1.0, 0.0), limit=10, filters={"entity_id": "e1"}
    )
    assert set(ids_of(filtered)) == {"fact-north", "fact-northeast"}


async def test_empty_collection_survives_a_reopen(open_store: StoreOpener) -> None:
    store = await open_store()
    await store.ensure_collection(COLLECTION, DIM)

    reopened = await open_store()
    assert await reopened.count(COLLECTION) == 0
    await reopened.upsert(COLLECTION, [VectorPoint(id="late", vector=unit(1.0))])
    assert await reopened.count(COLLECTION) == 1


async def test_close_is_idempotent(open_store: StoreOpener) -> None:
    store = await open_store()
    await store.ensure_collection(COLLECTION, DIM)
    await store.close()
    await store.close()
    with pytest.raises(StorageError):
        await store.count(COLLECTION)
    with pytest.raises(StorageError):
        await store.count_stale(COLLECTION, set())


# ---------------------------------------------------------------------------
# Cross-backend agreement
# ---------------------------------------------------------------------------


FILTER_CASES: list[dict[str, Any]] = [
    {},
    {"entity_id": "e1"},
    {"entity_id": "e2"},
    {"entity_id": ["e1", "e2"]},
    {"entity_id": ["e1", "missing"]},
    {"entity_id": []},
    {"memory_scope": ["global", "session-b"]},
    {"entity_id": "e1", "predicate": "owns"},
    {"entity_id": "e1", "predicate": "reads"},
    {"never_set": "x"},
]


@pytest.mark.requires_vector
@pytest.mark.skipif(not HAS_QDRANT, reason="qdrant-client is not installed")
async def test_backends_agree_row_for_row(tmp_path: Path) -> None:
    """Run both engines over identical data and diff the answers.

    The parametrised suite proves each backend satisfies the contract
    separately. This proves they satisfy it *the same way* — which is the claim
    an integrator actually relies on when ``backend_vector='auto'`` silently
    picks one.
    """
    numpy_store = NumpyVectorStore(tmp_path / "np")
    qdrant_store = QdrantVectorStore(path=tmp_path / "qd")

    try:
        for engine in (numpy_store, qdrant_store):
            await engine.ensure_collection(COLLECTION, DIM)
            await seed(engine)

        query = unit(1.0, 0.2)

        for filters in FILTER_CASES:
            left = await numpy_store.search(
                COLLECTION, query, limit=10, filters=filters or None
            )
            right = await qdrant_store.search(
                COLLECTION, query, limit=10, filters=filters or None
            )
            assert ids_of(left) == ids_of(right), f"ordering diverged for {filters!r}"
            assert [h.payload for h in left] == [h.payload for h in right]
            for a, b in zip(left, right, strict=True):
                assert a.score == pytest.approx(b.score, abs=1e-5), f"score diverged for {a.id}"

        for threshold in (-1.0, 0.0, 0.5, 0.95, 1.0):
            left = await numpy_store.search(COLLECTION, query, limit=10, score_threshold=threshold)
            right = await qdrant_store.search(
                COLLECTION, query, limit=10, score_threshold=threshold
            )
            assert ids_of(left) == ids_of(right), f"threshold {threshold} diverged"

        for limit in (1, 2, 4, 10):
            left = await numpy_store.search(COLLECTION, query, limit=limit)
            right = await qdrant_store.search(COLLECTION, query, limit=limit)
            assert ids_of(left) == ids_of(right), f"limit {limit} diverged"

        assert await numpy_store.delete(COLLECTION, ["fact-east", "ghost"]) == await (
            qdrant_store.delete(COLLECTION, ["fact-east", "ghost"])
        )
        assert await numpy_store.count(COLLECTION) == await qdrant_store.count(COLLECTION)
    finally:
        await numpy_store.close()
        await qdrant_store.close()


# ---------------------------------------------------------------------------
# Collection specs
# ---------------------------------------------------------------------------


def test_rfc_collection_specs_match_the_rfc() -> None:
    """RFC §3.2 pins these numbers; drift here is a spec violation, not a tweak."""
    assert ACTIVE_FACTS.name == "active_facts"
    assert ACTIVE_FACTS.dimensions == 384
    assert ACTIVE_FACTS.distance == "cosine"
    assert ACTIVE_FACTS.hnsw_m == 16
    assert ACTIVE_FACTS.hnsw_ef_construct == 100

    assert ABSOLUTE_FACTS_INDEX.name == "absolute_facts_index"
    assert ABSOLUTE_FACTS_INDEX.dimensions == 384
    assert ABSOLUTE_FACTS_INDEX.distance == "cosine"
    assert ABSOLUTE_FACTS_INDEX.hnsw_m == 8
    assert ABSOLUTE_FACTS_INDEX.hnsw_ef_construct == 128

    for spec in RFC_COLLECTIONS:
        assert spec.keyword_payload_fields, "every collection needs indexable keywords"


def test_collection_width_matches_the_configured_embedder() -> None:
    """A 384-dim collection and a 768-dim encoder is a silent-corruption bug."""
    assert ModelSettings().embedding_dimensions == ACTIVE_FACTS.dimensions


def test_the_width_check_names_the_collections_an_embedder_cannot_feed() -> None:
    """The boot-time half of the 384-vs-settings equation refuses loudly.

    The RFC collection specs hard-code ``dimensions=384`` while the embedder
    width is a configurable setting; :func:`check_rfc_collection_width` is
    what compares the two halves, at wiring time. A 768-wide embedder is
    refused with the offending collections named — instead of booting and
    then failing every upsert, swallowed per batch, with recall silently
    empty and the misconfiguration never surfaced where it is actionable.
    """
    # the shipped default feeds every RFC collection
    check_rfc_collection_width(ACTIVE_FACTS.dimensions)

    with pytest.raises(StorageError) as excinfo:
        check_rfc_collection_width(768)
    assert excinfo.value.details["embedder_dimensions"] == 768
    assert excinfo.value.details["mismatched_collections"] == [
        spec.name for spec in RFC_COLLECTIONS
    ]


def test_get_embedder_refuses_a_width_the_rfc_collections_cannot_take() -> None:
    """The wiring check runs before any encoder is chosen or loaded."""
    with pytest.raises(StorageError, match="does not match the RFC collection specs"):
        get_embedder(ModelSettings(embedding_dimensions=768))


@pytest.mark.requires_vector
@pytest.mark.skipif(not HAS_QDRANT, reason="qdrant-client is not installed")
async def test_qdrant_applies_the_specified_hnsw_parameters(tmp_path: Path) -> None:
    """Read the parameters back out of Qdrant rather than trusting the call.

    The assertion is on the *per-vector* hnsw config, not the collection-level
    one: ``QdrantLocal`` discards the latter and always reports its own defaults
    (m=16, ef_construct=100). The backend sets both, so this is the field that
    proves the RFC's numbers actually landed in embedded mode.
    """
    store = QdrantVectorStore(path=tmp_path / "qd")
    try:
        await store.ensure_rfc_collections()
        # Reaching into the private client on purpose: the assertion is about
        # what Qdrant actually stored, not what our wrapper believes.
        client = store._client
        for spec in RFC_COLLECTIONS:
            params = client.get_collection(spec.name).config.params.vectors
            assert params.size == spec.dimensions
            assert params.distance.lower() == "cosine"
            assert params.hnsw_config is not None, f"{spec.name} lost its hnsw config"
            assert params.hnsw_config.m == spec.hnsw_m
            assert params.hnsw_config.ef_construct == spec.hnsw_ef_construct
    finally:
        await store.close()


async def test_numpy_autoflush_off_defers_writes_until_flush(tmp_path: Path) -> None:
    """The documented escape hatch for callers doing many small writes."""
    root = tmp_path / "np"
    store = NumpyVectorStore(root, autoflush=False)
    await store.ensure_collection(COLLECTION, DIM)
    await store.upsert(COLLECTION, [VectorPoint(id="deferred", vector=unit(1.0))])

    # ensure_collection always persists, so the files exist but are still empty.
    cold = NumpyVectorStore(root)
    assert await cold.count(COLLECTION) == 0

    await store.flush()

    warm = NumpyVectorStore(root)
    assert await warm.count(COLLECTION) == 1
    await store.close()


async def test_numpy_close_flushes_pending_writes(tmp_path: Path) -> None:
    root = tmp_path / "np"
    store = NumpyVectorStore(root, autoflush=False)
    await store.ensure_collection(COLLECTION, DIM)
    await store.upsert(COLLECTION, [VectorPoint(id="pending", vector=unit(1.0))])
    await store.close()

    assert await NumpyVectorStore(root).count(COLLECTION) == 1


async def test_numpy_close_does_not_raise_when_the_flush_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shutdown is best-effort by design; a flush failure must not raise out of close().

    The ABC's close contract says the runtime's shutdown path "must not raise
    while unwinding" — a failure here would either raise fresh out of a clean
    ``async with`` exit or replace the exception already in flight during
    error unwinding, masking the real failure. The flush failure is logged
    instead. Normal ``flush()`` and ``upsert`` still raise.
    """
    import structlog.testing

    root = tmp_path / "np"
    store = NumpyVectorStore(root, autoflush=False)
    await store.ensure_collection(COLLECTION, DIM)
    await store.upsert(COLLECTION, [VectorPoint(id="pending", vector=unit(1.0))])

    def broken_flush_all(collections: object) -> None:
        raise StorageError("disk gone", substrate="numpy")

    monkeypatch.setattr(store, "_flush_all", broken_flush_all)

    with structlog.testing.capture_logs() as captured:
        await store.close()  # must not raise

    assert [
        e for e in captured if e.get("event") == "vector.numpy_close_flush_failed"
    ], "the flush failure was swallowed silently instead of logged"
    # Idempotent: a second close is a no-op, still without raising.
    await store.close()


def test_as_unit_vector_survives_a_float32_overflowing_norm() -> None:
    """Components finite in float32 must not become an all-zero 'unit' vector.

    ``[3e38, 3e38]`` is finite in float32, but its float32 norm accumulates to
    ``inf`` and ``array / inf`` is ``[0, 0]`` — a 'unit' vector that scores
    0.0 against everything, the exact silently-wrong answer the zero-norm
    refusal exists to prevent. The norm is accumulated in float64, where the
    squares of every finite float32 fit, so the vector normalises correctly.
    """
    from paa.storage.vector.store import as_unit_vector

    overflowing = np.asarray([3e38, 3e38], dtype=np.float32)
    unit = as_unit_vector(overflowing, 2, substrate="numpy", context="test")

    assert np.isfinite(unit).all()
    assert np.allclose(unit, [0.70710678, 0.70710678], rtol=1e-5)
    assert abs(float(np.linalg.norm(unit.astype(np.float64))) - 1.0) < 1e-5


def test_as_unit_vector_still_refuses_an_underflowing_zero_norm() -> None:
    """The underflow twin keeps its refusal: the guard is not loosened."""
    from paa.storage.vector.store import as_unit_vector

    with pytest.raises(StorageError, match="zero vector"):
        as_unit_vector([0.0, 0.0], 2, substrate="numpy", context="test")


async def test_numpy_detects_a_corrupt_sidecar(tmp_path: Path) -> None:
    """A truncated write must surface as an error, not as silently missing rows."""
    import json

    root = tmp_path / "np"
    store = NumpyVectorStore(root)
    await store.ensure_collection(COLLECTION, DIM)
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(id="a", vector=unit(1.0)),
            VectorPoint(id="b", vector=unit(0.0, 1.0)),
        ],
    )
    await store.close()

    sidecar = root / f"{COLLECTION}.json"
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    meta["points"] = meta["points"][:1]  # matrix now has one row too many
    sidecar.write_text(json.dumps(meta), encoding="utf-8")

    with pytest.raises(StorageError, match="corrupt"):
        await NumpyVectorStore(root).count(COLLECTION)


@pytest.mark.parametrize(
    "corrupt",
    [
        pytest.param(lambda meta: meta.pop("dimensions"), id="width-key-is-gone"),
        pytest.param(
            lambda meta: meta.__setitem__("dimensions", "eight"), id="width-is-not-a-number"
        ),
        pytest.param(
            lambda meta: meta.__setitem__("dimensions", 5), id="width-does-not-divide-the-matrix"
        ),
        pytest.param(
            lambda meta: meta.__setitem__("points", [{"no_id_here": 1}]), id="point-has-no-id"
        ),
    ],
)
async def test_numpy_reports_a_corrupt_sidecar_as_a_storage_error(
    tmp_path: Path, corrupt: Callable[[dict[str, Any]], None]
) -> None:
    """A corrupt sidecar is a substrate failure, so it must arrive as one.

    The loader converts *read* failures into a :class:`StorageError`, and the
    module's convention is that a substrate failure is a ``StorageError``.
    A corrupt *content* used to escape as a bare ``KeyError`` (``'dimensions'``)
    or ``ValueError`` (``cannot reshape array of size 4 into shape (8)``), and
    a caller that catches ``StorageError`` — the one exception type this
    backend documents — would not have caught it.
    """
    import json

    root = tmp_path / "np"
    store = NumpyVectorStore(root)
    await store.ensure_collection(COLLECTION, DIM)
    await store.upsert(
        COLLECTION,
        [
            VectorPoint(id="a", vector=unit(1.0)),
            VectorPoint(id="b", vector=unit(0.0, 1.0)),
        ],
    )
    await store.close()

    sidecar = root / f"{COLLECTION}.json"
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    corrupt(meta)
    sidecar.write_text(json.dumps(meta), encoding="utf-8")

    # pytest.raises would not have caught a KeyError or a ValueError at all,
    # so reaching the assertions below *is* the proof of the error type.
    with pytest.raises(StorageError) as excinfo:
        await NumpyVectorStore(root).count(COLLECTION)
    assert excinfo.value.substrate == "numpy"
    assert not isinstance(excinfo.value, (KeyError, ValueError))


async def test_numpy_sidecar_records_the_hnsw_parameters(tmp_path: Path) -> None:
    """Recorded but unused, so a later migration can rebuild the real index."""
    import json

    store = NumpyVectorStore(tmp_path / "np")
    try:
        await store.ensure_rfc_collections()
    finally:
        await store.close()

    sidecar = json.loads(
        (tmp_path / "np" / f"{ABSOLUTE_FACTS_INDEX.name}.json").read_text(encoding="utf-8")
    )
    assert sidecar["dimensions"] == 384
    assert sidecar["hnsw_m"] == 8
    assert sidecar["hnsw_ef_construct"] == 128
    assert sidecar["distance"] == "cosine"


# ---------------------------------------------------------------------------
# HashEmbedder
# ---------------------------------------------------------------------------


async def test_hash_embedder_shape_and_dtype() -> None:
    embedder = HashEmbedder(384)
    matrix = await embedder.embed(["alpha beta", "gamma", ""])

    assert matrix.shape == (3, 384)
    assert matrix.dtype == np.float32
    assert embedder.dimensions == 384


async def test_hash_embedder_is_deterministic() -> None:
    """Across instances, and — critically — across processes: no PYTHONHASHSEED."""
    texts = ["the deploy pipeline is owned by devansh", "unrelated", ""]
    first = await HashEmbedder(384).embed(texts)
    second = await HashEmbedder(384).embed(texts)

    np.testing.assert_array_equal(first, second)


async def test_hash_embedder_produces_unit_vectors() -> None:
    embedder = HashEmbedder(64)
    matrix = await embedder.embed(
        [
            "a normal sentence",
            "repeated repeated repeated repeated",
            "",  # no tokens at all
            "!!! ??? ...",  # punctuation only
            "x",
        ]
    )
    norms = np.linalg.norm(matrix, axis=1)
    np.testing.assert_allclose(norms, np.ones(len(norms)), atol=1e-5)


async def test_hash_embedder_scores_identical_text_at_one() -> None:
    embedder = HashEmbedder(384)
    vector = await embedder.embed_one("the ledger is the only source of truth")
    assert cosine_similarity(vector, vector) == pytest.approx(1.0, abs=1e-6)

    again = await embedder.embed_one("the ledger is the only source of truth")
    assert cosine_similarity(vector, again) == pytest.approx(1.0, abs=1e-6)


async def test_hash_embedder_ranks_related_above_unrelated() -> None:
    """Lexical overlap only — which is precisely the documented limitation."""
    embedder = HashEmbedder(384)
    anchor = await embedder.embed_one("the deploy pipeline runs nightly on the build server")
    related = await embedder.embed_one("the deploy pipeline runs on the build server")
    unrelated = await embedder.embed_one("photosynthesis converts light into chemical energy")

    assert cosine_similarity(anchor, related) > 0.8
    assert cosine_similarity(anchor, unrelated) < 0.2
    assert cosine_similarity(anchor, related) > cosine_similarity(anchor, unrelated)


async def test_hash_embedder_has_no_semantics() -> None:
    """Pinning the known weakness so nobody mistakes it for a real encoder."""
    embedder = HashEmbedder(384)
    a = await embedder.embed_one("car")
    b = await embedder.embed_one("automobile")
    assert abs(cosine_similarity(a, b)) < 0.5


async def test_hash_embedder_empty_batch() -> None:
    matrix = await HashEmbedder(32).embed([])
    assert matrix.shape == (0, 32)


async def test_hash_embedder_large_batch_uses_a_thread() -> None:
    """The >64 branch hands off to asyncio.to_thread; assert it still works."""
    texts = [f"document number {i} about topic {i % 7}" for i in range(200)]
    matrix = await HashEmbedder(128).embed(texts)
    assert matrix.shape == (200, 128)
    np.testing.assert_allclose(np.linalg.norm(matrix, axis=1), 1.0, atol=1e-5)


def test_hash_embedder_rejects_a_useless_width() -> None:
    with pytest.raises(ValueError, match="at least 8"):
        HashEmbedder(4)


async def test_hash_embeddings_round_trip_through_a_store(tmp_path: Path) -> None:
    """The encoder and the store agree on width and orientation end to end."""
    embedder = HashEmbedder(ACTIVE_FACTS.dimensions)
    store = NumpyVectorStore(tmp_path / "np")
    try:
        await store.ensure_spec(ACTIVE_FACTS)
        documents = {
            "f1": "the nightly deploy pipeline is owned by the platform team",
            "f2": "invoices are reconciled every friday afternoon",
            "f3": "the deploy pipeline runs after the nightly build",
        }
        vectors = await embedder.embed(list(documents.values()))
        await store.upsert(
            ACTIVE_FACTS.name,
            [
                VectorPoint(id=key, vector=vectors[row], payload={"entity_id": "e1"})
                for row, key in enumerate(documents)
            ],
        )

        query = await embedder.embed_one("who owns the nightly deploy pipeline")
        hits = await store.search(ACTIVE_FACTS.name, query, limit=3)

        assert hits[0].id in {"f1", "f3"}
        assert ids_of(hits)[-1] == "f2"
    finally:
        await store.close()


def test_the_real_encoder_reports_a_width_mismatch_as_a_storage_error(
    monkeypatch: Any,
) -> None:
    """The reshape sits inside the guarded region, not after it.

    The load-time width guard in ``_load`` is skipped when a model reports
    no sentence-embedding dimension (or lies about one), so an unexpected
    encoder output shape used to escape the reshape as a bare ``ValueError``
    — which sails past every ``except StorageError`` handler between the
    encoder and the ledger. The reshape now raises the same ``StorageError``
    the load guard raises. A stub model keeps the test free of
    sentence-transformers.
    """
    from paa.storage.vector import SentenceTransformerEmbedder

    class _StubModel:
        def encode(self, texts: list[str], **kwargs: Any) -> Any:
            # A 6-wide output for a 384-wide request: the shape no load-time
            # guard caught.
            return np.zeros((len(texts), 6), dtype=np.float32)

    embedder = SentenceTransformerEmbedder("stub-model", 384)
    monkeypatch.setattr(embedder, "_load", lambda: _StubModel())

    with pytest.raises(StorageError, match="width does not match") as excinfo:
        embedder._encode(["one", "two"])
    assert excinfo.value.substrate == "embeddings"
    assert excinfo.value.details["configured_dimensions"] == 384


# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def test_get_embedder_falls_back_to_hash_when_transformers_absent() -> None:
    if HAS_SENTENCE_TRANSFORMERS:
        pytest.skip("sentence-transformers is installed; the real encoder is selected")

    embedder = get_embedder(ModelSettings())
    assert isinstance(embedder, HashEmbedder)
    assert embedder.dimensions == 384
    assert "hash-embedder" in embedder.model_name


def test_get_embedder_raises_when_fallback_is_disabled() -> None:
    if HAS_SENTENCE_TRANSFORMERS:
        pytest.skip("sentence-transformers is installed; there is nothing to fall back from")

    with pytest.raises(StorageError) as excinfo:
        get_embedder(ModelSettings(allow_hash_embedder_fallback=False))
    assert excinfo.value.substrate == "embeddings"


def test_get_embedder_accepts_full_settings(tmp_path: Path) -> None:
    embedder = get_embedder(Settings(home=tmp_path))
    assert embedder.dimensions == 384


def test_get_vector_store_honours_an_explicit_numpy_backend(tmp_path: Path) -> None:
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "numpy"
    store = get_vector_store(settings)
    assert isinstance(store, NumpyVectorStore)
    # Sibling of qdrant_path, never inside it — the two engines never share a dir.
    assert store.path == settings.storage.qdrant_path.with_name("vectors")


def test_get_vector_store_auto_prefers_qdrant_when_available(tmp_path: Path) -> None:
    store = get_vector_store(Settings(home=tmp_path))
    expected = QdrantVectorStore if HAS_QDRANT else NumpyVectorStore
    assert isinstance(store, expected)


def test_get_vector_store_qdrant_server_requires_a_url(tmp_path: Path) -> None:
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "qdrant_server"
    with pytest.raises(StorageError) as excinfo:
        get_vector_store(settings)
    assert excinfo.value.substrate == "qdrant"


def test_get_vector_store_accepts_storage_settings_alone(tmp_path: Path) -> None:
    storage = StorageSettings(backend_vector="numpy", qdrant_path=tmp_path / "state" / "qdrant")
    assert isinstance(get_vector_store(storage), NumpyVectorStore)


def test_get_vector_store_qdrant_local_uses_the_embedded_path(tmp_path: Path) -> None:
    """``qdrant_local`` is the embedded engine, and it reads ``qdrant_path``.

    The two Qdrant modes differ in *where* the index lives, and the mistake
    that matters is silently running embedded when the operator asked for a
    server (or the reverse) — so the location is asserted, not just the type.
    """
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "qdrant_local"
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is True
    assert store.location == str(settings.storage.qdrant_path)


def test_get_vector_store_qdrant_server_uses_the_configured_url(tmp_path: Path) -> None:
    """``qdrant_server`` is the remote engine, and it reads ``qdrant_url``."""
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "qdrant_server"
    settings.storage.qdrant_url = "http://qdrant.internal:6333"
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is False
    assert store.location == "http://qdrant.internal:6333"


@pytest.mark.requires_vector
@pytest.mark.skipif(not HAS_QDRANT, reason="qdrant-client is not installed")
def test_get_vector_store_auto_prefers_the_server_when_a_url_is_set(tmp_path: Path) -> None:
    """``auto`` picks the server when one is configured, not the embedded one.

    The embedded engine takes an exclusive lock on its directory, so an
    ``auto`` that ignored ``qdrant_url`` would quietly serialise the
    deployment onto the laptop instead of the server it was pointed at.
    """
    settings = Settings(home=tmp_path)
    settings.storage.qdrant_url = "http://qdrant.internal:6333"
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is False
    assert store.location == "http://qdrant.internal:6333"


def test_get_vector_store_auto_prefers_the_server_when_the_extra_is_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same claim, without needing the ``vector`` extra installed.

    ``auto`` asks whether Qdrant is importable and then decides *where* it
    runs. The availability probe is stubbed so the policy is pinned on every
    machine — the store is constructed but never opened, so no client is
    needed and nothing is contacted.
    """
    monkeypatch.setattr("paa.storage.vector.qdrant_available", lambda: True)
    settings = Settings(home=tmp_path)
    settings.storage.qdrant_url = "http://qdrant.internal:6333"
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is False
    assert store.location == "http://qdrant.internal:6333"


def test_get_vector_store_auto_prefers_the_embedded_engine_without_a_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other half of ``auto``: no URL means the local, embedded engine."""
    monkeypatch.setattr("paa.storage.vector.qdrant_available", lambda: True)
    settings = Settings(home=tmp_path)
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is True
    assert store.location == str(settings.storage.qdrant_path)


@pytest.mark.requires_vector
@pytest.mark.skipif(not HAS_QDRANT, reason="qdrant-client is not installed")
def test_qdrant_store_requires_exactly_one_location() -> None:
    with pytest.raises(StorageError):
        QdrantVectorStore()
    with pytest.raises(StorageError):
        QdrantVectorStore(path="/tmp/x", url="http://localhost:6333")


@pytest.mark.requires_embeddings
@pytest.mark.skipif(
    not HAS_SENTENCE_TRANSFORMERS, reason="sentence-transformers is not installed"
)
def test_get_embedder_selects_the_real_encoder_when_installed() -> None:
    """A5b (ADR-0042): with the extra installed, get_embedder returns the
    real SentenceTransformerEmbedder, not the hash fallback.

    Must fail on a base image (no extra): get_embedder returns
    HashEmbedder there. The import is function-local so a minimal install
    (extra absent) never imports sentence-transformers at module scope —
    the skip above is what keeps this test collection-safe there.
    """
    from paa.storage.vector import SentenceTransformerEmbedder

    embedder = get_embedder(ModelSettings())
    assert isinstance(embedder, SentenceTransformerEmbedder)
    assert embedder.dimensions == 384


# ---------------------------------------------------------------------------
# Config wiring (issue #94): api_key and timeout reach the store from settings
# ---------------------------------------------------------------------------


def _server_settings(tmp_path: Path) -> Settings:
    """Settings pointed at a Qdrant server; the store is never opened."""
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "qdrant_server"
    settings.storage.qdrant_url = "http://qdrant.internal:6333"
    return settings


def test_qdrant_server_factory_reads_the_default_api_key_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``PAA_QDRANT_API_KEY`` reaches the server-mode store through config.

    The wiring is what is under test, not the connection: the store is
    constructed and never opened, so no client and no server are needed.
    """
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    store = get_vector_store(_server_settings(tmp_path))

    assert isinstance(store, QdrantVectorStore)
    assert store._api_key == "test-key-not-a-secret"


def test_qdrant_server_factory_reads_the_env_var_it_is_told_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The variable's NAME is a setting, so a deployment can spell it its way."""
    settings = _server_settings(tmp_path)
    settings.storage.qdrant_api_key_env = "PAA_TEST_QDRANT_KEY"
    monkeypatch.setenv("PAA_TEST_QDRANT_KEY", "other-test-key")
    monkeypatch.delenv("PAA_QDRANT_API_KEY", raising=False)
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store._api_key == "other-test-key"


def test_qdrant_server_factory_without_a_key_connects_unauthenticated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absent key is the unauthenticated path, not an error."""
    monkeypatch.delenv("PAA_QDRANT_API_KEY", raising=False)
    store = get_vector_store(_server_settings(tmp_path))

    assert isinstance(store, QdrantVectorStore)
    assert store._api_key is None


def test_qdrant_server_factory_passes_the_configured_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``qdrant_timeout_seconds`` is the client timeout the server gets."""
    settings = _server_settings(tmp_path)
    settings.storage.qdrant_timeout_seconds = 12.5
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store._timeout_seconds == 12.5


def test_qdrant_server_factory_timeout_default_matches_the_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default settings produce the constructor's own default timeout.

    A bare config must be bit-identical to a direct ``QdrantVectorStore(url=...)``
    construction: the setting defaults to the backend default, not to some
    near miss that only differs on the wire.
    """
    store = get_vector_store(_server_settings(tmp_path))

    assert isinstance(store, QdrantVectorStore)
    assert store._timeout_seconds == 30.0


def test_qdrant_auto_path_passes_the_api_key_when_a_server_is_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``auto`` wires the key too — it picks the server, so it must log in."""
    monkeypatch.setattr("paa.storage.vector.qdrant_available", lambda: True)
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    settings = Settings(home=tmp_path)
    settings.storage.qdrant_url = "http://qdrant.internal:6333"
    settings.storage.qdrant_timeout_seconds = 11.0
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is False
    assert store._api_key == "test-key-not-a-secret"
    assert store._timeout_seconds == 11.0


def test_qdrant_local_factory_reads_no_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Embedded mode has no server to authenticate to, so no key is read.

    A configured key with no URL must not leak into the embedded store's
    fields: the secret would sit in an object that never uses it.
    """
    monkeypatch.setattr("paa.storage.vector.qdrant_available", lambda: True)
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    settings = Settings(home=tmp_path)
    settings.storage.backend_vector = "qdrant_local"
    store = get_vector_store(settings)

    assert isinstance(store, QdrantVectorStore)
    assert store.is_embedded is True
    assert store._api_key is None


def test_from_settings_passes_the_api_key_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``from_settings`` is the settings-driven factory: it authenticates."""
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    settings = _server_settings(tmp_path)
    settings.storage.qdrant_timeout_seconds = 9.5
    store = QdrantVectorStore.from_settings(settings)

    assert store.is_embedded is False
    assert store._api_key == "test-key-not-a-secret"
    assert store._timeout_seconds == 9.5


def test_from_settings_embedded_reads_no_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The embedded half of ``from_settings`` never reads the key."""
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    settings = Settings(home=tmp_path)
    store = QdrantVectorStore.from_settings(settings)

    assert store.is_embedded is True
    assert store._api_key is None


def test_qdrant_api_key_falls_back_to_the_cwd_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A key placed in the CWD ``.env`` works, like a provider key does.

    pydantic-settings reads that file for ``PAA_*`` fields only; a value that
    is not a field is silently ignored there, so the resolver falls back to
    ``config.dotenv_value`` — the same route the model layer's keys take. The
    cache is reset around the chdir so other tests never see this file.
    """
    from paa.config import reset_dotenv_cache

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("PAA_QDRANT_API_KEY=dotenv-key-not-a-secret\n")
    monkeypatch.delenv("PAA_QDRANT_API_KEY", raising=False)
    reset_dotenv_cache()
    try:
        store = get_vector_store(_server_settings(tmp_path))
    finally:
        reset_dotenv_cache()

    assert isinstance(store, QdrantVectorStore)
    assert store._api_key == "dotenv-key-not-a-secret"


def test_settings_carry_the_env_name_not_the_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The serialized settings hold the variable's NAME, never its value.

    Config, the ledger and any dump of either must not become a place a
    secret lives — that is the whole point of the env-name indirection.
    """
    monkeypatch.setenv("PAA_QDRANT_API_KEY", "test-key-not-a-secret")
    settings = _server_settings(tmp_path)
    settings.storage.qdrant_api_key_env = "PAA_TEST_QDRANT_KEY"
    settings.storage.qdrant_timeout_seconds = 12.5
    dumped = settings.storage.model_dump_json()

    assert "PAA_TEST_QDRANT_KEY" in dumped  # the NAME is configuration
    assert "test-key-not-a-secret" not in dumped  # the VALUE never is
    assert settings.storage.qdrant_timeout_seconds == 12.5
