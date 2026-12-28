"""G-14: resume objects are stored per organization; keys cannot escape."""

from __future__ import annotations

from uuid import uuid4

import boto3
import pytest
from moto import mock_aws

from recruiter_ai.infra.storage import (
    LocalStorageProvider,
    S3StorageProvider,
    StorageError,
    StorageObjectNotFoundError,
    normalize_key,
    store_file,
    tenant_resume_key,
)


def test_normalize_key_rejects_traversal_and_keeps_nesting() -> None:
    assert normalize_key("org/a/resumes/sha") == "org/a/resumes/sha"
    assert normalize_key("/org//a/./resumes/sha") == "org/a/resumes/sha"
    for bad in ("../etc/passwd", "org/../../x", "", "/"):
        with pytest.raises(StorageError):
            normalize_key(bad)


def test_local_same_resume_two_tenants_are_separate_objects(tmp_path) -> None:
    provider = LocalStorageProvider(upload_dir=tmp_path)
    sha = "a" * 64
    key_a = provider.store(tenant_resume_key(uuid4(), sha), b"tenant A copy")
    key_b = provider.store(tenant_resume_key(uuid4(), sha), b"tenant B copy")
    assert key_a != key_b
    provider.delete(key_a)
    with pytest.raises(StorageObjectNotFoundError):
        provider.read(key_a)
    assert provider.read(key_b) == b"tenant B copy"  # unaffected
    with pytest.raises(StorageError):
        provider.store("../outside", b"x")


def test_local_legacy_bare_keys_still_read(tmp_path) -> None:
    provider = LocalStorageProvider(upload_dir=tmp_path)
    (tmp_path / ("b" * 64)).write_bytes(b"legacy")
    assert provider.read("b" * 64) == b"legacy"


async def test_store_file_uses_tenant_prefix(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    org = uuid4()
    key = await store_file("c" * 64, b"x", organization_id=org)
    assert f"org/{org}/resumes/" in key


def test_s3_keeps_tenant_prefix() -> None:
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="tenant-test")
        provider = S3StorageProvider(bucket="tenant-test", access_key_id="testing", secret_access_key="testing")
        org_a, org_b = uuid4(), uuid4()
        key_a = provider.store(tenant_resume_key(org_a, "d" * 64), b"A")
        key_b = provider.store(tenant_resume_key(org_b, "d" * 64), b"B")
        assert key_a == f"org/{org_a}/resumes/{'d' * 64}"  # not flattened to the hash
        provider.delete(key_a)
        assert provider.read(key_b) == b"B"
        with pytest.raises(StorageObjectNotFoundError):
            provider.read(key_a)
