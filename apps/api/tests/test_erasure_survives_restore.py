"""F13 (CTO review 2026-12-23): restoring last night's backup brought back
everyone erased since. Erasures are written down outside the database, and done
again before the app starts on a restored one."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from tests.conftest import register_user
from tests.safety_support import EMAIL, NAME, QUOTE, erase, make_reading, traces_left
from recruiter_ai.domain import erasure_log
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.infra import storage


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    provider = storage.LocalStorageProvider(tmp_path)
    monkeypatch.setattr(storage, "get_storage_provider", lambda _s=None: provider)
    return provider


async def restore_last_night(session_factory, r) -> None:
    """The rows as they were before the erasure."""
    async with session_factory() as session:
        person = await session.get(Candidate, r.candidate_id)
        person.name, person.email, person.pii_cleared_at = NAME, EMAIL, None
        (await session.get(ResumeArtifact, r.artifact_id)).extracted_text = QUOTE
        await session.commit()


async def test_a_restored_backup_does_not_bring_an_erased_person_back(session_factory) -> None:
    r, other = await make_reading(session_factory), await make_reading(session_factory)
    await erase(session_factory, r)
    await restore_last_night(session_factory, r)
    assert await traces_left(session_factory)  # they are back
    async with session_factory() as session:
        (await session.get(Candidate, other.candidate_id)).name = "Somebody Else"
        await session.commit()

    assert (await erasure_log.sync(session_factory))["erased_again"] == 1
    assert await traces_left(session_factory) == []
    async with session_factory() as session:
        assert (await session.get(Candidate, r.candidate_id)).pii_cleared_at is not None
        assert (await session.get(Candidate, other.candidate_id)).name == "Somebody Else"  # nobody else is touched
    assert (await erasure_log.sync(session_factory))["erased_again"] == 0


async def test_the_log_names_nobody(session_factory, files) -> None:
    r = await make_reading(session_factory)
    async with session_factory() as session:
        (await session.get(Candidate, r.candidate_id)).name = NAME
        await session.commit()
    await erase(session_factory, r)
    [key] = files.list("erasures/")
    assert key == f"erasures/{r.organization_id}/{r.candidate_id}.json"
    entry = json.loads(files.read(key))
    assert set(entry) == {"organization_id", "candidate_id", "erased_at"}
    assert NAME.split()[0] not in key + json.dumps(entry)


async def test_nothing_is_erased_when_it_cannot_be_written_down(session_factory, files, monkeypatch) -> None:
    r = await make_reading(session_factory)
    async with session_factory() as session:
        (await session.get(Candidate, r.candidate_id)).name = NAME
        await session.commit()

    def broken(*_a):
        raise storage.StorageError("S3 is away")

    monkeypatch.setattr(files, "store", broken)
    with pytest.raises(erasure_log.NotWrittenDown):
        await erase(session_factory, r)
    async with session_factory() as session:
        person = await session.get(Candidate, r.candidate_id)
        assert (person.name, person.pii_cleared_at) == (NAME, None)
        assert files.read((await session.get(ResumeArtifact, r.artifact_id)).s3_key)  # the file is still there too


async def test_the_admin_is_told_that_nothing_was_erased(client, session_factory, files, monkeypatch) -> None:
    who = await register_user(client, email="erase-admin@example.com", organization_name="Erase Org")
    async with session_factory() as session:
        person = Candidate(id=uuid4(), organization_id=who["organization_id"], name=NAME, source="manual")
        session.add(person)
        await session.commit()

    def broken(*_a):
        raise storage.StorageError("S3 is away")

    monkeypatch.setattr(files, "store", broken)
    res = await client.post(f"/v1/candidates/{person.id}/erase", json={"confirm": True})
    assert res.status_code == 503
    assert "Nothing was erased" in res.text


async def test_people_erased_before_there_was_a_log_are_added(session_factory, files) -> None:
    r = await make_reading(session_factory)
    async with session_factory() as session:
        (await session.get(Candidate, r.candidate_id)).pii_cleared_at = datetime(2026, 12, 1, tzinfo=UTC)
        await session.commit()
    assert (await erasure_log.sync(session_factory))["written_down"] == 1
    [key] = files.list("erasures/")
    assert json.loads(files.read(key))["erased_at"].startswith("2026-12-01")
    assert (await erasure_log.sync(session_factory))["written_down"] == 0


async def test_someone_the_backup_never_knew_is_passed_over(session_factory, files) -> None:
    files.store(f"erasures/{uuid4()}/{uuid4()}.json", b"{}")
    files.store("erasures/notes.txt", b"not ours")
    assert await erasure_log.sync(session_factory) == {"erased_again": 0, "written_down": 0, "not_in_database": 1}


async def test_one_person_who_cannot_be_erased_fails_the_whole_run(session_factory, monkeypatch) -> None:
    """The restore must not start the app on a database that still holds them."""
    first, second = await make_reading(session_factory), await make_reading(session_factory)
    for r in (first, second):
        await erase(session_factory, r)
        await restore_last_night(session_factory, r)
    real = erasure_log.erase_candidate

    async def one_fails(session, *, candidate_id, **kw):
        if candidate_id == first.candidate_id:
            raise RuntimeError("locked")
        return await real(session, candidate_id=candidate_id, **kw)

    monkeypatch.setattr(erasure_log, "erase_candidate", one_fails)
    with pytest.raises(erasure_log.StillThere):
        await erasure_log.sync(session_factory)
    async with session_factory() as session:
        gone = (await session.execute(select(Candidate.id).where(Candidate.pii_cleared_at.is_not(None)))).scalars().all()
    assert gone == [second.candidate_id]  # the others are still done


def test_the_log_can_be_read_back_from_s3_past_one_page() -> None:
    from moto import mock_aws

    with mock_aws():
        import boto3

        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="resumes")
        s3 = storage.S3StorageProvider(bucket="resumes", access_key_id="x", secret_access_key="x")
        for i in range(1005):
            s3._s3.put_object(Bucket="resumes", Key=f"erasures/o/{i}.json", Body=b"{}")
        s3.store("org/1/resumes/x", b"cv")
        assert len(s3.list("erasures/")) == 1005


def test_it_also_runs_every_night() -> None:
    from recruiter_ai.worker import WorkerSettings

    names = [c.name for c in WorkerSettings.cron_jobs]
    assert "sync_erasure_log" in names
