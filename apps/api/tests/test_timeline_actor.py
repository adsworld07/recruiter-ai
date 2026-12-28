"""Who did each timeline entry (Twin-voice brief, 2026-12-20, problem 4).

Every new write names its actor; a write path that forgets fails here, in two
ways: statically (every construction and every helper call in the source names
one) and at runtime (the model refuses to insert a row without one). Older
rows are filled in only where something stored proves who did it."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from tests.test_candidate_journey import reject, seed
from recruiter_ai.domain.models.twin_run import ACTORS, MissingActor, TimelineEvent, TwinRun
from recruiter_ai.domain.models.user import User

SRC = Path(__file__).resolve().parents[1] / "src" / "recruiter_ai"
MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "b8e3f5a2c914_timeline_actor.py"


def _name(call: ast.Call) -> str | None:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _builders() -> dict[str, set[str]]:
    """Every function in the source that builds a TimelineEvent for its callers: {module: {names}}.
    Callers may import one under another name (`event as timeline_event`), so aliases are added."""
    found: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(
                isinstance(n, ast.Return) and isinstance(n.value, ast.Call) and _name(n.value) == "TimelineEvent"
                for n in ast.walk(fn)
            ):
                found.setdefault(str(path), set()).add(fn.name)
    names = {n for ns in found.values() for n in ns}
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name in names and a.asname:
                        found.setdefault("aliases", set()).add(a.asname)
    return found


def test_every_write_path_in_the_source_names_its_actor() -> None:
    builders = _builders()
    helper_names = {n for ns in builders.values() for n in ns}
    assert {"_event", "event", "_timeline"} <= helper_names, helper_names  # the helpers are seen, so the check is real
    missing: list[str] = []
    for path in SRC.rglob("*.py"):
        if path.parent.name == "models":
            continue
        tree = ast.parse(path.read_text())
        builder_bodies = {
            id(n)
            for fn in ast.walk(tree)
            if isinstance(fn, ast.FunctionDef) and fn.name in builders.get(str(path), set())
            for n in ast.walk(fn)
        }
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            name = _name(call)
            if name not in helper_names and name != "TimelineEvent":
                continue
            if name != "TimelineEvent" and not call.args:
                continue  # not a timeline helper call (e.g. a logger's .event())
            kw = {k.arg: k.value for k in call.keywords}
            if "actor" not in kw:
                missing.append(f"{path.relative_to(SRC)}:{call.lineno} {name}(…) without actor")
            elif id(call) in builder_bodies:
                # Inside a helper the actor is passed through, never chosen for its callers.
                if not (isinstance(kw["actor"], ast.Name) and kw["actor"].id == "actor"):
                    missing.append(f"{path.relative_to(SRC)}:{call.lineno} a helper fixes the actor for its callers")
            elif isinstance(kw["actor"], ast.Constant) and kw["actor"].value not in ACTORS:
                missing.append(f"{path.relative_to(SRC)}:{call.lineno} unknown actor {kw['actor'].value!r}")
    assert missing == []


def test_every_helper_takes_the_actor_as_a_required_keyword() -> None:
    for module, names in _builders().items():
        if module == "aliases":
            continue
        for fn in ast.walk(ast.parse(Path(module).read_text())):
            if isinstance(fn, ast.FunctionDef) and fn.name in names:
                kwonly = {a.arg: d for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True)}
                assert "actor" in kwonly, f"{module}: {fn.name} must take actor as a keyword"
                assert kwonly["actor"] is None, f"{module}: {fn.name} must not default the actor"


async def _org_app(client, session_factory) -> dict:
    return await seed(client, session_factory, "Actor Co")


@pytest.mark.parametrize("actor", [None, "", "the twin", "admin"])
async def test_the_database_layer_refuses_a_new_entry_without_a_known_actor(client, session_factory, actor) -> None:
    s = await _org_app(client, session_factory)
    async with session_factory() as ss:
        ss.add(TimelineEvent(organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), title="Something",
                             why="w", sort_key=1, actor=actor))
        with pytest.raises(MissingActor):
            await ss.flush()


@pytest.mark.parametrize("actor", ACTORS)
async def test_each_actor_is_accepted(client, session_factory, actor) -> None:
    s = await _org_app(client, session_factory)
    async with session_factory() as ss:
        ss.add(TimelineEvent(organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), title="Something",
                             why="w", sort_key=1, actor=actor))
        await ss.commit()


async def test_the_api_says_who_did_each_entry(client, session_factory) -> None:
    s = await _org_app(client, session_factory)
    await reject(client, s["app_id"])  # a recruiter's decision, through the real route
    timeline = (await client.get(f"/v1/applications/{s['app_id']}/timeline")).json()
    assert timeline, "the decision writes an entry"
    assert all(e["actor"] in ACTORS for e in timeline), timeline
    assert [e["actor"] for e in timeline if e["title"] == "Marked not progressing"] == ["recruiter"], timeline


def _load_migration():
    spec = importlib.util.spec_from_file_location("b8e3f5a2c914_timeline_actor", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_older_rows_are_filled_in_only_where_the_record_proves_who(client, session_factory, engine) -> None:
    s = await _org_app(client, session_factory)
    org, app = UUID(s["org_id"]), UUID(s["app_id"])
    async with session_factory() as ss:
        newest = select(User.id).where(User.email.like("r@%")).order_by(User.created_at.desc())
        user_id = (await ss.execute(newest)).scalars().first()
        run = TwinRun(id=uuid4(), organization_id=org, application_id=app, status="completed", runtime_version="t",
                      model_config_version="t", prompt_version="t", context_snapshot={})
        ss.add(run)
        await ss.commit()
        run_id = run.id
    # Rows as an older version wrote them: no actor. Raw SQL, because the model refuses that now.
    legacy = {
        "twin_read": ("Role Fit Assessed", run_id, None, "twin"),
        "twin_question": ("Screening Question Prepared", run_id, None, "twin"),
        "candidate_answer": ("Candidate Responded", run_id, {"response": "Yes"}, "candidate"),
        "recruiter_decision": ("Decision recorded", None, {"by_user_id": str(user_id)}, "recruiter"),
        "recruiter_approval": ("Message Approved", None, {"approved_by_user_id": str(user_id)}, "recruiter"),
        "agreed_task": ("Feedback Requested", None, {"automatic": True}, "twin"),
        # Not proven: these stay unknown.
        "approval_on_a_run": ("Screening Question Approved", run_id, {"communication_id": "x"}, None),
        "send_on_a_run": ("Screening Question Sent", run_id, None, None),
        "a_stranger": ("Decision recorded", None, {"by_user_id": str(uuid4())}, None),
        "not_a_uuid": ("Decision undone", None, {"by_user_id": "None"}, None),
        "only_words": ("Message Drafted", None, {"message_id": "m"}, None),
        "nothing": ("Applied", None, None, None),
    }
    async with engine.begin() as conn:
        for key, (title, run, data, _) in legacy.items():
            await conn.execute(
                text("INSERT INTO timeline_events (id, organization_id, application_id, twin_run_id, title, why, "
                     "evidence_ids, event_data, sort_key, created_at) VALUES (:id, :org, :app, :run, :title, :why, "
                     "'{}', CAST(:data AS jsonb), 1, now())"),
                {"id": uuid4(), "org": org, "app": app, "run": run, "title": title, "why": key,
                 "data": None if data is None else json.dumps(data)},
            )
        module = _load_migration()
        await conn.run_sync(lambda c: _run(c, module.backfill))
        got = dict((await conn.execute(text(
            "SELECT why, actor FROM timeline_events WHERE application_id = :app AND why = ANY(:keys)"),
            {"app": app, "keys": list(legacy)})).all())
    assert got == {key: want for key, (*_, want) in legacy.items()}


def _run(conn, fn) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        fn()


async def test_the_backfill_never_overwrites_an_actor(client, session_factory, engine) -> None:
    s = await _org_app(client, session_factory)
    async with session_factory() as ss:
        ss.add(TimelineEvent(organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]),
                             title="Feedback Requested", why="kept", event_data={"automatic": True}, sort_key=1,
                             actor="recruiter"))
        await ss.commit()
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: _run(c, _load_migration().backfill))
        actor = (await conn.execute(text("SELECT actor FROM timeline_events WHERE why = 'kept'"))).scalar_one()
    assert actor == "recruiter"
