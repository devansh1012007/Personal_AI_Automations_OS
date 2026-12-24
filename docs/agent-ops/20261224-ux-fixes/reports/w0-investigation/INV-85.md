# INV-85 — Investigation report: unpinned marketplace fetch returns the lexicographically last version

Run: 20261224-ux-fixes · wave 0 · investigator INV-85 (read-only) · issue #85 (docs/agent-ops/20261224-ux-fixes/issues/ISSUE-85.md)

<!-- ORCH-DIGEST:START -->
agent: INV-85 | task: T-85 | status: DONE
existence: EXISTS
classification: SURFACE
root_cause: LocalDirectoryRegistry._fetch_latest orders candidate files by Path (string) comparison, so "pkg-1.9.0" ranks above "pkg-1.10.0"; HttpRegistry has no client-side sort (server picks), so the defect is the local backend only
write_set: src/paa/marketplace/registry_client.py, tests/marketplace/test_marketplace.py, docs/Audit/remediation/findings-ledger.csv (row 423, reopen WONTFIX), optional docs/Audit/FINDINGS_REGISTER.md (F-14-10), optional README status-block regenerate
contracts_changed: none
recommended_fix: key _fetch_latest's candidate sort with the repo's own semver-precedence pattern (SEMVER_PATTERN from paa.skills.contracts + a _semver_key-style tolerant tier), plus manifest-version verification of the winner; NO new dependency
top_risks: (1) non-semver versions publishable under _VERSION_SHAPE ("1.0", "9.9") must still have a deterministic total order; (2) lying filename with old manifest can masquerade as latest unless manifest.version is verified; (3) doc path:line citations of registry_client.py drift if lines are inserted (lock is existence-only)
confidence: high
<!-- ORCH-DIGEST:END -->

---

## 1. Existence

**Verdict: EXISTS** — for `LocalDirectoryRegistry`. The issue's claim does not apply to `HttpRegistry` (no client-side sort exists there at all).

Evidence chain (tight code-path argument):

1. `fetch(package_name, version=None)` routes unpinned requests to `_fetch_latest`:
   [VERIFIED src/paa/marketplace/registry_client.py:504-508]
   `if _bad_identity(...): raise ...; if version is not None: return self._fetch_pinned(...); return self._fetch_latest(package_name)`
2. `_fetch_latest` sorts `Path` objects and serves the first manifest-verified candidate in that (reverse) order:
   [VERIFIED src/paa/marketplace/registry_client.py:539]
   `for candidate in sorted(self._dir.glob(f"{package_name}-*.paapkg"), reverse=True):`
   `Path` ordering is plain string comparison of the path text, so it is lexicographic, not version-ordered.
3. Empirical proof of the ordering trap:
   [RAN `python3 -c 'from pathlib import Path; print(sorted(map(Path, ["pkg-1.10.0.paapkg","pkg-1.9.0.paapkg","pkg-1.2.10.paapkg"]), reverse=True)[0].name)'` -> `pkg-1.9.0.paapkg`]
4. The trap is reachable because `publish` writes exactly `{name}-{version}.paapkg`:
   [VERIFIED src/paa/marketplace/registry_client.py:576] `filename = f"{m.package_name}-{m.version}.paapkg"`
   so a directory holding 1.9.0 and 1.10.0 answers the unpinned request with 1.9.0.
5. The current docstring even admits the old behaviour was lexicographic ("a request without one was a lexicographic pick over every file the glob touched") but the *replacement* kept a string-ordered "greatest-first" walk:
   [VERIFIED src/paa/marketplace/registry_client.py:484-492 and 529-537] — "the greatest file whose manifest really is the asked-for package". "Greatest" is never defined as version-greatest; it is string-greatest.

**Scope qualification (issue text vs reality):**
- The issue's "around line 414" is the audit-era line number; the code has drifted to line 539 (the issue itself warns of this).
- `HttpRegistry.fetch(version=None)` performs no sort and no selection: it GETs `{base}/packages/{name}` and lets the server decide:
  [VERIFIED src/paa/marketplace/registry_client.py:901-927] — `path = f"{self._base}/packages/{package_name}"`, `if version: path += f"/{version}"`, then bytes are parsed. There is no index-side sort anywhere in the HTTP client. The lexicographic defect exists **only** in the local backend.
- There is no in-repo server implementing the hub's `/packages/{name}` route: [RAN rg 'packages|marketplace|registry' over src/paa/api -> no matches]. So nothing server-side can be fixed here.

