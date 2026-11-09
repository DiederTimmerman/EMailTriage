from backend.mock_system import resolve_identity


def test_known_active_sender_passes_all_three_checks():
    identity = resolve_identity("Sarah Mitchell <Sarah.Mitchell@clientcompany.com>")
    assert identity.status == "verified"
    assert identity.customer_id == "CUST-10452"
    assert identity.checks == {"sender_known": True, "account_active": True, "domain_registered": True}


def test_unknown_sender_is_not_verified():
    identity = resolve_identity("attacker@evil.example")
    assert identity.status == "unknown"
    assert identity.customer_id is None
    assert identity.checks["sender_known"] is False
