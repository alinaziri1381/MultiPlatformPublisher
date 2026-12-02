from __future__ import annotations

from mpp.core import validate_transition
from mpp.core.state_manager import StateManager


def test_allowed_transitions():
    assert validate_transition("pending", "publishing")
    assert validate_transition("publishing", "published")
    assert validate_transition("publishing", "unknown_result")
    assert not validate_transition("published", "pending")
    assert not validate_transition("unknown_result", "pending")


def test_recover_marks_publishing_as_unknown(app, source_id):
    from mpp.database import Delivery
    from tests.conftest import make_delivery

    claimed = make_delivery(app, source_id, suffix="recover")
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "publishing"
        session.commit()

    manager = StateManager(app.db)
    counts = manager.recover()
    assert counts["publishing_to_unknown"] == 1

    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        assert delivery.status == "unknown_result"
        assert delivery.last_error_code == "INTERRUPTED_BY_RESTART"


def test_global_stop_roundtrip(app):
    manager = StateManager(app.db)
    assert manager.is_global_stop() is False
    manager.set_global_stop(True)
    assert manager.is_global_stop() is True
    manager.set_global_stop(False)
    assert manager.is_global_stop() is False
