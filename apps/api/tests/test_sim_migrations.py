"""The migrations of the recruiter-simulation fixes go up and down, and leave existing rows alone.
Run inside a transaction that is rolled back, so the test database is unchanged."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
# (file, table, columns it adds), oldest first
ADDS = [
    ("c3e9a1d75f20_candidate_pay.py", "candidates", {"pay"}),
    ("d1f4b8c26a93_client_replies.py", "role_review_responses", {"reply", "reply_state", "replied_at", "settled_at"}),
    ("d1f4b8c26a93_client_replies.py", "role_review_links", {"application_ids", "show_pay"}),
    ("f3b7c1e85d29_role_client.py", "hiring_goals", {"client_name", "client_named"}),
    ("a7d2c4f91e36_requirement_order.py", "candidate_characteristics", {"position"}),
    ("b8e3f5a2c914_timeline_actor.py", "timeline_events", {"actor"}),
]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name[:-3], VERSIONS / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name, table, columns", ADDS)
async def test_up_and_down(engine, name, table, columns) -> None:
    module = _load(name)

    def check(conn) -> None:
        held = lambda: {c["name"] for c in inspect(conn).get_columns(table)}  # noqa: E731
        before = held()
        assert columns <= before
        with Operations.context(MigrationContext.configure(conn)):
            module.downgrade()
            assert held() == before - columns
            module.upgrade()
        assert held() == before

    async with engine.connect() as conn:
        tx = await conn.begin()
        try:
            await conn.run_sync(check)
        finally:
            await tx.rollback()


async def test_role_closed_email_up_and_down(engine) -> None:
    """One more kind of message: going down removes only those, and the old rule is back."""
    module = _load("e2a6d9f41b07_role_closed_email.py")

    def check(conn) -> None:
        def rule() -> str:
            return next(c["sqltext"] for c in inspect(conn).get_check_constraints("candidate_messages")
                        if c["name"] == "candidate_messages_kind_check")

        def indexes() -> set[str]:
            return {i["name"] for i in inspect(conn).get_indexes("candidate_messages")}

        assert "role_closed" in rule() and "uq_candidate_messages_one_role_closed" in indexes()
        with Operations.context(MigrationContext.configure(conn)):
            module.downgrade()
            assert "role_closed" not in rule() and "acknowledgement" in rule()
            assert "uq_candidate_messages_one_role_closed" not in indexes()
            module.upgrade()
        assert "role_closed" in rule() and "uq_candidate_messages_one_role_closed" in indexes()

    async with engine.connect() as conn:
        tx = await conn.begin()
        try:
            await conn.run_sync(check)
        finally:
            await tx.rollback()
