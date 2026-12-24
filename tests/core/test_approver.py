from paa.core.approver import asserted_approver


def test_explicit_id_is_labelled_asserted() -> None:
    assert asserted_approver("alice") == {"kind": "asserted", "id": "alice"}


def test_default_is_the_os_account() -> None:
    who = asserted_approver()
    assert who["kind"] == "os-user" and who["id"]
