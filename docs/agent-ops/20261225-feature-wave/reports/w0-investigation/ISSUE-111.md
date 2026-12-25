# W0-111 Investigation: explicit pre-signing evidence redaction with omission accounting

**Issue:** #111 — attested bundles detect high-confidence secret patterns and REFUSE to build (`_refuse_secrets()` in `src/paa/attest/bundle.py`) — all-or-nothing. Expected: deterministic, operator-controlled redaction rules for selected evidence fields/content BEFORE blob creation + signing; redaction visible in the artifact (reviewers must know which fields/ranges were omitted and which claims can no longer be made); never rewrite the source workspace.
**Repo:** `/home/z/my-project/work/PAA` (Python 3.11+ per `pyproject.toml:10`, src-layout `src/paa`, branch `main`). Read-only investigation: no repo files were modified. All file:line citations below were read from the current tree.

---

## 1. Summary verdict

Feasible with a **contained, additive change centred on `src/paa/attest/bundle.py`**, a new lean rule module, one CLI flag, a lockstep verifier read, and a canary test suite. The build path is a single 430-line function (`build_bundle`, `bundle.py:595-1026`) with **exactly five secret-scan sites** (`bundle.py:387, 533, 690, 787, 845`) — redaction is a deterministic transform inserted immediately *before* each scan/store point, so hashes (`store.put` at `bundle.py:744, 762, 788, 941`) and the signature (`bundle.py:981-982`) only ever see redacted bytes. The product spec already *requires* this feature (`NEW_PRODUCT_SPEC.md:521-528`, `:601`; ADR-0058:33-35; `ARCHITECTURE.md:391` item 10), so the change is spec-alignment, not scope creep. The current "Secrets are refused, not redacted into history" doc section (`docs/interfaces/attested-bundle-spec.md:211-220`) is the text to revise. Two hard constraints drive the design: (1) the verifier recomputes the signed header from an **explicit key list** (`verify.py:817-830`), so a new top-level signed manifest key needs a lockstep verifier change (old-verifier skew) — while a summary nested in an existing signed mapping/section key preserves old-verifier compatibility (`notes` at `verify.py:828`; the `isolation` precedent at `bundle.py:878-884`); (2) embedded observe bundles become blobs **as raw file bytes** (`bundle.py:532-533`), so transcript redaction inside them invalidates their inner transcript digests (`observe/bundle.py:322-328`) — this must be disclosed as a lost claim, never silently rewritten. Fail-closed default stays byte-identical when no rules are passed.

---

## 2. Bundle path today (file:line)

### 2.1 The build sequence — where blobs, hashes, signature, manifest are made

`paa attest build` (`src/paa/cli/attest.py:123-175`, flags; key load `:190-206`; call `:217-229`) → `build_bundle(...)` (`src/paa/attest/bundle.py:595-612`), which runs the crash-discipline sequence:

