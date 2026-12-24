"""TREV R-W3-005: the crash *before* the first boundary mark.

The interruption matrix covers every *durable boundary* (journal marks, per-
item placements, mid-transaction); the window before the first mark —
between the journal's ``O_EXCL`` creation and the ``manifest`` mark, i.e.
inside the empty-install gate — is code-handled (importer.py's
``except BaseException`` deletes a fresh, zero-phase journal on the way out,
so the re-run re-gates from scratch) but was not test-pinned. This file pins
that window: the crash leaves no journal residue, and the re-run converges
to exactly the reference state.

State capture is the matrix file's own ``_capture_state`` (imported, not
copied) so the convergence claim is the identical machinery.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.backup.conftest import reset_to_booted_empty
from tests.backup.test_interrupted_import import _capture_state

from paa.backup.importer import JOURNAL_PATH, import_backup
from paa.config import get_settings


class _Interrupted(RuntimeError):
    """The injected crash — distinct from every refusal the door raises."""


@pytest.fixture
def backup_of_seeded(seeded_home, tmp_path: Path) -> Path:
    from paa.backup.exporter import export_backup

    out = tmp_path / "seeded-backup"
    export_backup(get_settings(), out)
    return out


async def test_a_crash_between_journal_creation_and_the_manifest_mark(
    paa_home: Path,
    seeded_home,
    backup_of_seeded: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Journal created, gate running, no boundary marked yet: the crash's
    only residue (the journal) is deleted on the way out, the target is
    still empty, and the re-run re-gates and converges exactly."""
    from paa.backup import importer

    await reset_to_booted_empty(paa_home)
    reference = await import_backup(get_settings(), backup_of_seeded, batch_size=2)
    assert reference.ok, reference.chain_problems
    reference_state = await _capture_state(paa_home)

    # The crash: inside the empty gate, after the journal was created.
    await reset_to_booted_empty(paa_home)
    armed = True
    real_gate = importer._gate_empty_install

    async def crashing_gate(db, settings, manifest) -> None:
        if armed:
            raise _Interrupted("journal created; the gate never marked 'manifest'")
        return await real_gate(db, settings, manifest)

    monkeypatch.setattr(importer, "_gate_empty_install", crashing_gate)
    with pytest.raises(_Interrupted):
        await import_backup(get_settings(), backup_of_seeded, batch_size=2)
    armed = False  # the machine restarted; the fault is gone

    # Fresh journal, zero phases: the journal it created goes with the
    # crash — the target carries no residue of the interrupted import.
    assert not (paa_home / JOURNAL_PATH).exists()

    # The re-run is a first import again (re-gated from scratch) and
    # converges to exactly the reference state.
    report = await import_backup(get_settings(), backup_of_seeded, batch_size=2)
    assert report.ok, report.chain_problems
    assert report.ledger_rows == len(seeded_home.events)
    assert await _capture_state(paa_home) == reference_state
    assert not (paa_home / JOURNAL_PATH).exists()
