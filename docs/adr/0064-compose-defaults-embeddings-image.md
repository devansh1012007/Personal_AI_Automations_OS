# ADR-0064: The compose default builds the embeddings image; the base stays torch-free

## Status

Accepted (2026-12-25, issue #58). This record supersedes the
**compose-default clause** of [ADR-0042](0042-embeddings-derived-image.md)
— "the embed image … is never deployed by default (plan §K)" and the same
stance in `Dockerfile.embed`'s old header — and nothing else: ADR-0042's
substance (the base image stays torch-free, the derived image installs
online with retries, the tag pin) stands unchanged and is re-asserted below.
The base image's `Dockerfile`, `pyproject.toml`, `uv.lock` and both workflow
files are untouched by this decision.

## Context

Issue #58 asked for the default Docker experience to work out of the box:
a fresh `docker compose up -d --build` should run a container where `paa
chat`'s TUI launches and embeddings are real — no `embeddings.hash_fallback_active`
warning, no manual extra installs. Until now the compose `paa` service built
the **base** image, so every default deployment booted on the hash-embedder
fallback: functional, lexical-only recall, and a loud warning on every boot
that a first-time operator had to go read an ADR to silence.

The TUI half was already true at HEAD: the base wheelhouse groups include
`tui` (`Dockerfile:65`, commit ecfa3b29) — what was missing was any test
pinning it, and the Rich-mangled refusal message (fixed in the same change
set as this ADR). The embeddings half had three hard boundaries:

1. **The base `Dockerfile` cannot carry the embeddings extra.** CI's
   `embed-image` job builds the base image directly (`docker build -f
   Dockerfile .`) and asserts `import sentence_transformers` **fails** in
   it and the hash-fallback marker is present; the workflow files are
   frozen (no-edit hotspot). Adding torch to the base would turn CI red.
2. **Both compose services cannot move to the embed tag.** The same CI job
   and the release workflow grep the compose file for exactly `    image:
   paa/runtime:4.2`; `paa-init`'s pin is the line that satisfies both
   greps, so it must stay on the base tag.
3. **The lazy weights.** The real embedder downloads ~90 MB of model
   weights on the first `embed()` call
   (`src/paa/storage/vector/embeddings.py:176-216`); an unprewarmed image
   fails loudly on an offline first run — exactly the "first-run silently
   degrades/fails" the issue asked to prevent.

## Decision

**The compose `paa` service builds the derived embeddings image** —
`build: {dockerfile: Dockerfile.embed}` with `image: paa/runtime:embed`
(`docker-compose.yml:104-117`). The `paa-init` service stays exactly as it
was: it builds the base `Dockerfile` under `paa/runtime:4.2`
(`docker-compose.yml:78-82`), which remains the tag `Dockerfile.embed`
FROMs (`Dockerfile.embed:63`) and the line the workflows grep for. The
default deployment therefore serves real embeddings — and the TUI, which the
base image already carries — with no operator action.

**`Dockerfile.embed` prewarms the model weights at build time.** A RUN
after `USER paa` downloads the settings-default model
(`ModelSettings.embedding_model`, `src/paa/config.py:820`) with the full
retry convention (outer loop, pip-style budget inherited), then re-instantiates
it under `HF_HUB_OFFLINE=1` in the same retried unit — a truncated download
is a failed attempt, not a shipped image — so the weights land in
`/home/paa/.cache/huggingface` and an offline first embed works. The model
id is deliberately not pinned to a revision hash: the runtime resolves the
id against the repo's moving default revision, so a pinned revision here
would prewarm a model the runtime would re-download anyway.

**The base image stays torch-free** — ADR-0042's contract, re-asserted by
the unchanged CI job: anyone `docker run`-ing `paa/runtime:4.2` directly
still boots on the hash-embedder fallback with its warning, and the base
wheelhouse stays lean. `tui` stays in the base wheelhouse groups (it is
small, and the base image is also the `paa-init`/stand-alone surface).

### Alternatives rejected

* **Install `embeddings` in the base `Dockerfile`.** Breaks the frozen
  CI contract (`embed-image` job) and adds ~2 GB to every base build,
  including builds that never embed. ADR-0042 already rejected the
  wheelhouse variant of this for the same cost reason.
* **Move both compose services to the embed tag.** Breaks the
  `grep` pins in ci.yml's embed-image job and deploy.yml's release job
  (both frozen), and builds the ~2 GB image twice for no gain.
* **Wire `await embedder.warm()` into boot.** Touches `src/paa/runtime.py`
  (a single-writer hotspot), moves the ~90 MB download onto every boot of
  every deployment — including laptop-shaped ones — and turns an offline
  boot into a failure path. The build-time RUN costs once, at build time,
  where the retry convention already lives.
* **Pin the prewarm to a revision hash.** Deterministic but self-defeating:
  the runtime resolves the *default* revision, so a stale pin means the
  prewarmed cache is skipped and the download happens anyway.

## Consequences

* **The default cold build grows by ~2 GB** (torch, the same download CI's
  embed job already budgets 45 minutes for) plus ~90 MB of prewarmed
  weights. That is the cost of "real embeddings by default"; the lean base
  remains available to anyone who builds it directly.
* **Build order is load-bearing.** `Dockerfile.embed` FROMs the local base
  tag that `paa-init`'s build produces, so a single-service cold
  `docker compose build paa` has nothing to FROM (BuildKit would try to
  pull it) — the whole stack must be built (`docker compose build`, or
  `up -d --build`, whose definition order puts `paa-init` first). This is
  documented in the compose file and `docs/deployment/docker.md`, and
  pinned by `tests/deployment/test_compose_config.py` (declaration order)
  and the FROM-coupling assertion.
* **Two test locks moved deliberately** (they were locks on the old
  arrangement, not on truth): `tests/deployment/test_version_axes.py` now
  pins exactly one numeric base pin + one embed pin, and
  `tests/deployment/test_compose_config.py` pins paa-init=base / paa=embed
  with the FROM coupling replacing the old identity assertion. A new
  static lock pins the base wheelhouse's `tui` inclusion (fail-first for
  the TUI default) and the embeddings exclusion.
* **Stale prose in frozen files.** ci.yml's embed-image job comment ("the
  embed image … must not appear in docker-compose.yml") is now factually
  superseded but uneditable (workflow files are a no-touch hotspot); this
  ADR is the record that supersedes it. The enforcing assertions in that
  job are all green under this decision.
* **Rollback.** Revert the `paa` service's two build/image lines, the two
  moved test locks, the prewarm RUN, and this ADR; everything else never
  moved.

## References

Issue #58; ADR-0042 (superseded on the compose-default axis only);
ADR-0030 (the digest-pin rule — not applicable, the derived image is a
local build on a tag); `docs/deployment/docker.md` (*Memory embeddings*
and *The container images*); `tests/deployment/test_dockerfile.py`,
`test_version_axes.py`, `test_compose_config.py`,
`test_dockerfile_embed.py`.
