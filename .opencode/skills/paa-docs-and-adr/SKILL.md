---
name: paa-docs-and-adr
description: Use when editing documentation, adding an ADR, or deviating from the RFC in this repository - especially when inserting lines into a cited file or renumbering CLI code.
---

# Docs, citations, and ADRs

## No silent deviations

If the code does something the v4.0 RFC did not ask for, there is an ADR explaining
why, and the source cites it inline as `SPEC DEVIATION (docs/adr/NNNN)`. A deviation
without an ADR is a review failure. The ADR index (`docs/adr/README.md`) is a claim that
a decision was taken, not that a document exists - index-only rows are deliberate
(number reserved, body still to write). Follow the template in that file: Status,
Context, Decision, Consequences.

## A path:line citation is a promise

`tests/conventions/test_docs_references.py` extracts every `path:line` reference from
the markdown in scope and asserts: the path names exactly one file, the line exists,
and the line is not blank. `docs/agent-ops/` and `docs/plans/` are excluded because
they are a run trail and a dated proposal.

The lock cannot see a reference that is wrong without being broken - the line exists,
is not blank, and no longer holds what the sentence claims. That half is human:
**after renumbering, re-read the cited line**, do not just trust the shift.

`PINNED_ANCHORS` in the same checker pins load-bearing citations to the text that must
sit on the cited line. Add an entry when a citation must not drift silently.

## Insert-shift discipline

- Inserting imports or CLI registrations shifts every line below in the file. A
  mechanical remap (old line + inserted count) is only a first pass.
- Re-anchor against the **merged** tree, not against either side of a merge: two
  branches can each re-anchor correctly and still be wrong together.
- A citation that had already rotted before your change stays wrong after a mechanical
  shift. Fix it from the content, not the number.
- Prefer appending registrations at the end of a section to inserting in the middle.

## Documentation truth

- When behavior or an interface changes, update the owning doc in `docs/modules/`,
  `docs/interfaces/`, or `docs/operations/`, plus the README/AGENTS lines that state it.
- AGENTS.md is quoted by line number elsewhere. Add new rules at the end; do not insert
  in the middle.
- README's status block is generated (`scripts/status.py --write`); never hand-edit it.
- Mark stale status honestly rather than carrying a confident sentence you did not
  verify.
