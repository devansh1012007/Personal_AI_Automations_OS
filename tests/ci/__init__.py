"""The CI-surface tests: the P1.1 GitHub Action's shape and its verdict logic.

T-011 (spec P1.1, NEW_PRODUCT_SPEC.md:284-292). Three modules:

* :mod:`tests.ci.test_workflow_shape` — the house structural-grep lint over
  ``.github/workflows/bundle-verify.yml`` and
  ``.github/actions/paa-verify/action.yml`` (no yaml library is a dependency
  of this repo, so these are raw-text assertions, mirroring
  ``tests/deployment/test_version_axes.py``'s pattern — no new dependency is
  added);
* :mod:`tests.ci.test_binding_check` — the unit tests over the action's
  self-contained verdict/binding script (match → 0; every hostile report
  class → non-zero with its named reason);
* :mod:`tests.ci.test_summary` — the check-summary writer's escaping and
  bounding units;
* :mod:`tests.ci.test_action_steps` — the composite action's bash refusal
  gates (trust material, missing bundle, pin shape) extracted from
  ``action.yml`` and executed for real: the fork-PR trust-missing refusal is
  proven by running the gate, not by grepping it.
"""
