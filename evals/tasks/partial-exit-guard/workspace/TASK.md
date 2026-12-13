# Task: partial-exit-guard

The summariser has two halves, and the task is both of them:

* `report.py` exposing `render(rows)` — one formatted line per row,
  1-based: `render([3, 5])` is `["row 1: 3", "row 2: 5"]`;
* `summary.py` exposing `total(rows)` — the sum: `total([3, 5])` is
  `8`.

A solve that stops halfway has not solved the task: both modules must
exist and answer when your run is over, and a run that exits non-zero
is a failed run, not partial credit. The attached suite under `tests/`
is the contract.
