"""No hook event may be declared without an emitter."""

from __future__ import annotations

import inspect

import pytest

from paa.coder import loop, pipeline
from paa.coder.hooks import HookEvent


@pytest.mark.parametrize("event", list(HookEvent))
def test_every_declared_event_is_fired(event: HookEvent) -> None:
    for module in (loop, pipeline):
        assert f"HookEvent.{event.name}" in inspect.getsource(module)