| Phase | What happens | file:line |
|---|---|---|
| Request scan | `_refuse_secrets("the attestation request", *request_texts)` over goal, requester, requester_kind, diff_since, every asserted command/test argv, every approval kind/id/note (texts assembled `:682-689`) | `bundle.py:690` |
| Identity | `bundle_id = sha256({goal, workspace, at})[:24]` | `bundle.py:694-698` |
| Phase 1 skeleton | `phase="started"` manifest written atomically (crash marker) | `bundle.py:700-716` (`_write_json_atomic` `:458-462`) |
| Store | `store = ContentAddressedStore(out_dir)` — content-addressed blobs at `blobs/<aa>/<bb>/<sha256>.bin` | `bundle.py:719` |
| Evidence blobs (test + general) | `_observe_evidence(path)` → `(summary, raw)`; **raw file bytes become the blob**: `ref = store.put(raw, compress=False)`; `_index_blob(ref, f"evidence:observe:{run_id}")`; evidence row + observed test/command row cite `ref.sha256` | `bundle.py:742-758` (test), `:760-776` (evidence); `_observe_evidence` `:484-543` |
| Extra evidence (recorder door C7.3) | `raw = path.read_bytes()`; `_refuse_secrets`; `store.put(raw)`; row's `sha256` **stamped from the stored bytes** (`:811`) + `index_role` (`:816`) | `bundle.py:785-817` |
| Observed command rows | argv validated, cited digest must be a blob in this bundle, `_refuse_secrets(*command)` | `bundle.py:826-856` |
| Sections | mandate (explicit_mandate + optional `isolation` additive key), diff (`snapshot_manifest` `:870`, `_git_facts` `:871`), commands, tests, approvals, evidence — the six-key dict | `bundle.py:886-934` |
| Section blobs + chain | `raw = canonical_json(sections[name]).encode(); ref = store.put(raw)`; `section_digests`; `steps = chain_steps(section_digests)`; `chain_root = steps[-1]` | `bundle.py:936-947` (canonical_json+put `:940-941`); `chain_steps` in `format.py:75-92` |
| Signed header | `blobs_index` sorted (`:954`), `notes = {workspace, diff_since, signing_secure}` (`:955-959`), `signature_claims = {algorithm, key_id, public_key_b64}` (`:960-964`), full `signed_header` dict `:965-980` | `bundle.py:949-980` |
| Signature | `signed_bytes = canonical_json(signed_header).encode()`; `sign_attestation(signed_bytes, private, algorithm)` | `bundle.py:981-982` (`sign_attestation` `format.py:106-129`) |
| Warnings | git-facts caveats + fallback-signing + all-asserted-tests caveats collected into `BuildResult.warnings` | `bundle.py:984-996` |
| Final manifest | `phase="final"`, `chain`, `signature{...,"signed_over": sha256(signed_bytes)}`; atomic write | `bundle.py:998-1009` |
| Return | `BuildResult` (bundle_dir, bundle_id, chain_root, key_id, algorithm, section_sizes, evidence_count, observed/asserted_tests, warnings) | `bundle.py:442-456`, `:1015-1026` |

**All three callers of `build_bundle`:** the CLI door (`cli/attest.py:217`), the recorder's `_build_attested` (`recorder/core.py:603-633`, passing `extra_evidence` + `observed_command_rows` + `isolation`), and the improve pipeline (`improve/pipeline.py:556-568`). Any redaction parameter must default to "no rules → byte-identical behavior" for all three.

### 2.2 `_refuse_secrets` — patterns, scan scope, semantics

- **Patterns** (`_SECRET_PATTERNS`, `bundle.py:101-118`): six *high-confidence kinds* — no confidence tiers exist today, one flat tuple, deliberately minimal ("High-confidence secret shapes only", `:101`): AWS access key `\bAKIA[0-9A-Z]{16}\b`; OpenAI-style `\bsk-[A-Za-z0-9_-]{16,}\b`; GitHub token `\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}\b`; Slack `\bxox[baprs]-[A-Za-z0-9-]{10,}\b`; private-key block `-----BEGIN [A-Z ]*PRIVATE KEY-----`; "secret assignment" `(?im)^[+\-\s]*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)\s*=\s*\S+` (diff-prefixed `+`/`-` lines matched on purpose — see `tests/attest/test_bundle.py:437-446`).
- **Detection** `_secret_findings` (`bundle.py:121-127`) returns the *kinds* found; `_refuse_secrets` (`:130-138`) raises `PaaError` naming the kinds, **never echoing the value** ("an error message is itself a place secrets get copied into tickets", `:104`; message says "remove or redact it before attesting", `:136`).
- **Scan scope (the five doors):** (1) git working-tree state — `git status --porcelain`, full `git diff HEAD`, `--diff-since` rev (`bundle.py:379-387`); (2) each embedded observe bundle's **entire raw file bytes** (`:532-533`); (3) the attestation request texts (`:682-690`); (4) extra-evidence raw bytes (`:786-787`); (5) observed command row argv (`:845`). *Not* scanned: workspace file *contents* (the diff section's `manifest.files` records only per-file digests, `observe/bundle.py:85-146`, so a hash never leaks the value) and the signing key (private half never leaves the producer, `bundle.py:150-177`).
- **Fail-closed is pinned by tests:** `tests/attest/test_bundle.py:370-412` (secret in asserted argv / approval identity / embedded transcript), `:448-461` (secret added in the diff), `:463-477` (extra evidence bytes), `:479-505` (observed command row), plus the no-echo CLI pin `tests/attest/test_cli.py:291-306`.

