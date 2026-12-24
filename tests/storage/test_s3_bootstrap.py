"""The store builds its own bucket — the docker.md promise, end to end.

``docs/deployment/docker.md`` promises a fresh deployment that "the runtime
applies ``schema_postgres.sql`` on first connect and **creates the S3
bucket**". The promise is kept by :meth:`S3BlobStore`'s construction:
``ensure_bucket`` is part of the constructor, the same way the settings
factory (:func:`paa.storage.coldlake.minio_backend._blob_store_from_settings`)
builds it — so a compose deployment's first boot is the constructor running
against a bucket that does not exist yet.

Nothing else in the tree exercises that path against a real server. The
session fixture (:func:`tests.storage.conftest.s3_bucket`) creates the
bucket itself with a raw client **before** the store is ever built, so the
live suite proves the store works *inside* a namespace, and proves nothing
about the namespace's creation. The unit suite cannot fill the gap either:
its stub has a ``create_bucket`` that records a call and a ``head_bucket``
that only refuses, and a stub proving that the constructor sends the right
sequence proves nothing about a server answering it.

So this file builds the store — with ``ensure_bucket=True`` — against a
**never-created** bucket, and then asks the server, with a raw client that
bypassed everything the store does, whether the bucket is there. The
constructor path carries a ``pragma: no cover`` (it needs a live server) and
that is honest about *coverage*; it is not a licence for the only
deployment-boot code path the suites never ran. This file runs it.

The conventions are ``tests/storage/test_s3_live.py``'s, exactly: the
environment names a **server** (``PAA_TEST_S3_ENDPOINT`` or a labelled
``PAA_TEST_S3_<LABEL>_ENDPOINT``), the test makes a bucket of its own, and
with nothing configured the module skips. A run cannot write to a bucket a
deployment is using, whatever the endpoint points at.

What this file is not
---------------------

It does not pin the AWS-only branch of the creation — the
``LocationConstraint`` body a bucket outside ``us-east-1`` needs — because
every server this suite can be pointed at answers ``us-east-1`` semantics
and ignores the field (measured; ADR-0033). That branch stays a unit-suite
concern; this file pins the *end-to-end* promise the deployment actually
makes.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest

from paa.storage.coldlake.minio_backend import S3BlobStore
from tests.storage.conftest import S3Server, drop_bucket_if_present, s3_servers

pytest.importorskip("boto3", reason="needs the s3 extra (paa[s3])")

#: The servers this run is against. Empty means the suite skips.
SERVERS: list[S3Server] = s3_servers()

if not SERVERS:
    pytest.skip(
        "needs a live S3 server: set PAA_TEST_S3_ENDPOINT (and its two "
        "credentials), or a labelled PAA_TEST_S3_<LABEL>_ENDPOINT",
        allow_module_level=True,
    )

pytestmark = pytest.mark.requires_s3


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Parametrise over every server the environment names, indirectly.

    The server arrives as the fixture's parameter, so the test body carries
    no server plumbing and a failing case's id names the implementation it
    ran against — the same discipline ``test_s3_live.py`` applies to its
    session-scoped target. The fixture here is **function**-scoped on
    purpose: the whole point is a bucket whose construction this test
    witnesses, so nothing may be shared with a neighbouring test.
    """
    if "s3_server" in metafunc.fixturenames:
        metafunc.parametrize(
            "s3_server",
            SERVERS,
            ids=[server.title for server in SERVERS],
            indirect=True,
        )


@pytest.fixture
def s3_server(request: pytest.FixtureRequest) -> S3Server:
    """The server this case runs against, via the indirect parametrisation."""
    server: S3Server = request.param
    return server


def _assert_bucket_absent(client: Any, bucket: str) -> None:
    """Fail unless the server answers that the bucket is not there.

    "Never-created" is proved, not assumed from a name with a fresh uuid in
    it: the server is asked directly. The answer is read **structurally** —
    the same shape :func:`tests.storage.conftest.drop_bucket_if_present`
    reads — so the driver is never imported, and both spellings of the
    absence are accepted: the code a body carries (``NoSuchBucket``) and the
    status a bodyless HEAD reports (``404``).
    """
    try:
        client.head_bucket(Bucket=bucket)
    except Exception as exc:
        response = getattr(exc, "response", None)
        error = response.get("Error") if isinstance(response, dict) else None
        metadata = response.get("ResponseMetadata") if isinstance(response, dict) else None
        code = error.get("Code") if isinstance(error, dict) else None
        status = metadata.get("HTTPStatusCode") if isinstance(metadata, dict) else None
        assert code in ("404", "NoSuchBucket") or status == 404, (
            f"the server answered {code or status!r} for a bucket that must "
            "not exist — this test needs a server it is allowed to probe and "
            "create on, and the credentials it was given are being refused"
        )
        return
    raise AssertionError(
        f"the bucket {bucket!r} already exists, so the test would prove "
        "nothing: the bootstrap must start from a never-created bucket"
    )


def test_the_store_creates_a_never_created_bucket(s3_server: S3Server) -> None:
    """``ensure_bucket=True`` against a bucket that is not there, then there.

    The sequence is the deployment's first boot, exactly: a store is built
    against a namespace that does not exist, and the deployment's *first
    write* must find the namespace already made. Each half of that is
    asserted against the server, not against the store — a store that
    claimed success without creating anything would satisfy every assertion
    it makes about itself.
    """
    boto3 = pytest.importorskip("boto3")
    raw = boto3.client(
        "s3",
        endpoint_url=s3_server.endpoint,
        aws_access_key_id=s3_server.access_key,
        aws_secret_access_key=s3_server.secret_key,
        region_name="us-east-1",
    )
    # Hyphens, not underscores — S3's own naming rules forbid underscores
    # and both servers enforce them (tests/storage/conftest.py, ADR-0033).
    bucket = f"{s3_server.bucket_base}-ensure-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    store: S3BlobStore | None = None
    try:
        _assert_bucket_absent(raw, bucket)

        store = S3BlobStore(
            bucket,
            endpoint_url=s3_server.endpoint,
            access_key=s3_server.access_key,
            secret_key=s3_server.secret_key,
            ensure_bucket=True,
        )

        # The bucket is there now — read with the raw client, which bypasses
        # everything the store does, so the answer is the server's and not
        # the store's own bookkeeping. A HEAD that answers is the creation,
        # witnessed.
        raw.head_bucket(Bucket=bucket)

        # And it is usable: the deployment's first write meets a namespace
        # that answers, not a half-made one.
        payload = b"the first write of a fresh deployment"
        ref = store.put(payload)
        assert store.get(ref.sha256) == payload
    finally:
        if store is not None:
            store.close()
        # Whoever built a client closes it; whoever made a bucket drops it.
        drop_bucket_if_present(raw, bucket)
        raw.close()
