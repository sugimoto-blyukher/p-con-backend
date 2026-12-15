from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from starlette.requests import Request

from app.api.dependencies import get_hat_store
from app.core.models import HatState
from app.core.state import HatStateStore
from app.main import create_app


def test_register_update_and_remove_hats() -> None:
    store = HatStateStore()
    assert store.list_all() == []
    assert store.get("first") is None
    assert store.remove("first") is False
    with pytest.raises(KeyError):
        store.update(HatState(hat_id="first"))

    first = store.register("first")
    assert first == HatState(hat_id="first", connected=False, last_seen_at=None)
    assert store.get("first") == first
    second = store.register("second")

    first.connected = True
    first.last_seen_at = datetime(2026, 12, 7, 9, tzinfo=timezone(timedelta(hours=9)))
    updated = store.update(first)
    assert updated.last_seen_at == datetime(2026, 12, 7, tzinfo=UTC)
    assert updated.last_seen_at.tzinfo is UTC
    assert store.register("first") == updated
    assert store.list_all() == [updated, second]

    assert store.remove("first") is True
    assert store.get("first") is None
    assert store.list_all() == [second]


def test_invalid_state() -> None:
    with pytest.raises(ValidationError):
        HatStateStore().register("")
    with pytest.raises(ValidationError):
        HatState(hat_id="hat", last_seen_at=datetime(2026, 12, 7))


def test_store_does_not_expose_mutable_references() -> None:
    store = HatStateStore()
    state = store.register("hat")
    returned = store.update(state)
    fetched = store.get("hat")
    assert fetched is not None

    for external in (state, returned, fetched, store.list_all()[0]):
        external.hat_id = "changed"
        external.connected = True

    assert store.list_all() == [HatState(hat_id="hat")]


def test_apps_have_independent_stores_before_startup() -> None:
    first_app = create_app()
    second_app = create_app()
    first = get_hat_store(Request({"type": "http", "app": first_app}))
    second = get_hat_store(Request({"type": "http", "app": second_app}))

    first.register("hat")
    assert second.list_all() == []