### 2.3 Redaction insertion points (before hashing)

Apply rules to the in-memory text **at each of the five doors, before `_refuse_secrets` and before any `store.put`/`canonical_json`**: request texts + argv lists (before `:690` and before rows are assembled `:901-930`), git `status`/`diff`/`since` strings (inside `_git_facts`, before `:387`), embedded observe bundle bytes (between `:532` and `:533`/`store.put :744/:762`), extra-evidence bytes (before `:787-788`), observed command rows (before `:845`). Section payloads (`:936-944`) then hash only redacted content by construction; evidence-row digests are stamped from stored (redacted) bytes (`:811`), so citations stay self-consistent. The refusal order becomes: **redact → scan the remainder → refuse if findings remain** (a secret no rule covered still refuses).

### 2.4 What the manifest records today

`bundle.py:965-1008`: `schema`, `bundle_id`, `created_at`, `tool_version` (`format.py:44`, display-only), `sections [{name, sha256}]`, `chain_root`, `blobs [{sha256, bytes, role}]`, `notes {workspace, diff_since, signing_secure}`, `signature_claims {algorithm, key_id, public_key_b64}`, `phase`, `chain` steps, `signature {…, claims, value_b64, signed_over}`. Additive-key precedents: `isolation` rides the mandate **section** ("an older verifier still verifies this bundle", `bundle.py:878-884`); `blobs`/`notes` were moved **into the signed bytes** in a lockstep change ("Both of these were unsigned once… part of the signed bytes now", `verify.py:824-826`).

### 2.5 The spec language the issue references (docs)

- `docs/NEW_PRODUCT_SPEC.md:521-528` (§8.4 Privacy): "Never include secret values in transcript excerpts, command evidence or PR comments. **Support redaction before signing, while making it clear that redaction changes the evidence set.** The bundle should document omissions and redactions; **absence is not silently treated as proof of no activity**."
- `docs/NEW_PRODUCT_SPEC.md:601` (§11 open decision 7): "Redaction: Which transcript/output classes are excluded before signing, and how is that disclosed?"
- `docs/adr/0058-p3-section11-recommended-defaults.md:33-35`: "Redaction — secrets scanner before signing; **the redacted classes are listed in the bundle**. Consequence: a redacted bundle says what it redacted." (mirrored `docs/plans/2026-12-15-paa-next-phases.md:153`)
- `docs/ARCHITECTURE.md:391` (§8.1 verification list item 10): "capture tier, approvals, unknown/missing evidence and **redaction disclosures**."
- `docs/interfaces/attested-bundle-spec.md:211-220`: "Secrets are refused, not redacted into history" — documents today's all-or-nothing door and its rationale ("silently rewriting a section or an embedded T1 bundle would break the very hash chain the artifact exists to prove"); this is the section the PR must revise. Exit-code table `:183` ("the build refuses the material — secrets…") and `README`/`docs/README.md:56` also describe the door.

---

## 3. Operator config idiom (how rules would be declared)

Three precedents, in the repo's own idioms:

1. **Repeatable CLI options parsed at the door** — `paa attest build` already takes `--command`, `--test-command`, `--approval kind:id:decision[:note]` (repeatable, parsed by `_parse_approval` with `typer.BadParameter` refusals, `cli/attest.py:73-91, 135-161`). An inline `--redact <spec>` flag follows this exactly.
2. **A versioned TOML policy file with a strict loader** — the repository policy file (ADR-0057): `.paa/policy.toml`, `REPO_POLICY_VERSION = "paa-repo-policy/1"` (`ledger/repo_policy.py:86`), stdlib `tomllib`, **named refusals for unknown keys/types/oversize** (`:16-38`), one-pass all-reasons refusal (`RepoPolicyRefusal :164-181`), `MAX_POLICY_FILE_BYTES = 1_048_576` read bound (`:119-125`), and a canonical-payload **digest** for signing (`repo_policy_digest`, `:247`; the mandate already carries a policy digest — `report/model.py:710-717` item 4). This is the strongest precedent for "explicit, versioned rules + digest in the signed summary".
3. **pydantic-settings** (`config.py:1390-1400`, `env_prefix="PAA_"`, nested `__`): operator runtime knobs — but there is **no `AttestSettings` today**; `build_bundle` touches settings only for `home` and `.policy` (`bundle.py:638, 862`). Attest is a one-shot CLI op; the artifact must carry the *rules themselves* (or their digest), which argues for file/flag, not env-only config.

**Recommendation:** `--redaction-rules <path>` (TOML file, repo-policy-loader idiom: version tag, closed vocabulary, named refusals, byte bound, digest) **plus** optional repeatable inline `--redact <id>:<target>:<pattern>` for single-rule cases. Both funnel into one parsed rule model passed to `build_bundle(redaction_rules=...)`; the recorder/improve callers keep the default (no rules).

---

## 4. Gap analysis per acceptance criterion

| # | Acceptance criterion | Today | Gap → where the fix lands |
|---|---|---|---|
| 1 | Rules explicit, versioned, included in the signed manifest or a signed redaction summary | Nothing: no rule concept anywhere (`_SECRET_PATTERNS` is a hardcoded tuple, `bundle.py:105-118`); spec requires it (§2.5) | New versioned rule model + rules payload digest; summary inside the signed manifest (vehicle choice §5.3) |
| 2 | Redaction runs before hashing/signing, consistently across transcripts, command output, diffs, other evidence | Refusal (not redaction) at 5 scan sites after content exists, before store.put — the insertion seams exist (§2.3) but only as refusals; embedded observe-bundle transcripts are stored as raw bytes (`bundle.py:532-533`) | One deterministic engine invoked at each seam; embedded-bundle inner-digest wrinkle must be disclosed (§5.4) |
| 3 | Artifact records redacted/omitted evidence + warning; absence ≠ proof no activity | `BuildResult.warnings` / verifier warnings exist and the §6.3 machine turns warnings into `VERIFIED_WITH_WARNINGS` (exit 3, `verify.py:579-580`; `cli/attest.py:53-60`) — but no redaction concept to warn about; git-honesty caveats are the exact precedent (signed in the diff section, re-read by the verifier, `verify.py:945-958`) | Signed redaction summary + a verifier-emit­ted warning quoting it (spec language "absence is not silently treated as proof of no activity") |
| 4 | Canary secret absent from every blob, manifest field, report, console error | Canary/no-echo discipline exists in adjacent suites (§5.5) but nothing covers a *redacted* build end-to-end | New canary matrix over build+verify+pr doors scanning every byte of the bundle dir |
| 5 | Without an explicit rule, fail-closed secret detection remains | `_refuse_secrets` at 5 sites, pinned by 6+ tests (§2.2) | Default no-rules path must be byte-identical; order redact→scan so uncovered secrets still refuse |

---

## 5. Recommended plan (exact files/functions)

### 5.1 New module `src/paa/attest/redaction.py` — the versioned rule model + engine (producer side)

