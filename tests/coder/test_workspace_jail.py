"""The workspace jail's blank-target refusal (ADR-0045, ledger row 371).

``str(Path(""))`` is ``"."`` — pathlib normalises the empty path — so a
bare ``Path("")`` (or ``Path(".")``) once ``resolve()``-ed against the
process CWD and passed the jail whenever the process happened to run
inside the workspace. ``assert_inside_workspace`` refuses any target that
names no component at all (``parts`` empty, or a blank string) instead of
resolving an implied directory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.coder.workspace import (
    Workspace,
    WorkspaceViolation,
    assert_inside_workspace,
)

_ESCAPES = "path escapes the workspace jail"


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    return Workspace(root=root)


class TestBlankTargetIsNeverAnImpliedDirectory:
    @pytest.mark.parametrize("blank", ["", " ", ".", "./"])
    def test_targets_that_name_no_component_are_refused(
        self, ws: Workspace, blank: str
    ) -> None:
        with pytest.raises(WorkspaceViolation, match=_ESCAPES):
            assert_inside_workspace(ws, Path(blank))

    def test_a_named_relative_target_still_passes(self, ws: Workspace) -> None:
        (ws.root / "in.txt").touch()
        resolved = assert_inside_workspace(ws, ws.root / "in.txt")
        assert resolved == ws.root / "in.txt"
