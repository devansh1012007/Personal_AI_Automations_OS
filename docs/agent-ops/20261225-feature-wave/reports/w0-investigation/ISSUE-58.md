# W0-58 — Issue #58 investigation: Docker defaults (TUI + real embeddings)

**Task:** W0-58 (read-only investigation) · **Repo:** `/home/z/my-project/work/PAA` @ HEAD (merge f06d8a7f, 2026-12-25) · **Issue file:** `issues/58.md` in this wave folder
**Mode:** read-only — no files, branches or PRs touched. Every claim below is file:line-verified against the clone.

---

## 1. Summary verdict

**The safe path is a compose-side default change; the base `Dockerfile` must stay untouched.** Specifically:

1. **TUI is already installed by default** — the base image's wheelhouse groups include `tui` (`Dockerfile:65`, commit `ecfa3b29` "fix(docker): include tui extra in runtime image", 2026-12-19 — the same day the issue was filed). Sub-request #1 of the issue is **already satisfied at HEAD**; the issue's "observed today" note describes an older image or a bare host install. What remains is a **fail-first test pinning it** (no test pins the groups tuple today) and the message fix.
2. **Real embeddings by default** must come from the compose `paa` service building `Dockerfile.embed` (image `paa/runtime:embed`), while `paa-init` **stays on the base image** (`Dockerfile`, `paa/runtime:4.2`). This is the only arrangement under which every CI assertion in the two no-touch workflow files still passes:
   - `ci.yml:1001` `grep -q '^FROM paa/runtime:4.2$' Dockerfile.embed` — unchanged Dockerfile.embed, holds.
   - `ci.yml:1007` `grep -q "^    image: paa/runtime:4.2$" docker-compose.yml` — needs **at least one** such line; `paa-init`'s pin (`docker-compose.yml:67`) provides it. If *both* services moved to the embed tag this grep and `deploy.yml:235` would go red — workflows are a no-touch hotspot, so that variant is excluded.
   - `ci.yml:1031` builds the base image itself with `docker build -f Dockerfile .` — the torch-free assertion (`ci.yml:1061-1064`) is about the **base Dockerfile**, *not* about compose, so adding embeddings to the base Dockerfile is a hard NO (it would break `ci.yml:1061`), and switching the compose service does not touch what the job tests.
   - `ci.yml:1076` asserts the *base image* serves the hash-fallback marker — unaffected by the compose change.
3. **ADR-0042's "never deployed by default" clause** (ADR-0042 Consequences, `docs/adr/0042-embeddings-derived-image.md:85-95`; `Dockerfile.embed:13`) is superseded **on the compose-default axis only** by a new short ADR + docs; the torch-free *base* contract (the substance of ADR-0042) stands. The inert comment `ci.yml:974-981` ("the embed image ... must not appear in docker-compose.yml") becomes stale prose but has **no enforcing assertion** — must be acknowledged in the PR description since the workflow cannot be edited.
4. **The Rich-mangled `[tui]` message** (`src/paa/cli/chat.py:427-431`) is real and empirically verified (rich 14.3.3): both `[tui]` occurrences are swallowed, so the rendered hint is literally `pip install 'paa'` — wrong command in *any* context, and doubly wrong in a container. Fix by escaping (the `escape` import already exists at `chat.py:50`) and adding a container-context hint.
5. **Weights prewarm**: `SentenceTransformerEmbedder._load` downloads ~90 MB at the first `embed()` call (`src/paa/storage/vector/embeddings.py:119-135, 176-216`); offline first-run fails loudly (`embeddings.py:194-199`), it does **not** silently hash-degrade. `warm()` exists (`embeddings.py:169-172`) with **no caller in src**. Recommended: bake the weights at image-build time with a retry-looped RUN in `Dockerfile.embed` (network-fragility convention `AGENTS.md:284-299`) — no runtime code change, keeps `runtime.py` (single-writer hotspot) untouched.

