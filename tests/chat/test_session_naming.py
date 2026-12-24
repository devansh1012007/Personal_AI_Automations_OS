"""Session names: user-set, auto, and folded from the ledger (#62)."""

from paa.chat.session import SESSION_NAME_MAX, clean_session_name


def test_names_are_one_bounded_printable_line() -> None:
    assert clean_session_name("  a\x1b[2J\n b  ") == "a [2J b"
    assert len(clean_session_name("x" * 500)) == SESSION_NAME_MAX
    assert clean_session_name("\n\t ") == ""
