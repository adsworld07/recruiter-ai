"""Erasures written down outside the database (CTO review F13).

A restored backup holds everyone erased after it was taken. So each erasure
first puts one small object beside the resumes, `erasures/<organization>/<candidate>.json`:
two ids and a time, never a name. `sync` compares that log with the database, in
both directions. It runs before the app starts on a release or a restore, and every night:

    python -m recruiter_ai.domain.erasure_log sync
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import datetime
from itertools import batched
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain.erasure import erase_candidate
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.infra import storage

logger = logging.getLogger(__name__)

PREFIX = "erasures/"


class NotWrittenDown(RuntimeError):
    """The erasure could not be recorded outside the database, so it was not done."""

    log_safe = True


class StillThere(RuntimeError):
    """Someone in the log could not be erased from this database."""

    log_safe = True


async def write_down(organization_id: UUID, candidate_id: UUID, erased_at: datetime) -> None:
    entry = {"organization_id": str(organization_id), "candidate_id": str(candidate_id), "erased_at": erased_at.isoformat()}
    try:
        await asyncio.to_thread(storage.get_storage_provider().store,
                                f"{PREFIX}{organization_id}/{candidate_id}.json", json.dumps(entry).encode())
    except (storage.StorageError, OSError) as exc:
        raise NotWrittenDown("The erasure log could not be written; nothing was erased") from exc


def _people(keys: list[str]) -> dict[UUID, UUID]:
    """{candidate: organization} from the object names. Anything else there is ignored."""
    people = {}
    for key in keys:
        try:
            _, organization_id, name = key.split("/")
            people[UUID(name.removesuffix(".json"))] = UUID(organization_id)
        except ValueError:
            continue
    return people


async def sync(session_factory) -> dict[str, int]:
    """Erase again everyone in the log whom this database still holds, and write
    down anyone erased here who is not in the log (from before there was one)."""
    logged = _people(await asyncio.to_thread(storage.get_storage_provider().list, PREFIX))
    async with session_factory() as session:
        erased = {c: (o, at) for c, o, at in (await session.execute(
            select(Candidate.id, Candidate.organization_id, Candidate.pii_cleared_at)
            .where(Candidate.pii_cleared_at.is_not(None)))).tuples()}
        back: list[tuple[UUID, UUID]] = []
        for ids in batched(logged.keys() - erased.keys(), 5000):
            back += [(c, o) for c, o in (await session.execute(
                select(Candidate.id, Candidate.organization_id).where(Candidate.id.in_(ids)))).tuples() if logged[c] == o]

    failed = 0
    for candidate_id, organization_id in back:
        logger.warning("erased_person_was_back candidate_id=%s organization_id=%s", candidate_id, organization_id)
        try:
            async with session_factory() as session:
                await erase_candidate(session, organization_id=organization_id, candidate_id=candidate_id,
                                      actor_user_id=None, delete_file=storage.delete_file)
                await session.commit()
        except Exception:
            failed += 1
            logger.exception("erased_person_clearing_failed candidate_id=%s", candidate_id)
    missing = erased.keys() - logged.keys()
    for candidate_id in missing:
        await write_down(erased[candidate_id][0], candidate_id, erased[candidate_id][1])
    if failed:
        raise StillThere(f"{failed} erased people are still in this database")
    result = {"erased_again": len(back), "written_down": len(missing),
              "not_in_database": len(logged.keys() - erased.keys()) - len(back)}
    logger.info("erasure_log.sync %s", result)
    return result


async def sync_erasure_log(ctx: dict[str, Any]) -> dict[str, int]:
    return await sync(ctx["session_factory"])


async def _main() -> None:
    from recruiter_ai.infra.db import create_engine, create_session_factory
    from recruiter_ai.infra.settings import get_settings

    engine = create_engine(get_settings())
    try:
        print("erasure log:", json.dumps(await sync(create_session_factory(engine))))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if sys.argv[1:] != ["sync"]:
        sys.exit("usage: python -m recruiter_ai.domain.erasure_log sync")
    asyncio.run(_main())
