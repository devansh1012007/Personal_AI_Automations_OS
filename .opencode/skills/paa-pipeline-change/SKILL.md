---
name: paa-pipeline-change
description: Use when adding or changing a pipeline, its declaration or capability ask, the registry, a conformance runner, the facade, or the paa-pipeline wire protocol.
---

# Pipeline platform changes

## Where the pieces live

- `pipelines/base.py` - `Pipeline`, `CapabilityFacade`, `CapabilityToken`/
  `CapabilitySet`, `compute_grants`, divergence and unknown-outcome errors, and the
  frozen `PIPELINE_PROTOCOL` constant.
- `pipelines/builtin.py` - `PipelineHost`, `BuiltinPipelineFacade`, and the built-in
  pipelines' stages.
- `pipelines/registry.py` - `DEFAULT_PIPELINE`, `CODING_FALLBACK_PIPELINE`, and the one
  place that answers "which pipelines exist".
- `pipelines/slots.py` - the declarations; `pipelines/overlay.py` - local overlays.
- `pipelines/conformance.py` - the six-check standard and `NAMED_CONFORMANCE_RUNNERS`,
  which is the one contract shared by `paa pipeline test`, the console, and the tests.
- Installed packages execute in `pipelines/sandboxed.py` (a subprocess speaking
  `--paa-args` JSON in / JSON out) or over the RPC host - **installed code is never
  imported into this process**.

## Rules a change must hold

- **Declare, then ask.** A pipeline declares its capabilities; the host grants from the
  mandate with `compute_grants`. A worker that was not granted a call is refused.
- `sub_run` composition halves the remaining budget: tokens/wall_s/calls
  `max(1, remaining // 2)`, `max_sub_runs` `remaining // 2` with no floor (0 means may
  not compose), `None` stays `None`, depth is capped at `MAX_COMPOSITION_DEPTH`, and a
  cycle in the name stack is refused.
- A mutating call needs the journal entry before the side effect; an unknown outcome is
  refused before anything executes again (the D-6 check).
- Resume is host-side call-journal replay with divergence detection
  (`PipelineDivergedError`), never re-execution of a recorded call.
- **No new EventType for pipeline runs.** They ride `PIPELINE_RUN_*` and
  `PIPELINE_CALL_*` on their own lineage (the ADR-0046 pricing rule).
- The protocol is frozen at `paa-pipeline/1` (ADR-0055): one wire, three users
  (in-process facade, sandboxed runner, RPC host). Additive-only within the major;
  a breaking change is a new major, not an edit.
- Overlays only ever tighten (ADR-0052). A widening is rejected by the loader, by name.

## The tests and doors

- Register the conformance runner in `NAMED_CONFORMANCE_RUNNERS` and keep all six
  checks green (or an honest, pinned n/a row - never a silent pass).
- Both doors: `paa pipeline run <name>` and the CLI entry the feature owns
  (`paa pipeline install/publish/test/trace` as applicable). Door parity is pinned;
  the shared runner does not grow pipeline-specific flags.
- Registry pins live in `tests/pipelines/test_registry.py`. Counts are derived from
  `BUILTIN_DECLARATIONS`, never hardcoded - adding a pipeline must not break a test by
  design.
- Update `docs/modules/pipelines.md` (and `docs/modules/authoring.md` for the authoring
  surface) when behavior changes.