- Constants: `ATTEST_REDACTION_RULES_VERSION = "paa-attest-redaction-rules/1"` (the `REPO_POLICY_VERSION` spelling, `repo_policy.py:86`); `MAX_RULES_FILE_BYTES` (the `MAX_POLICY_FILE_BYTES` idiom, `:125`); closed target vocabulary `RULE_TARGETS = ("goal", "requester", "argv", "git-status", "git-diff", "commits-since", "observe-bundle", "extra-evidence", "approval-note")` — each names one of the five scan seams (§2.2), so "transcripts, command output, diffs" are all covered by construction.
- `@dataclass(frozen=True, slots=True) RedactionRule {id, target, pattern, replacement}` — mirrors `Approval`'s constructor-validation idiom (`bundle.py:278-306`): refuse empty id, target outside the vocabulary, `re.error` (compile the regex at parse), a replacement that itself matches `_secret_findings`, a duplicate id.
- `RedactionRules` container + `load_redaction_rules(path)` (TOML, `tomllib`, unknown-key/oversize refusals, one-pass `RepoPolicyRefusal`-style error listing) + `rules_digest()` (canonical-JSON SHA-256, the `repo_policy_digest` idiom `repo_policy.py:247`).
- `apply(rules, target, text) -> tuple[str, tuple[RedactionAction, ...]]` — deterministic (rules applied in file order), stdlib `re` only, **never touches disk** (source-workspace boundary §7).
- Keep the module lean (format-level imports only) so `paa.attest.verify` may import the summary shape without dragging the producer's world (`format.py:1-11` discipline).

### 5.2 `src/paa/attest/bundle.py` — engine step before hashing (all five seams)

`build_bundle(..., redaction_rules: RedactionRules | None = None)`. At each seam: apply rules → collect actions → `_refuse_secrets` on the redacted text (fail-closed preserved). Accumulate `redaction_actions` and, at the end, build the **redaction summary** and (a) put it where §5.3 decides, (b) append a build-time warning to `BuildResult.warnings` (`bundle.py:984-996` idiom). Determinism keeps `test_the_chain_root_is_deterministic_across_rebuilds` green and extends it ("same rules → same root").

### 5.3 Signed redaction summary — vehicle choice (the one real design decision)

| Vehicle | Signed? | Old-verifier compat | Notes |
|---|---|---|---|
| **(A) Additive key in a section payload** (e.g. `mandate["redaction"]`) | yes — via section digest+chain+signature | **yes** — "The verifier checks digests and the chain, not the mandate's key set, so an older verifier still verifies this bundle" (`bundle.py:878-884`, the `isolation` precedent) | Least format-intrusive; the summary is a run-context fact like isolation; verifier reads it from `parsed_sections` (`verify.py:710-716`) for the warning |
| (B) Top-level `redaction` key in `signed_header` | yes | **no** — the verifier recomputes the header from an explicit key list (`verify.py:817-830`); an old verifier would omit the key → `signed_over` mismatch → INVALID. Same accepted-skew as when `blobs`/`notes` became signed (`verify.py:824-826`) | Most manifest-visible; requires the lockstep verifier list update in the same PR |
| (C) Nested under `notes` (already a signed mapping, passed through wholesale at `verify.py:828`) | yes | **yes** — zero verifier change | `notes` is display-ish metadata (`bundle.py:955-959`); stuffing structured omission accounting there is a stretch |

**Recommendation: (A)** — mandate-section additive key `redaction` (zero verifier-skew, spec-compliant "signed redaction summary"), with (B) as the documented alternative if maintainers prefer top-level visibility. The chain door's fixed six-section order (`verify.py:772-779`, `SECTION_ORDER` `format.py:49-56`) rules out a seventh section — that is a `/2` format, not this PR.

### 5.4 Summary shape (what reviewers read; the omission accounting)