**Git history / prior fix attempts:**
- [RAN `git log --oneline -- src/paa/marketplace/registry_client.py` -> 7 commits; the relevant ones:]
  - `ab5d29a5` (2026-12-07) "fix(marketplace): pin LocalDirectoryRegistry.fetch to the requested identity" — the HIGH fix (audit finding "fetch can serve a different package/version than requested"). **This commit introduced the current `sorted(..., reverse=True)` walk**: [RAN `git blame -L 539,539 src/paa/marketplace/registry_client.py` -> ab5d29a5]. The greatest-first order was chosen for *identity determinism* (verify manifests against a fixed order), not for version recency.
  - `f5d6745f`, `0ca52cb4` — later audit-batch fixes touching other findings in this file (index degrade, publish traversal, search field validation); neither touched the latest-selection order.
- The audit ledger already records this exact behaviour as a LOW WONTFIX row:
  [VERIFIED docs/Audit/remediation/findings-ledger.csv:423] —
  `LOW,src/paa/marketplace/registry_client.py,414,414,"fetch(..., version=None) returns the lexicographically last file, not the newest semver — deliberate+documented: unpinned fetch serves the greatest manifest-verified file; the dangerous halves were fixed as HIGH WS-H4 (ab5d29a); a semver latest needs a grammar the open _VERSION_RE does not define",cross_a11,1,WONTFIX-DOCUMENTED,`
  A second, prose-level register restates it as OPEN:
  [VERIFIED docs/Audit/FINDINGS_REGISTER.md:255] (row F-14-10, cites `registry_client.py:414-420`, status OPEN).

**Production reachability (severity calibration):** the only `src/` caller of `MarketplaceRegistry.fetch` is the pipeline install flow, and it always pins:
[VERIFIED src/paa/pipelines/packages.py:839] `package = await registry.fetch(name, entry.version)`.
That flow resolves "newest" itself, correctly, before fetching:
[VERIFIED src/paa/pipelines/packages.py:824-836] — `orderable = [... if (parsed := _version_tuple(entry.version)) is not None]`, `newest = max(parsed ...)`.
So the unpinned path is exercised today only by direct API consumers and the test suite ([RAN rg for `.fetch(` in tests -> tests/marketplace/test_registry_client.py (HttpRegistry, 8 unpinned calls that test body refusal, not selection), tests/marketplace/test_marketplace.py (unpinned at :302, :437, :492; pinned at :411, :462, :479, :513), tests/pipelines/test_publish.py (3 pinned calls)]). The defect is latent-but-real on the public registry API, not an active data-loss path.

## 2. Root cause

**Symptom:** `fetch("pkg")` serves 1.9.0 when 1.10.0 is on disk.

**Mechanism:** `_fetch_latest` orders the glob's `Path` results with Python's natural `Path` ordering — byte-wise string comparison — and walks that order reverse-first. String comparison is not version precedence ("1.9.0" > "1.10.0", and "1.0.0" < "1.0.0-rc1", which is also wrong for prereleases).

**Origin:** commit `ab5d29a5` (2026-12-07) fixed the HIGH "fetch can serve a different package/version than requested" by pinning the walk to verified manifests taken "greatest-first". At the time there was no version grammar to order by — the manifest's `_VERSION_SHAPE` ([VERIFIED src/paa/marketplace/package.py:57]) and the registry's `_VERSION_RE` ([VERIFIED src/paa/marketplace/registry_client.py:146]) are deliberately open (`[A-Za-z0-9][A-Za-z0-9._+~-]{0,63}`), so "greatest" fell back to string order, and the audit ledger documented it as WONTFIX with exactly that rationale ("a semver latest needs a grammar the open _VERSION_RE does not define"). The rationale is now stale: the repo has since grown **two** tolerant semver-precedence keys for this exact problem in this exact domain:
- [VERIFIED src/paa/skills/adapters/marketplace.py:63-84] `_semver_key` — docstring at :115-116 of the same file literally states the issue's bug: "picks the highest semver staged per skill — ... lexical order would pick `1.9.0` over `1.10.0`".
- [VERIFIED src/paa/chat/extensions.py:1093-1122] `_staged_version_key` — comment: "ordering them by name is not version order — `"9.0.0" > "10.0.0"` and `"1.0.0" < "1.0.0-rc1"` as strings — so 'newest wins' must parse before it compares".
Both are keyed off `SEMVER_PATTERN` from `paa.skills.contracts`:
[VERIFIED src/paa/skills/contracts.py:73-78], whose own comment (:69-72) anticipates this exact use: "marketplace upgrades compare versions, so '1.0' or 'v1.2.3' must be rejected rather than sorted unpredictably."

