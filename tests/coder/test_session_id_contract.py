"""The session id composes the transcript path — it must be one path component.

A caller-supplied id (the CLI passes ``--resume`` verbatim) is joined into
``{transcript_dir}/{id}.jsonl`` and the directory is created with
``parents=True``, so an id carrying separators would compose — and create —
paths outside the transcript dir. ``Session.__init__`` refuses such ids at
construction instead of sanitising them silently (a renamed transcript would
orphan the resume it was asked for).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.coder.session import Session


class TestSessionIdIsASinglePathComponent:
    @pytest.mark.parametrize("bad", ["../evil", "a/b", "..", ".", "sub/../x"])
    def test_ids_carrying_separators_or_dots_are_refused(
        self, tmp_path: Path, bad: str
    ) -> None:
        with pytest.raises(ValueError, match="single path component"):
            Session(bad, transcript_dir=tmp_path)

    def test_generated_and_plain_ids_still_write_their_transcript(
        self, tmp_path: Path
    ) -> None:
        s = Session("plain-id", transcript_dir=tmp_path)
        s.user("hi")
        assert (tmp_path / "plain-id.jsonl").exists()

        generated = Session(transcript_dir=tmp_path)  # uuid4().hex always passes
        assert generated.session_id
        generated.user("hi")
        assert (tmp_path / f"{generated.session_id}.jsonl").exists()