```jsonc
// rides mandate section (vehicle A), signed via digest/chain/signature
"redaction": {
  "v": 1,
  "rules_version": "paa-attest-redaction-rules/1",
  "rules_sha256": "<digest of canonical rules payload>",       // repo_policy_digest idiom
  "rules": [ {"id": "gh-tokens", "target": "argv", "pattern": "ghp_[A-Za-z0-9]{20,}"} ],
  "actions": [ {"rule_id": "gh-tokens", "target": "argv",
                "where": "commands entry 2", "count": 1,
                "bytes_before": 41, "bytes_after": 18} ],
  "claims_lost": [
    "the diff text no longer byte-matches `git diff HEAD` for this workspace",
    "an embedded observe bundle's transcript was redacted: its internal transcript sha256 describes pre-redaction text; exit_code/command_green claims cannot be re-derived from the stored bytes"
  ]
}
```

**The embedded-bundle wrinkle (must be explicit):** observe bundles are stored as raw file bytes (`bundle.py:532-533`) and their transcripts carry inner digests (`observe/bundle.py:322-328`). Redacting inside them means the stored blob differs from the on-disk original and inner digests describe pre-redaction text. The engine must redact within JSON string values (walk the parsed object, keep JSON valid — the verifier re-parses embedded bundles for `_derive_state`, `verify.py:557-573`) and record the mismatch as a `claims_lost` entry. Never silently rewrite the embedded artifact's self-digests.

### 5.5 Warning emission + canary test matrix

- **Verifier:** `verify.py` reads the summary from `parsed_sections["mandate"]["redaction"]` and appends a warning in the `:917-958` block (the git-notes precedent) — e.g. `"evidence was redacted under rules paa-attest-redaction-rules/1 (N actions across targets T…): absence is not proof no activity occurred"`. Any warning ⇒ `VERIFIED_WITH_WARNINGS`/exit 3 (`verify.py:579-580`, `cli/attest.py:53-60`) — a redacted bundle must never read as a plain green VERIFIED.
- **Report:** `report/model.py:795-799` item 10 already joins verifier warnings into the §6.2 report (provenance "signed") — the warning rides the report, the `--json` payload (`cli/attest.py:436`), the human door (`:494-500`), the build door (`:277-283`) and the PR body (`:565` → `render_markdown`) with no report-layer change needed.
- **Canary test matrix (new `tests/attest/test_redaction.py`), following the repo's exact style:** assemble secret shapes at runtime from halves so no secret-shaped literal sits in the file's own bytes (`tests/backup/test_no_secrets.py:31-34`); one `assert_canary_absent`-style helper for every assertion (`tests/coder/test_secret_hygiene.py:95-106`); scan **every byte of every file** under the bundle dir via `rglob("*")` with a positive control so the scan is non-vacuous (`tests/backup/test_no_secrets.py:98-111`). Matrix rows: canary in (a) diff line, (b) asserted argv, (c) embedded observe-bundle transcript, (d) extra-evidence bytes, (e) observed command row — each built **with** a matching rule, then assert the canary absent from: every blob, every manifest field (incl. `notes`/summary), `verify --json`, verify console, `paa attest pr` body, build console, and any refusal text. Companion pins: no-rules build still refuses each row (fail-closed intact); rules+remaining-secret still refuses; summary present+signed; warning ⇒ exit 3; workspace file bytes unchanged (never rewrite source).

---

## 6. Risks & conventions