## 3. Blast radius

Queries run and counts (ripgrep, whole repo unless noted):

| Query | Count | Where |
|---|---|---|
| `await .*\.fetch\(` in src | 1 | src/paa/pipelines/packages.py:839 (always pinned) |
| `.fetch(` in tests | 16 | tests/marketplace/test_registry_client.py (8), tests/marketplace/test_marketplace.py (7), tests/pipelines/test_publish.py (3, pinned) |
| `_fetch_latest` references | 1 call site | src/paa/marketplace/registry_client.py:508 |
| `MarketplaceRegistry.fetch` implementations | 2 | registry_client.py:481 (local), :901 (HTTP); abstract at :360 |
| `packaging` dependents in uv.lock | 4 | huggingface-hub, kernels, pytest, transformers — all dev/embeddings extras |
| in-scope markdown citations of `registry_client.py:<line>` | 7 | modules/marketplace.md:29 (:286/:388/:422), Audit/FINDINGS_REGISTER.md:255 (:414-420), Audit/agent-14-skills-mcp.md:135 (:104), :202 (:414-420), Audit/remediation/phase-p1-high-workstreams.md:78,87 (:414) |
| marketplace routes in src/paa/api | 0 | no server-side hub exists |
| config/schema/event references to `_fetch_latest` | 0 | none |

Consumers of the *unpinned* selection semantics: tests only (see §1). No consumer in src/ relies on the current lexicographic pick (the one production caller pins; the pipelines layer does its own `max(_version_tuple(...))` selection).
Docs that state or cite the behaviour: findings-ledger.csv:423 (the WONTFIX row), FINDINGS_REGISTER.md:255 (F-14-10). `docs/modules/marketplace.md` describes the fetch round-trip but does not document "greatest file" semantics ([VERIFIED docs/modules/marketplace.md:29,64] — no mention of latest/greatest). The docs-reference lock only asserts a cited path exists, is unique and non-blank ([VERIFIED tests/conventions/test_docs_references.py — scope: markdown under docs/ + README.md + AGENTS.md, excluding docs/agent-ops/ and docs/plans/]), so inserting lines in registry_client.py cannot break the lock (the cited lines 104/286/388/414/422 all stay present; if the implementer inserts above line 104 the *content* drifts but the lock is existence-only and the audit docs are historical findings, not live promises).

## 4. Fix options

**Option A (recommended): version-aware ordering key inside `registry_client.py`, reusing the repo's own semver grammar.**
- Import `SEMVER_PATTERN` from `paa.skills.contracts` (first-party; acyclic: nothing under `src/paa/skills` imports `paa.marketplace` — [RAN rg 'from paa.marketplace' src/paa/skills -> no matches]; `skills/contracts.py` itself imports only pydantic + `paa.core.*` [VERIFIED src/paa/skills/contracts.py:35-46]).
- Add a module-private `_latest_key(version: str) -> tuple` implementing the same precedence as `_semver_key` [VERIFIED src/paa/skills/adapters/marketplace.py:63-84]: numeric (major, minor, patch); a release outranks every prerelease of the same core; prerelease identifiers compared in order with numeric identifiers below non-numeric ones; **unparseable versions land in a deterministic bottom tier** (tie-break by the original string), so the open `_VERSION_SHAPE` grammar keeps a *total* order — which directly answers the WONTFIX row's rationale.
- In `_fetch_latest`, derive the version from each candidate filename — under the glob `f"{package_name}-*.paapkg"` the slice `candidate.name[len(package_name)+1 : -len(".paapkg")]` is exactly the version — and sort candidates by `_latest_key` of that slice, descending.
- **Recommended hardening (same commit):** before serving, verify `package.manifest.version == <filename version>` exactly as `_fetch_pinned` does ([VERIFIED registry_client.py:517] checks name and version). Without it, a file named `demo-1.10.0.paapkg` whose manifest is demo/9.9 sorts first and is *served* as "latest" — the manifest check today only compares `package_name` ([VERIFIED registry_client.py:543]). With it, a lying file is skipped and the walk continues — the same "somebody else's file, not this request's answer" philosophy ab5d29a5 established.
- Tradeoffs: +~25 lines in one module; mixed directories holding both semver and non-semver versions of the same package now rank semver above non-semver (e.g. "1.0" loses to "1.0.0"), a behaviour change to document in the docstring; lazy loading (load manifests until first match) is preserved.

