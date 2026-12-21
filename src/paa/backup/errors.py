"""Refusal vocabulary for the portable-backup doors (D2, spec §6.1).

Every refusal the export/import/verify doors can raise is a
:class:`BackupRefusal`, so the CLI can print one named message — never a
traceback — and the operator always learns *which* precondition failed and
what to do about it. The class subclasses :class:`~paa.core.errors.PaaError`
because these are the same class of failure every other operator-facing door
in this tree reports: an input the caller supplied (a backup directory, a
manifest version, a tampered artifact) that the tool refuses to act on,
matching the ``refused:`` door conventions the ledger and attest CLIs hold
[VERIFIED src/paa/cli/main.py:423-443, src/paa/cli/attest.py:200-206].
"""

from __future__ import annotations

from paa.core.errors import PaaError

__all__ = ["BackupRefusal", "BackupVerificationError"]


class BackupRefusal(PaaError):
    """A named refusal: the backup door will not proceed, and says why."""


class BackupVerificationError(BackupRefusal):
    """The backup's own payload failed verification (tampering or rot).

    Distinct from :class:`BackupRefusal` so a caller can tell "the operator
    asked for something this build does not do" (exit 2 in the CLI) from
    "the artifact is not what its manifest says it is" (exit 1 in the CLI)
    — the same split the ``paa verify`` front door already holds for
    attested bundles.
    """