What pins the safe path (must move in the same commit as the compose change): `tests/deployment/test_version_axes.py:64-68` (asserts exactly 2 equal compose pins — breaks, update), `tests/deployment/test_compose_config.py:443-475` (asserts paa-init builds *identically* to paa — breaks, update), plus docs. What must NOT move: `.github/workflows/*`, `Dockerfile`, `pyproject.toml`, `uv.lock`.

---

## 2. Docker surface today (all Dockerfiles found)

All Dockerfiles in the repo: `/Dockerfile`, `/Dockerfile.embed`, `deploy/worker/Dockerfile`, `deploy/toolbox/Dockerfile`. The latter two are the sandbox worker/toolbox images (`python:3.12-slim` / `node:24` bases; `AGENTS.md:291`) — **not** part of the embeddings/TUI surface. No `docker/` directory exists. `docker-compose.gvisor.yml` is an env-only override (no `image:`/`build:` keys of its own, `docker-compose.gvisor.yml:78-98`).

### 2.1 `Dockerfile` (base runtime image — the one compose builds)

- Header states the extras policy: "The server extras (postgres, s3, redis, vector/qdrant-client, api, otel, **tui**) are installed here. The heavyweight embeddings extra (torch, ~2 GB) is left out deliberately" — `Dockerfile:27-31`.
- Wheelhouse stage derives the install list from `pyproject.toml` metadata: `groups = ("vector", "api", "redis", "postgres", "s3", "otel", "tui")` — **`Dockerfile:65`** (tui added by commit `ecfa3b29`, 2026-12-19 14:08 +0530; verified via `git show ecfa3b29` — 2-line diff adding `tui` to the tuple and to the header comment). `embeddings` is deliberately absent (`Dockerfile:49-51`).
- Offline install property: wheelhouse downloads with retries (`Dockerfile:91-106`), builder installs `--no-index` from the wheelhouse (`Dockerfile:135-144`) + `pip check`.
- Base pinned by digest: `python:3.12-slim@sha256:a6e34c…` at `Dockerfile:34, 109, 147`. Static Docker CLI by SHA-256 (`Dockerfile:184-232`). Non-root `paa` uid 10001 (`Dockerfile:241-249`). Venv copied at `Dockerfile:246`.
- `HEALTHCHECK` loopback TCP probe (`Dockerfile:258-261`); **`CMD ["paa", "serve"]`** (`Dockerfile:266`) — the compose service has no `command:` override, so the default container runs the daemon; `paa chat` is entered by the operator via `docker compose exec paa paa chat` (exec allocates a TTY by default; `-T` disables).
- The image can display the TUI: textual is installed and the container has a TTY when exec'd interactively. `paa chat` boots the full runtime; compose provides the backing services and the env (`PAA_API_HOST=0.0.0.0` + `PAA_ALLOW_NON_LOOPBACK=1`, `docker-compose.yml:117-118`), and chat's default model is the offline `echo` provider (`src/paa/cli/chat.py:17-18`), so no network is needed to launch.

### 2.2 `Dockerfile.embed` (derived embeddings image)

- `FROM paa/runtime:4.2` — `Dockerfile.embed:58` (tag pin is the ADR-0042 contract; never digest, `Dockerfile.embed:15-22`).
- Online install of `".[embeddings]"` with the full retry convention + `pip check` — `Dockerfile.embed:100-116`.
- USER chain: `USER root` for the install (`Dockerfile.embed:86`), `USER paa` restored (`Dockerfile.embed:120`).
- Header claims now-stale policy: "The embed image is opt-in and built in CI; **it is never deployed by default (plan §K)**" (`Dockerfile.embed:12-13`) and cites "docker-compose.yml:67 and :86" as the tag consumers (`Dockerfile.embed:15-17`) — both sentences need updating with the compose default change.
- Inherits everything from the base runtime stage: paa user, /data volume, Docker client, healthcheck, `paa serve` CMD (`Dockerfile.embed:53-55`).