- **Tooling:** ruff (E,F,I,UP,B,SIM,RUF,ASYNC,S; line-length 100) and mypy **strict** (`pyproject.toml:146-209`); `disallow_untyped_defs` everywhere in `src`. New module must be fully typed; regex is stdlib — **no new dependencies** (repo rule: stdlib `tomllib`, `repo_policy.py:5`).
- **README status block:** generated by `scripts/status.py` (markers in README.md; `--check` in CI) — adding source/test files requires `python scripts/status.py --write` (`scripts/status.py:2-7`).
- **Conventions tests:** `tests/conventions/test_attest_collection_guard.py` pins the attest conftest skip shape (don't touch `tests/attest/conftest.py`'s collection hook); `tests/conventions/test_docs_references.py` — `PINNED_ANCHORS` (`:131-189`) has **no attest pins**, but in-graph citations will shift when lines move: `docs/modules/improve.md:40` cites `attest/bundle.py:521` and `docs/README.md:56` cites `src/paa/cli/attest.py:124` — re-point them in the PR; markdown links checked by `tests/conventions/test_markdown_links.py`; docssite gates (`tests/docssite/test_gate.py`) must stay green after docs edits.
- **Fail-closed default:** all six existing secret-refusal pins (`tests/attest/test_bundle.py:370-505`, `test_cli.py:291-306`) must pass unchanged; add the explicit no-rules-byte-identical pin.
- **Blast radius:** `tests/attest/` (`test_bundle.py` 766 ln — TestTheFormat/TwoPhaseWrite/Refusals/SecretDoors/RecorderDoor/RebuildGuard/KeyFile/IsolationFact; `test_cli.py` 1023 ln; `test_verify.py`; `test_report_states.py` — state precedence incl. the warnings⇒exit-3 arm; `test_hostile_classes.py`), `tests/recorder/test_record.py` (recorder build path), `tests/backup/test_no_secrets.py` (attest-corpus interaction), `tests/improve/` (attest caller). Docs to revise: `docs/interfaces/attested-bundle-spec.md:211-220` (+ exit table `:183`, flags docs), `docs/README.md:56`, `README.md` (status block), optionally `docs/NEW_PRODUCT_SPEC.md` no (spec is the asker). 
- **Determinism:** rule application order fixed by file order; summary actions sorted by (rule_id, target, where); keeps the chain-root determinism pin (`test_bundle.py:157-168`) meaningful.

## 7. Scope boundary

- **Never rewrite the source workspace:** the engine transforms only in-memory text destined for blobs/sections; workspace files, `.git`, observe-bundle source files and the signing key are untouched. The diff section's `manifest.files` digests keep describing the real workspace (hashes never leak values, §2.2). A canary pins workspace bytes unchanged post-build.
- **No weakening of `_refuse_secrets`:** patterns, sites and message discipline (never echo the value) stay; redaction only *precedes* the scan. A secret not covered by any rule still refuses.
- **No blanket auto-redaction:** no rules ⇒ no transformation ⇒ byte-identical bundle (pinned). Auto-derived rules from `_SECRET_PATTERNS` are explicitly out — the §11.7 owner decision ("which classes are excluded") stays an operator act, per ADR-0058's owner-confirms posture.
- **Not in scope for /1:** a seventh section (chain-order break, `verify.py:772-779`), post-signing edits, or rewriting embedded bundles' internal digests to "make them consistent".

## 8. Open questions

1. **Summary vehicle:** mandate-section additive key (A, zero skew) vs top-level signed key (B, manifest-visible, old-verifier skew accepted as with `blobs`/`notes`). Recommend A; confirm with maintainer.
2. **Embedded observe-bundle transcripts:** redact-and-disclose (recommended, `claims_lost` records the inner-digest break) vs refuse-to-redact-inside-embedded-bundles in v1 (operator rebuilds the observe run). The issue's "transcripts" wording implies redact-and-disclose.
3. **Rules source of truth for the recorder/improve callers:** CLI flag only for v1 (recorder gets rules how — a `--redact` passthrough on `paa record run`, or none until asked)? Default: none (byte-identical).
4. **Rule grammar v1:** regex-only with fixed literal replacement (recommended — deterministic, stdlib); capture-group interpolation and per-field JSONPath-style targets deferred to `/2` of the rules vocabulary.
5. **`ATTEST_TOOL_VERSION`/schema versioning:** summary carries its own `"v": 1`; the bundle schema stays `paa-attest-bundle/1` (additive key only) — confirm maintainers agree the additive section key does not need a format bump.
