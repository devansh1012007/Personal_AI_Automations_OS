# Brief — W2-IMPL-01 (implementer, DEEP) · wave 2 · run 20261215-p1-make-undo-real

## 1. Role and mission
Complete D1 option A (T-103 = plan P-103): the coder's shell tool now captures a pre-call workspace manifest (landed in Wave 1); you add the POST-run drift side — compare the post-call manifest to the pre-call hash, and on drift attach the `workspace_drift` effect (compensation RESTORE_SNAPSHOT referencing the pre-call snapshot) to the journaled call, so `paa rollback` can restore coarse shell mutations and plain rollback reports them unreversed. Failure looks like: drift effects minted for read-only shells (false positives), the snapshot backup never written (unrestorable), or double-counting with the file tools' own effects.

## 2. Required reading (in this order)
1. `templates/STANDING-ORDERS.md` (binding) + `docs/agent-ops/archive/20261215-p1-make-undo-real/00-mission.md`
2. Build spec: `reports/w0-investigation/W0-INV-01-coder-effects.md` §3 IN FULL (the D1-A design, the measured costs, the workspace_drift kind + RESTORE_SNAPSHOT action, the interplay rules) + §1.6 (the crash windows)
3. The LANDED Wave 1 state (read the current code first — it changed): `src/paa/coder/shell_tools.py` (the pre-call capture), `src/paa/coder/loop.py` (the ctx seam, frozen-ctx replace rule), `src/paa/effects/spec.py` (WORKSPACE_DRIFT/RESTORE_SNAPSHOT), `src/paa/effects/files.py` (apply_snapshot_compensation + where the backup tree is written), `src/paa/ledger/recovery.py` (the sweep carry), `reports/w1-improve/IMPR-01.md` (the deferred list + disclosures — absorb what is yours)
4. Tests: `tests/coder/` (the journal/producer tests from Wave 1), `tests/effects/`
5. Report template + addendum; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria
1. Post-call manifest comparison: after each shell call completes (and before COMPLETED's payload is written), hash the workspace again; if the hash differs from the pre-call `workspace_manifest_hash`, mint the `workspace_drift` EffectSpec (owner = this call; compensation = RESTORE_SNAPSHOT with manifest_ref/hash from the pre-call capture; path=None per the v2 invariant table) and set it via the frozen-ctx replace rule. Read-only shells (no drift) mint nothing.
2. The snapshot backup: verify the pre-call capture writes the backup tree (`manifest.backup(...)` at `<paa-home>/workspace-backups/<effect_id>`) — if Wave 1 captured the manifest WITHOUT the backup tree, add it at capture time (the payload never carries absolute paths; the deterministic backup-dir rule from the build spec §2.2).
3. Plain `paa rollback` reports the drift effect unreversed (the machinery exists post-W1-FIX-02 — `STATUS_UNREVERSED`; verify the walk surfaces it with its owner); `--coarse` EXECUTES `apply_snapshot_compensation` (the CLI flag itself is W2-IMPL-02's — you provide the effect + compensation that make it possible; coordinate via the build spec's contract, no cli/main.py edits for you).
4. Fail-first tests (capture RED verbatim, then GREEN): a shell call that creates a file mints a drift effect with a restorable snapshot; a read-only shell mints none; a deleted-file shell call mints drift; the snapshot backup exists and `apply_snapshot_compensation` restores a post-shell tree to the pre-call manifest (remove_extraneous); the crash-window case (kill after PROPOSED with drift effect, before COMPLETED) settles via the sweep with the effect carried.
5. Overhead measurement (acceptance-7 rule): report the measured per-shell-call cost of pre-capture + post-compare on the synthetic workspace (200 files) — the Wave 0 number was 17.5 ms; re-measure end-to-end with your changes and record.

Acceptance: scoped `pytest tests/coder tests/effects -q` green ×2; ruff/mypy clean; docs/modules/effects.md's shell section is W2-IMPL-03's — do not edit it; your report documents the behavior truthfully for the matrix.

## 4. Ownership
WRITE-SET: `src/paa/coder/shell_tools.py`, `src/paa/coder/loop.py`, `tests/coder/`, your report, COMMS one-liners. READ-ONLY: `src/paa/cli/main.py` (W2-IMPL-02), `src/paa/effects/**` (landed; read + consume), `README.md` (W2-IMPL-03), everything else. No push/fetch; explicit-path commits; trailers Task: T-103 / Agent: W2-IMPL-01 / Wave: 2.

## 5. Parallel siblings
W2-IMPL-02 owns cli/main.py + effects/files.py + config.py + tests/cli + tests/effects; W2-IMPL-03 owns the guard test + README prose + docs/modules/effects.md. Zero overlap with you. If a scoped test fails from their mid-wave edits: wait, retry once, post FINDING.

## 6. Traps
- Do not mint drift effects for calls the file tools already covered (a shell that runs `rm file` is drift; the coder's delete TOOL is a file_delete effect — different paths, no double-mint).
- Frozen-ctx replace, never in-place edits (loop.py rule).
- The sweep must settle an interrupted drift PROPOSED exactly once (window-2 carry already carries effects — verify your kind rides it).
- Read the LANDED code first; the Wave 1 recovery changed shapes (e.g. capture may already write the backup tree — verify, don't duplicate).
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