### 2.3 `docker-compose.yml`

- `paa-init` (chown-only init service): `build: {context: ., dockerfile: Dockerfile}` + **`image: paa/runtime:4.2`** — `docker-compose.yml:64-67`; rationale for having its own build section at `docker-compose.yml:51-63` (pull-accident fix — must keep a `build:` section).
- `paa` (the runtime daemon): `build: {context: ., dockerfile: Dockerfile}` + **`image: paa/runtime:4.2`** — `docker-compose.yml:89-92`; env block backend selection `docker-compose.yml:95-217`; ports `127.0.0.1:8787:8787` (`docker-compose.yml:218-220`); bind mounts `/data` + docker.sock (`docker-compose.yml:221-247`); `group_add: ${DOCKER_GID:-999}` (`docker-compose.yml:252-253`); `depends_on` incl. `paa-init: service_completed_successfully` (`docker-compose.yml:263-276`).
- Backing services postgres/qdrant/redis/seaweedfs digest-pinned (`docker-compose.yml:279, 306, 316, 345`). Nothing embeddings-related anywhere in the env block; no prewarm knobs exist in `.env.example` (verified: no embed/tui/textual mentions).
- `.dockerignore` excludes `Dockerfile`, `docker-compose*.yml`, `.dockerignore` from the build context (`.dockerignore`, last block) — the pattern `Dockerfile` does **not** match `Dockerfile.embed`, which is therefore present in the context (harmless; `Dockerfile.embed` only COPYies `pyproject.toml`, `README.md`, `src` — `Dockerfile.embed:74-75`). No blocker for pointing compose's `build.dockerfile` at it (compose reads the Dockerfile itself, not from the context).

---

## 3. CI/test contracts in force (exact assertions)

### 3.1 `.github/workflows/ci.yml` — `embed-image` job (`ci.yml:963-1089`) — NO-TOUCH HOTSPOT

