# observe-demo — the `paa observe` done-when artifact (W7-C7.1)

`paa-observe-demo-bundle.json` is a real **T1 observation bundle**
(`paa-observe-bundle/1`), not an illustration: it is the exact JSON the
`paa observe` CLI wrote to `$PAA_HOME/observe/<run-id>/bundle.json`
during the Wave 7 C7.1 acceptance run, copied here verbatim as the
worked example of what the observer leaves behind. The format it obeys
is [docs/interfaces/observe-bundle.md](../../docs/interfaces/observe-bundle.md);
the command door is `paa observe -- <cmd>` (see the README's observe
line). The audit verified this file matches `ObserveBundle.to_json()`
key-by-key against the emitted schema (docs/Audit/agent-19-observability.md).

## What was observed

The bundle's own `run` block is the authoritative record; nothing here
is inferred beyond it:

* **the command** (`run.command`) — a one-shot "fake harness":

  ```bash
  python -c "import pathlib, sys;
  pathlib.Path('made-by-harness.txt').write_text('created under observation');
  pathlib.Path('existing.txt').write_text('modified under observation');
  pathlib.Path('README.txt').unlink();
  print('fake harness: stdout line one');
  print('fake harness: stderr line one', file=sys.stderr)"
  ```

  It creates one file, rewrites one file, deletes one file, and prints
  one line each to stdout and stderr — small enough to verify by hand
  against every section of the bundle.
* **the workspace** (`run.workspace`) — a throwaway git repo
  (`/tmp/paa-observe-demo-ws-qc090gmb`) seeded with two committed
  files, `README.txt` ("the project under observation") and
  `existing.txt` ("before the harness ran"); both contents are
  recoverable from the bundle's own `git.diff` block. The run left
  `head_before == head_after` (no commits) with a dirty tree.
* **the outcome** (`child`, `classification`) — clean exit 0 after
  ~51 ms under the subprocess sandbox (`PROCESS` isolation), 1
  created / 1 modified / 1 deleted in the manifest diff, and
  `classification.state = "clean_exit"` with `resume = "none"` and
  `recoverable = false`, exactly as the format pins them.

## Regenerating it

The demo is reproducible from a clean checkout with the dev venv
active (`pip install -e ".[dev]"`):

```bash
# 1. a scratch git workspace with the two seed files
ws=$(mktemp -d /tmp/paa-observe-demo-ws-XXXXXX)
cd "$ws" && git init -q
printf 'the project under observation\n' > README.txt
printf 'before the harness ran\n'       > existing.txt
git add . && git commit -qm seed

# 2. observe the same fake harness the recorded run observed
paa observe -w "$ws" -- python -c "import pathlib, sys; \
pathlib.Path('made-by-harness.txt').write_text('created under observation'); \
pathlib.Path('existing.txt').write_text('modified under observation'); \
pathlib.Path('README.txt').unlink(); \
print('fake harness: stdout line one'); \
print('fake harness: stderr line one', file=sys.stderr)"

# 3. the bundle the run left behind (run id printed by the command)
cp "$PAA_HOME/observe/<run-id>/bundle.json" <this-dir>/paa-observe-demo-bundle.json
```

A fresh run agrees on every structural field (schema, phase, the
transcript texts and their sha256s, the manifest diff, the git view,
the classification vocabulary) but not on the per-run values: the
`run_id`, timestamps, durations, `observer_version` and the workspace
path differ by construction. That is the honest reproduction
criterion — the bundle records one run, not a constant.

## Why it lives here

The file was originally committed at the repository root, where it
read as source. It is a generated demo artifact, so it moved under
`examples/` next to the other worked examples (issue #98); the seed
history and the generation story above are the parts that were
missing when it sat at the root. This directory carries no
`pipeline.toml`, so the pipeline registry's local scan skips it
silently, and `pyproject.toml`'s `testpaths = ["tests"]` keeps it
outside the pytest suite.