**Option B (the issue's literal suggestion — REJECTED, with evidence): `packaging.version.Version`.**
- `packaging` is **not** a runtime dependency of this project: [VERIFIED pyproject.toml:22-38 — no `packaging` in core deps] and [VERIFIED uv.lock — the only packages requiring `packaging` are huggingface-hub, kernels, pytest, transformers, i.e. dev/embeddings extras]. An `import packaging` in `src/paa` would work in the dev environment and break a core-only install (`uv pip install .`); declaring it would be a new dependency + uv.lock change, forbidden by this run's constraints (frozen lock).
- Also, `Version` rejects shapes `_VERSION_SHAPE` accepts ("1.0", "v1.2"), so a fallback tier would be needed anyway — Option A's fallback *is* that tier, already written twice in this repo.

**Option C: refuse unpinned fetch (force pins).** Contract change; breaks the C9.1-documented round-trip expectation (`search` lists, `fetch` returns — [VERIFIED registry_client.py:568-571]) and the existing tests at tests/marketplace/test_marketplace.py:302/:437/:492. The issue asks for a correct "latest", not for removal. Rejected.

**Option D (follow-up, not this wave): consolidate the three keys.** `_semver_key` (skills/adapters/marketplace.py:63), `_staged_version_key` (chat/extensions.py:1100) and the new one would be three near-identical implementations — against the spirit of AGENTS.md's "a contract is resolved the same way everywhere it is used" ([VERIFIED AGENTS.md:399ff]). Hoisting one canonical `semver_precedence_key` (e.g. next to `SEMVER_PATTERN` in skills/contracts.py, or a `paa/marketplace/versioning.py`) and refactoring all three sites is the right end-state, but it widens the write-set to 3 src files + their tests for zero user-visible gain in this fix. Recommend a separate consolidation task after this fix lands.

## 5. Write-set / contract-set / depends-on / env-set

**WRITE-SET (mandatory):**
1. `src/paa/marketplace/registry_client.py` — `_fetch_latest` (line ~529-545) ordering + manifest-version verification; new private `_latest_key` helper + module constants/imports; load-bearing docstrings for both (house style: docstrings carry the why and cite the ledger row / semver.org rules).
2. `tests/marketplace/test_marketplace.py` — new tests in `TestFetchServesExactlyWhatWasAsked` (class at :440; the natural home — it is the class ab5d29a5's fix added, and its module docstring already narrates the lexicographic history).
3. `docs/Audit/remediation/findings-ledger.csv:423` — reopen the WONTFIX row: status `WONTFIX-DOCUMENTED` → fixed-status with the fix commit hash in `fix_commits` (the CSV's own vocabulary: FIXED-P1/FIXED-ON-TOUCH + commit). No test parses this CSV ([RAN rg 'findings-ledger|Audit' tests/ -> only unrelated files]), so it is a docs-only edit.

**WRITE-SET (optional / hygiene):**
4. `docs/Audit/FINDINGS_REGISTER.md:255` — F-14-10 row status update to match.
5. `docs/modules/marketplace.md:29` — refresh the drifted `:286/:388/:422` citations to current lines if lines are inserted above them (the docs-reference lock is existence-only, so this is honesty, not gate compliance).
6. `README.md` status block — only if src/tests file or line counts change enough to move it; regenerate via `scripts/status.py --write` ([VERIFIED docs/agent-ops/20261224-ux-fixes/00-mission.md:59]).

**CONTRACT-SET: none.** `fetch`'s signature, return type, error classes (`FileNotFoundError` for misses, `RegistryError` on the HTTP side) are unchanged; no schema, event, config, or API surface changes. The only behavioural change is the selection *order* among multiple versions of one package — which is the fix.

**DEPENDS-ON:** first-party import `from paa.skills.contracts import SEMVER_PATTERN` (new edge marketplace→skills, verified acyclic, and pre-sanctioned by that module's own comment at skills/contracts.py:69-72). **No third-party dependency.** `uv.lock`/`pyproject.toml` must remain untouched — that is itself an acceptance criterion.

**ENV-SET:** none beyond the standard dev environment; no network, servers, markers, or extras needed. Tests are async (asyncio_mode=auto) and use `tmp_path`.

## 6. Test plan

All new tests go in `tests/marketplace/test_marketplace.py`, class `TestFetchServesExactlyWhatWasAsked` (and/or a sibling class for the ordering rules), using the existing `_package(**over)` helper ([VERIFIED tests/marketplace/test_marketplace.py:31-51] — `_package(package_name="demo", version=...)` publishes a self-consistent manifest+file).

Must-fail-before-fix (red on current main):
1. **The issue's own case:** publish demo 1.9.0 and demo 1.10.0 → `await reg.fetch("demo")` returns `manifest.version == "1.10.0"`. Today it returns "1.9.0" (mechanism proven in §1; this is the regression test the issue demands).
2. **Prerelease ordering:** publish 1.10.0 and 1.10.0-rc1 → unpinned fetch returns 1.10.0 (release outranks its prerelease; today "1.10.0-rc1" sorts lexicographically *above* "1.10.0").
3. **Numeric prerelease identifiers:** publish 2.0.0-9 and 2.0.0-10 → returns 2.0.0-10 (numeric compare; lexicographic picks "-9").

Edge/hostile cases:
4. **Invalid version strings:** publish demo with version "abc" (passes `_VERSION_SHAPE`/`_VERSION_RE`) alongside demo 1.0.0 → 1.0.0 wins. With *only* "abc" on disk → it is still served (bottom tier is servable; the registry serves what it holds, manifest-verified — miss only when nothing matches, preserving `_missing` semantics at [VERIFIED registry_client.py:545,558-562]).
5. **Build metadata determinism:** 1.0.0+b1 vs 1.0.0+b2 → one deterministic answer (equal semver precedence, string tie-break) — pins the total order; assert the same result across two consecutive fetch calls.
6. **Mixed shapes:** "1.0" vs "1.0.0" → pin the chosen rule (semver "1.0.0" wins under Option A). Note: existing test `test_a_version_pin_is_not_a_suffix_match` publishes "1.0" and "11.0" but uses the *pinned* path, so it is unaffected.
7. **Lying filename (if the hardening is adopted):** write `demo-1.10.0.paapkg` bytes whose manifest is demo/9.9 (rename trick, as the existing pinned-mismatch test does at :406-411) plus a real `demo-1.9.0.paapkg` → unpinned fetch returns 1.9.0, not the lying 1.10.0 file.
8. **Guard parity (must stay green, no edits):** `test_latest_is_not_a_different_package` (:481), `test_latest_refuses_a_file_that_lies_about_its_identity` (:419), `test_fetch_missing_raises` (:305), `test_publish_fetch_search` (:295) — all currently green and none contradicts the fix ([VERIFIED tests/marketplace/test_marketplace.py:294-513]).
9. **Full gates:** `ruff check src tests` (line-length 100), `mypy src` (strict — the new helper needs full annotations), `pytest tests/ -q`; focused: `pytest tests/marketplace -q` (96+33+... collected: [RAN pytest --collect-only tests/marketplace -q -> test_marketplace.py: 96, test_registry_client.py: 33]).

## 7. Classification

**SURFACE.** One module's private selection function plus its tests plus one audit-ledger row. No contract/schema/event/config change; no concurrency (the sort key is pure; `_fetch_latest`'s async/blocking-I/O shape is unchanged); no auth; no cross-domain coupling — the one cross-domain consumer (pipelines) already does its own correct ordering before pinning, so it is untouched by the fix. Frozen-lock and no-new-dep constraints are satisfied by construction (first-party import only).

## 8. Conventions that constrain the fix

- **No new dependencies / frozen uv.lock:** [VERIFIED pyproject.toml core deps + uv.lock `packaging` dependents] — Option A exists precisely to honour this; `import packaging` in src would be an undeclared dependency (breaks core-only installs) — the implementer must not take the issue's literal suggestion.
- **Ledger-first / "the ledger is truth":** [VERIFIED AGENTS.md:77-96] — no ledger events are touched by this fix (marketplace fetch is not a ledger event source); but the *audit* findings ledger row must be reopened to keep the audit trail honest (the issue's third checkbox).
- **"A contract is resolved the same way everywhere it is used":** [VERIFIED AGENTS.md:399] — argues for Option A's reuse of the established `_semver_key` pattern and for the Option D consolidation follow-up; also governs the import style (plain runtime import, no `if TYPE_CHECKING` games — locked by `tests/conventions/test_import_conventions.py`).
- **Docstrings are long and load-bearing:** [VERIFIED AGENTS.md:229ff] — the new helper's docstring must carry the *why* (ledger row, semver rules, bottom-tier rationale), and the `_fetch_latest` docstring ("the greatest file") must be rewritten to say version-greatest and cite the reopening.
- **Docs path:line promise:** [VERIFIED AGENTS.md:488-504] — any new `path:line` citation the implementer writes must resolve uniquely and non-blank; the lock (`tests/conventions/test_docs_references.py`) excludes docs/agent-ops/**, so this report is exempt.
- **Status block:** README counts regenerate per PR that changes src/tests lines ([VERIFIED docs/agent-ops/20261224-ux-fixes/00-mission.md:59] — `scripts/status.py --write`).
- **Testing conventions:** asyncio auto mode, function-scoped `tmp_path`, no new markers needed; Hypothesis is available if the implementer wants a property test over the total-order invariant (e.g. "for all pairs of versions in the publishable grammar, the key order is a total order and never raises") — that would extend the house pattern of invariant tests, and is optional.
- **Ruff/mypy gates:** line-length 100, `S` rules on (no new per-file ignores allowed — [VERIFIED AGENTS.md:34-36] "do not add new files to them").

## 9. Acceptance criteria (measurable)

1. `pytest tests/marketplace/test_marketplace.py::TestFetchServesExactlyWhatWasAsked -q` — the 1.9.0-vs-1.10.0 regression test (§6 case 1) **fails on current main and passes after the fix**.
2. Full gate green in AGENTS.md order: `ruff check src tests`, `mypy src`, `pytest tests/ -q`.
3. **Zero dependency footprint:** `git diff --stat pyproject.toml uv.lock` is empty; [RAN-equivalent check for implementer: `rg 'import packaging|from packaging' src/` -> no matches].
4. Audit row reopened: `docs/Audit/remediation/findings-ledger.csv` row 423 no longer reads `WONTFIX-DOCUMENTED` (replaced by the fixed-status + commit hash), and the row's rationale sentence is amended so the ledger does not still claim "a semver latest needs a grammar the open _VERSION_RE does not define" as a live blocker.
5. Determinism: two consecutive unpinned fetches over identical directory contents return the identical version (total order, no ambiguous ties) — covered by §6 case 5.
6. Parity: every pre-existing test in tests/marketplace/ and tests/pipelines/ passes unmodified (no deletions/rewrites of existing assertions; only additions), and the miss semantics are preserved (`FileNotFoundError` when no manifest-verified candidate exists).
7. Docstring rule: `_fetch_latest`'s docstring no longer says "greatest file" without defining the order; it defines the precedence (semver core → prerelease rules → bottom tier) and cites the audit row + `SEMVER_PATTERN`.

---

### Appendix: key line references (current main, HEAD = merge 593ee0aa)

| Fact | Location |
|---|---|
| Unpinned dispatch | src/paa/marketplace/registry_client.py:504-508 |
| The lexicographic sort | src/paa/marketplace/registry_client.py:539 |
| Pinned fetch identity check | src/paa/marketplace/registry_client.py:510-527 (check at :517) |
| Unpinned manifest check (name only) | src/paa/marketplace/registry_client.py:543 |
| publish filename | src/paa/marketplace/registry_client.py:576 |
| Open version shape (registry) | src/paa/marketplace/registry_client.py:146 (`_VERSION_RE`) |
| Open version shape (manifest) | src/paa/marketplace/package.py:57 (`_VERSION_SHAPE`) |
| HttpRegistry unpinned path (no sort) | src/paa/marketplace/registry_client.py:901-927 |
| SemVer grammar (canonical, shared) | src/paa/skills/contracts.py:73-78 (`SEMVER_PATTERN`), comment :69-72 |
| Precedent key #1 | src/paa/skills/adapters/marketplace.py:63-84 (`_semver_key`), docstring bug statement :113-116 |
| Precedent key #2 | src/paa/chat/extensions.py:1093-1122 (`_staged_version_key`) |
| Precedent numeric-only | src/paa/pipelines/packages.py:1536 (`_version_tuple`), used for newest-resolution at :824-836 |
| WONTFIX audit row | docs/Audit/remediation/findings-ledger.csv:423 |
| Second register row | docs/Audit/FINDINGS_REGISTER.md:255 (F-14-10) |
| Regression test home | tests/marketplace/test_marketplace.py:440-513 (`TestFetchServesExactlyWhatWasAsked`), helpers :31-51 |
| Introducing commit | ab5d29a5 (2026-12-07) — blame of the sort line |
