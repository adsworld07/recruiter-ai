import os
import pytest
from pathlib import Path
from pydantic import SecretStr
from moto import mock_aws
import boto3

from recruiter_ai.infra.settings import Settings, get_settings
from recruiter_ai.infra.storage import (
    LocalStorageProvider,
    S3StorageProvider,
    StorageObjectNotFoundError,
    StorageError,
    get_storage_provider,
    store_file,
    read_file,
    delete_file,
)


def test_local_storage_lifecycle(tmp_path: Path):
    provider = LocalStorageProvider(upload_dir=tmp_path)
    test_key = "test_sha_12345"
    test_bytes = b"%PDF-1.4 test resume binary payload"

    # Store
    stored_path = provider.store(test_key, test_bytes)
    assert Path(stored_path).exists()
    assert Path(stored_path).name == test_key

    # Read
    read_data = provider.read(test_key)
    assert read_data == test_bytes

    # Read using full path
    read_data_full = provider.read(stored_path)
    assert read_data_full == test_bytes

    # Delete
    provider.delete(test_key)
    assert not Path(stored_path).exists()

    # Read missing object
    with pytest.raises(StorageObjectNotFoundError) as exc_info:
        provider.read(test_key)
    assert "not found" in str(exc_info.value).lower()


@mock_aws
def test_s3_storage_lifecycle():
    bucket_name = "recruiter-ai-test-resumes"
    s3_client = boto3.client("s3", region_name="us-east-1")
    s3_client.create_bucket(Bucket=bucket_name)

    provider = S3StorageProvider(
        bucket=bucket_name,
        region_name="us-east-1",
        access_key_id="test_access_key",
        secret_access_key="test_secret_key",
    )

    test_key = "example-object"
    test_bytes = b"Sample resume content in S3 object"

    # Store
    stored_key = provider.store(test_key, test_bytes)
    assert stored_key == test_key

    # Read
    read_data = provider.read(test_key)
    assert read_data == test_bytes

    # Delete
    provider.delete(test_key)

    # Read missing object raises StorageObjectNotFoundError
    with pytest.raises(StorageObjectNotFoundError) as exc_info:
        provider.read(test_key)
    assert "not found in s3 bucket" in str(exc_info.value).lower()


@mock_aws
def test_s3_storage_backward_compatibility_fallback(tmp_path: Path):
    """If key is an absolute path to a legacy local file on disk, S3StorageProvider reads from disk."""
    legacy_file = tmp_path / "legacy_resume.pdf"
    legacy_file.write_bytes(b"%PDF legacy local file content")

    bucket_name = "recruiter-ai-test-resumes"
    s3_client = boto3.client("s3", region_name="us-east-1")
    s3_client.create_bucket(Bucket=bucket_name)

    provider = S3StorageProvider(bucket=bucket_name, region_name="us-east-1")

    # Read using legacy path
    read_data = provider.read(str(legacy_file))
    assert read_data == b"%PDF legacy local file content"


def test_s3_storage_error_sanitization():
    """Verify that credentials are never exposed in S3 errors."""
    provider = S3StorageProvider(
        bucket="non-existent-bucket-99999",
        region_name="us-east-1",
        access_key_id="SUPER_SECRET_ACCESS_KEY",
        secret_access_key="SUPER_SECRET_VALUE_12345",
    )

    with pytest.raises(StorageError) as exc_info:
        # Invalid bucket in moto / AWS raises StorageError
        provider.read("some_file")
    
    error_message = str(exc_info.value)
    assert "SUPER_SECRET_ACCESS_KEY" not in error_message
    assert "SUPER_SECRET_VALUE_12345" not in error_message


def test_get_storage_provider_factory(tmp_path: Path):
    local_settings = Settings(
        storage_backend="local",
        upload_dir=str(tmp_path),
    )
    prov1 = get_storage_provider(local_settings)
    assert isinstance(prov1, LocalStorageProvider)

    s3_settings = Settings(
        storage_backend="s3",
        storage_s3_bucket="prod-resumes",
        storage_s3_region="eu-central-1",
        storage_s3_access_key_id=SecretStr("mock_key"),
        storage_s3_secret_access_key=SecretStr("mock_secret"),
    )
    prov2 = get_storage_provider(s3_settings)
    assert isinstance(prov2, S3StorageProvider)
    assert prov2.bucket == "prod-resumes"
    assert prov2.region_name == "eu-central-1"


@pytest.mark.asyncio
async def test_global_storage_helpers(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    get_settings.cache_clear()

    sha = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    data = b"Global helper test data"

    key = await store_file(sha, data)
    assert Path(key).exists()

    retrieved = read_file(key)
    assert retrieved == data

    await delete_file(key)
    assert not Path(key).exists()