- `env: PAA_BASE_IMAGE: paa/runtime:4.2`, `PAA_EMBED_IMAGE: paa/runtime:embed` — `ci.yml:982-984`.
- Pin assertions (`ci.yml:994-1008`):
  - `ci.yml:1001` — `grep -q '^FROM paa/runtime:4.2$' Dockerfile.embed`.
  - `ci.yml:1007` — `grep -q "^    image: ${{ env.PAA_BASE_IMAGE }}$" docker-compose.yml` (needs ≥1 line `    image: paa/runtime:4.2`; `paa-init`'s line `docker-compose.yml:67` keeps it green).
- Builds the base image **itself** — `docker build -t "$PAA_BASE_IMAGE" -f Dockerfile .` (`ci.yml:1031`) — i.e. the job's subject is the base Dockerfile, *not* whatever compose runs.
- **Base stays torch-free**: `if docker run --rm "$PAA_BASE_IMAGE" python -c "import sentence_transformers"; then ::error:: … exit 1` — `ci.yml:1053-1065`. → Adding the embeddings extra to the base Dockerfile would fail CI here; forbidden.
- **Base serves hash-fallback marker**: `docker run --rm "$PAA_BASE_IMAGE" python -c "… get_embedder(Settings()); assert isinstance(embedder, HashEmbedder) …"` — `ci.yml:1067-1076`.
- Embed image: `import sentence_transformers` succeeds (`ci.yml:1078-1081`); `pip check` (`ci.yml:1083-1089`).
- Inert prose (no assertion): "The embed image is a CI artefact, never a compose service (ADR-0042: built in CI, not deployed by default), so it must not appear in docker-compose.yml" — `ci.yml:974-981`. Becomes stale under the recommended plan; cannot be edited (hotspot) — must be called out in the PR body.
- Timeout 45 min for the ~2 GB torch downloads — `ci.yml:966-972`.
- Gate matrix pins install shapes `""`/`"[dev]"`/`"[all]"` + `uv sync --frozen` (`tests/ci/test_ci_install_shape.py:40-45, 123-147`); its EXCEPTION_TOKENS require the literals "Dockerfile" and "Dockerfile.embed" to stay named in ci.yml's comment text (`test_ci_install_shape.py:53-67`) — unaffected.

### 3.2 `.github/workflows/deploy.yml` (release images job) — NO-TOUCH

- `deploy.yml:234` — `grep -q "^FROM paa/runtime:${IMAGE_TAG}$" Dockerfile.embed`.
- `deploy.yml:235` — `grep -q "image: paa/runtime:${IMAGE_TAG}$" docker-compose.yml` (line must *end* with the base tag; `paa-init`'s pin satisfies it).
- Builds and pushes base (`deploy.yml:240-247, 268-269`) and embed (`deploy.yml:249-255, 270`) to ghcr — the embed image is already a release artefact `ghcr.io/<owner>/paa/runtime:embed`.

### 3.3 Tests pinning Docker/compose behaviour (all editable; NOT in `.github`)

- `tests/deployment/test_dockerfile_embed.py` — FROM pin exactly `["FROM paa/runtime:4.2"]` (`:28-31`); retry convention `retry() {`/`PIP_RETRIES=10`/`PIP_TIMEOUT=120` (`:34-39`); `pip check` last pip command (`:42-51`); `--no-index` only in comments (`:54-62`); USER chain root→install→paa (`:65-80`). All hold for the recommended plan (Dockerfile.embed FROM unchanged).
- `tests/deployment/test_version_axes.py` — `_image_tag()` regex `^    image: paa/runtime:([0-9]+\.[0-9]+)$` over compose (`:46-50`); **`test_compose_pins_one_tag_twice` asserts exactly 2 equal pins (`:64-68`) — breaks under the plan; update to: exactly one base pin (paa-init) + one `paa/runtime:embed` pin (paa).** `test_dockerfile_embed_pins_the_same_tag` (`:70-75`) still passes (FROM == the remaining base pin). `test_ci_pins_the_same_tag` (`:77-84`) reads ci.yml — passes. Module docstring `:14-17` ("two image: paa/runtime:X pins") needs the same update.
- `tests/deployment/test_compose_config.py` — `_services()` parser (`:92-158`); **`test_paa_init_builds_exactly_what_paa_builds` asserts `init.build == runtime.build` AND `init.image == runtime.image` (`:443-475`) — breaks; rewrite to the new deliberate divergence** (paa-init builds the base image the derived image FROMs; keep asserting paa-init has its own `build:` so the pull-accident fix `:446-452` is preserved).
- `tests/deployment/test_fetch_images.py` — generic image+build exemption (`:1998-2028`); script must not hand-copy `paa/runtime:` (`:2031-2060`); the synthetic-override test (`:1514-1546`) injects its own `image: paa/runtime:4.2` into a temp copy and asserts the *override's* image wins the plan — still passes. No repo-compose hard pins beyond these.
- `tests/ci/test_workflow_shape.py`, `test_eval_workflow_shape.py` — pin bundle-verify/eval workflow structure; unaffected.
- **No test anywhere pins the base Dockerfile's wheelhouse `groups` tuple** — the `tui` inclusion (`Dockerfile:65`, commit `ecfa3b29`) is unpinned; add a fail-first static test.
- No test pins the chat.py refusal string; `tests/cli/test_chat_startup_refusals.py:43-46` skips the whole module when textual is absent (the refusal branch is untested today).

### 3.4 Docs contracts referencing the current state

- `docs/deployment/docker.md:994-1006` — "Memory embeddings in the Docker image (caveat)": base image ships without embeddings, hash-based recall, "a deployment that wants real sentence-embedding recall must build a derived image with `paa[embeddings]`" — needs rewriting for the new default.
- `README.md:81` — `uv pip install -e ".[embeddings]"   # real embeddings, otherwise a hash embedder`.
- `AGENTS.md:104-108` — extras stay optional, factories degrade-never-raise; `AGENTS.md:284-299` — every network op in every Dockerfile retries (the convention a prewarm RUN must follow).
- `docs/adr/README.md:62` — ADR-0042 index row (single-writer hotspot per the wave mission; one writer adds the new row).

---

## 4. Hash-fallback machinery (why the warning fires, where weights load)

- Selection: `get_embedder()` — `src/paa/storage/vector/embeddings.py:404-465`. Presence probe via `importlib.util.find_spec` (`:377-386`, used at `:432`) — import-free, cheap. sentence-transformers present → `SentenceTransformerEmbedder` (`:438-440`); absent + `models.allow_hash_embedder_fallback` (default **True**, `src/paa/config.py:826`) → `HashEmbedder` + the loud `embeddings.hash_fallback_active` warning with "Install paa[embeddings] before relying on recall quality" (`:452-464`); absent + fallback disabled → `StorageError` (`:443-449`).
- The runtime calls this at boot: `Runtime.build` → `_try_vector` (`src/paa/runtime.py:1645-1655`) → `paa.models.get_embedder` re-export (`src/paa/models/embeddings.py:26-72`) — so **every `paa serve` / `paa chat` boot in a torch-free image logs the warning once**; the wired embedder is then logged `memory.embedding_sink status=wired embedder=…` (`src/paa/runtime.py:1878-1895`) — the event `docs/deployment/docker.md:999` tells operators to read.
- Weights are lazy: `SentenceTransformerEmbedder.__init__` is free (`:119-135` docstring — "a 90 MB download plus a torch import is not something a constructor should do"); `_load()` runs on the first `embed()` (`:176-216`) and downloads `sentence-transformers/all-MiniLM-L6-v2` (`src/paa/config.py:820`, dimensions 384 `:821`) from HuggingFace into the user cache; a load failure (e.g. offline) raises `StorageError "failed to load embedding model"` (`:194-199`) — **loud, not a silent hash degrade**. `warm()` exists explicitly to move the cost to startup (`:169-172`) but has **no caller in src** (grep-verified).
- Prewarm options: **(a)** image-build-time RUN in `Dockerfile.embed` (after `USER paa` at `:120`, so the ~90 MB lands in `/home/paa/.cache/huggingface` readable by the runtime user; must carry the retry convention); **(b)** boot-time `await embedder.warm()` in runtime wiring — a `src/paa/runtime.py` change (Runtime.build is a listed single-writer hotspot in prior waves' mission docs) — not recommended for this wave; **(c)** compose healthcheck — the inherited HEALTHCHECK only TCP-probes the API port (`Dockerfile:258-261`), and adding a weights-probe healthcheck would not download weights anyway. Recommend (a).

## 5. The TUI-missing message (Rich markup bug)

- Location: `src/paa/cli/chat.py:426-432`:

  ```python
  console.print(
      "[red]the chat TUI needs Textual[/red] — install the [tui] extra: "
      "pip install 'paa[tui]'. Or run [bold]paa chat --plain[/bold] for "
      "the terminal-only surface, which needs nothing extra."
  )
  ```

  `console` is a Rich `Console` with markup on (`chat.py:60`), so `[tui]` is parsed as a tag. **Empirically verified with rich 14.3.3** (sandbox test, exact string): it renders as
  `the chat TUI needs Textual — install the  extra: pip install 'paa'. Or run paa chat --plain for the terminal-only surface…`
  — i.e. **both** `[tui]` occurrences are silently swallowed, and the shown command is literally `pip install 'paa'` (no extra). That is precisely the issue's "mangled by Rich markup; suggests pip install paa".
- The correct pattern already exists in this repo: the doctor escapes the same literal before the table (`src/paa/cli/main.py:1083-1100`, using `rich.markup.escape`), pinned by `tests/cli/test_doctor.py:254-269` (`'uv tool install "paa[tui]"' in out`). `chat.py` already imports `escape` (`chat.py:50`) and uses it for other refusals (`chat.py:148, 211, 246`) — the fix is to escape the plain-text fragments here too.
- **Correct container-context hint**: with the default image carrying textual (`Dockerfile:65`), in-container users should not see this message at all. When they do (custom/base image), `pip install 'paa[tui]'` inside a container is ephemeral and wrong; the correct hints are: rebuild with an image that carries the extra (the project images do), or `paa chat --plain` (works with no extra, `chat.py:3-14`). Suggested wording: escape `[tui]` and `'paa[tui]'`, mention both the host command and "in a container, rebuild the image (the project's images carry the extra) or run `paa chat --plain`".

---

## 6. Recommended plan (exact files to change)

**Do not touch:** `.github/workflows/ci.yml`, `.github/workflows/deploy.yml` (hotspots; every assertion above holds under this plan), `Dockerfile` (base must stay torch-free — `ci.yml:1061`), `pyproject.toml` / `uv.lock` (no dep changes; see Conventions), `docker-compose.gvisor.yml`, `deploy/`.

1. **`docker-compose.yml`** — `paa` service (`:89-92`): `build.dockerfile: Dockerfile.embed`, `image: paa/runtime:embed`. `paa-init` **unchanged** (its `    image: paa/runtime:4.2` line is load-bearing for `ci.yml:1007` and `deploy.yml:235`; and its build produces the local base tag `Dockerfile.embed:58` FROMs). Add a comment block explaining both facts, plus the build-order note (paa-init declared first so a cold `docker compose up -d --build` builds the base tag before the derived image needs it).
2. **`Dockerfile.embed`** — optionally add a retry-looped prewarm RUN after `USER paa` (`:120`): `python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"` (~90 MB → `/home/paa/.cache`), per the network convention (`AGENTS.md:284-299`). Update stale header comments `:12-13` ("never deployed by default") and `:15-17` (compose line refs `:67/:86` change). All `tests/deployment/test_dockerfile_embed.py` locks keep holding (pip check still last pip command; USER chain root→install→paa intact).
3. **`src/paa/cli/chat.py:427-431`** — escape the markup (`escape('[tui]')`, escape the pip command) and give the container-context hint (see §5). Add a fail-first test pinning the rendered output contains the literal `[tui]` (e.g. via `CliRunner` invoking the refusal path in an env without textual — today untested; `tests/cli/test_chat_startup_refusals.py:43-46` shows the module-skip pattern to invert or to place the new test beside).
4. **Tests (same commit as the compose change):**
   - `tests/deployment/test_version_axes.py` — update docstring `:14-17` and `test_compose_pins_one_tag_twice` `:64-68` → expect exactly one base pin (paa-init) and assert the `paa` service pins `paa/runtime:embed` (new regex/assertion); keep `:70-84` parity checks (they read Dockerfile.embed/ci.yml, both unchanged).
   - `tests/deployment/test_compose_config.py` — rewrite `test_paa_init_builds_exactly_what_paa_builds` `:443-475` to the new contract: paa-init keeps its own `build:`+base tag (pull-accident fix preserved) and the `paa` build's dockerfile is `Dockerfile.embed`, whose FROM (`Dockerfile.embed:58`) equals paa-init's image (the coupling replaces the old identity assertion).
   - New static pins: compose `paa.build.dockerfile == "Dockerfile.embed"`; `Dockerfile:65` groups contain `"tui"` (locks commit ecfa3b29's intent — currently unpinned); optionally `Dockerfile.embed` prewarm presence if implemented.
5. **Docs:** `docs/deployment/docker.md:994-1006` caveat → "default compose stack builds the embeddings image; the base image (built directly, or paa-init's tag) still runs the hash fallback per ADR-0042"; add in-container `paa chat` usage (`docker compose exec paa paa chat`, TTY note); prewarm note. New short ADR `docs/adr/00XX-compose-defaults-embeddings-image.md` recording the default change and superseding ADR-0042's "never deployed by default" clause on the compose axis (base stays torch-free); `docs/adr/README.md` index row (single-writer — one writer). `README.md:81` context sentence. Check `tests/conventions/test_docs_references.py` pins after doc edits (e.g. `:157` pins a runtime.py anchor inside `docs/operations/deployment-and-runtime.md`).
6. **PR body must state:** ci.yml `:974-981` and `Dockerfile.embed:13`'s old "never a compose service / never deployed by default" prose is superseded by the new ADR; the enforcing assertions in both workflows are untouched and green.

## 7. Risks

- **torch size/time:** the default `docker compose up -d --build` now downloads ~2 GB (torch 2.15.0, `uv.lock:3428-3429`) into the `paa` image build (+~90 MB weights if prewarmed). Cold-build time and disk grow materially; CI's embed-image job already budgets 45 min for the same downloads (`ci.yml:966-972`). The base image and every non-compose use stay lean — ADR-0042's cost rationale (`docs/adr/0042-embeddings-derived-image.md:69-81, 85-88`) is preserved for the base.
- **Compose build ordering (the main new hazard):** `Dockerfile.embed` FROMs the local `paa/runtime:4.2` tag, which only exists after the base image builds. In one `docker compose up -d --build` invocation compose builds services in definition order and paa-init is declared first (`docker-compose.yml:50` vs `:88`), so the base tag exists when the derived build starts — but a **single-service cold build (`docker compose build paa`) fails** (BuildKit would try to pull `paa/runtime:4.2`). Mitigate: comment + docs ("build via `docker compose build` / `up --build`"), and a test pinning paa-init precedes paa and that paa's dockerfile is the derived one. Implementer should verify the ordering empirically on a cold store.
- **CI job expectations:** all enforcing assertions verified green under the plan (§3.1-3.2). The stale comment `ci.yml:974-981` is inert prose; the workflows hotspot rule (prior wave: `git diff base..HEAD -- .github/workflows/ci.yml` = 0, per `INT-01-T-402.md:53`) means it stays — flag it, don't fix it there.
- **ADR-0042 conflict:** its Decision/Consequences text says the embed image "is never deployed by default (plan §K)" (`Dockerfile.embed:13`, ADR-0042 `:85-95`). Supersede via a new ADR (repo precedent: ADR-0044 supersedes ADR-0029) rather than editing 0042; cite issue #58 and the acceptance criterion.
- **Test-contract churn:** `test_version_axes.py:64-68` and `test_compose_config.py:443-475` are deliberate locks on today's arrangement; they must be rewritten in the same commit or CI goes red. Their *docstring rationales* (pull-accident, version axes) should be re-stated for the new arrangement, not deleted.
- **Hash-fallback warning still exists for base-image users:** anyone `docker run`-ing `paa/runtime:4.2` directly (or the paa-init tag) still boots under the hash embedder with the warning — that is the retained ADR-0042 contract, not a regression; docs must say so plainly (docker.md caveat rewrite).
- **Prewarm determinism:** `SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')` resolves the repo's default revision at build time; HF `main` revisions can drift. Consider pinning a revision (open question). Offline *runtime* first-run without prewarm fails loudly (`embeddings.py:194-199`) — prewarm removes that failure mode.
- **Rich markup fix is low-risk:** escaping only; the doctor precedent (`main.py:1089-1100`) and its test (`test_doctor.py:254-269`) show the pattern.

## 8. Conventions (ruff/mypy, deps, pyproject/uv.lock analysis)

- Gates: `ruff check src tests` (line-length 100, S on; `pyproject.toml:146-166`), `mypy src` strict (`pyproject.toml:207-213`), pytest strict markers/config (`pyproject.toml:126-144`). Docstring citations must be exact non-blank `path:line` (AGENTS.md rule).
- **No new dependencies** — the extras already exist and are locked: `tui = ["textual>=8.0"]` (`pyproject.toml:67`; textual 8.2.8 at `uv.lock:3359-3360`), `embeddings = ["sentence-transformers>=3.3"]` (`pyproject.toml:47`; sentence-transformers 6.3.0 at `uv.lock:3275-3276`, torch 2.15.0 at `uv.lock:3428-3429`).
- **Is pyproject a no-touch hotspot?** It is not on the prior waves' single-writer hotspot list (mission `00-mission.md:20-26`: README block, BOARD, runtime.py, orchestrator.py, ADR index, CODE_MAP, tests/conventions). But this wave's constraint is "uv.lock frozen — no dep changes". Verified: **uv.lock records the project's base dependency list separately from its per-extra lists** (`uv.lock:2160-2176` `dependencies = [...]` for `paa`; `uv.lock:2178+` `[package.optional-dependencies]`). Therefore moving an already-locked dep from an extra into base dependencies **would** still require a uv.lock edit (the `dependencies` array at `uv.lock:2163-2176` would gain an entry) → forbidden under the frozen-lock rule. Conclusion: do **not** move `tui`/`embeddings` into base deps. The correct mechanism for "installed by default in the image" is the Dockerfile wheelhouse groups tuple (`Dockerfile:65`) — exactly what commit `ecfa3b29` already did for `tui` — and for "default compose" it is the compose image choice. **The recommended plan needs zero pyproject/uv.lock changes.**
- Every network operation in Dockerfiles retries (AGENTS.md:284-299) — the prewarm RUN must follow it.
- Workflow files are a hotspot — prior waves never edited them (verified: wave report `INT-01-T-402.md:53` records `git diff base..HEAD -- .github/workflows/ci.yml` = 0).

## 9. Scope boundary (this task)

Read-only investigation: no repository files modified, no branches/PRs, only this report written to the wave's `reports/w0-investigation/` folder. All findings, citations, and the recommended change-set are for the follow-up implementation agent. Docker builds were not executed (no docker in this sandbox); the Rich-markup behaviour was verified empirically with the sandbox's rich 14.3.3 against the exact source string.

## 10. Open questions (for the implementer)

1. **Compose build-order guarantee** — verify on a cold Docker store that `docker compose up -d --build` builds `paa-init`'s base tag before `paa`'s `Dockerfile.embed` (definition order). If not guaranteed, options: keep docs to `docker compose build` (all services), or a tiny `deploy/` helper; do not introduce a second FROM-pinned stage without an ADR.
2. **Prewarm placement** — build-time RUN in `Dockerfile.embed` (recommended, no runtime code) vs wiring `await embedder.warm()` into boot (touches `src/paa/runtime.py`, a prior-wave single-writer hotspot; needs a settings knob and tests). If build-time: pin the HF model revision for determinism?
3. **Acceptance evidence for "`paa chat` TUI launches" in-container** — CI's embed-image job cannot be edited to add a chat assertion; propose a static test (compose builds embed image; Dockerfile groups carry `tui`) + a recorded manual `docker compose exec paa paa chat` verification in the PR body.
4. **ADR mechanics** — new ADR number/`docs/adr/README.md` row (index is single-writer); whether ADR-0042 gets an inline "superseded on the compose-default axis" status note or the new ADR alone carries it (repo precedent leans to the latter, e.g. ADR-0044/0029).
5. **Stale workflow prose** (`ci.yml:974-981`, `Dockerfile.embed:13`) — accepted as uneditable for ci.yml; Dockerfile.embed's own header should be rewritten. Should the PR body call out the ci.yml comment explicitly? (Recommended: yes.)
6. **`docker-compose.gvisor.yml`** — no changes needed (env-only override merges over the new build); confirm no fetch-images plan surprises for the embed tag (verified generically: image+build services are "built here", `tests/deployment/test_fetch_images.py:1998-2028`).
