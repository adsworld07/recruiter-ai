from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path
from uuid import UUID
from typing import Any

from recruiter_ai.infra.settings import Settings, get_settings

logger = logging.getLogger(__name__)


class StorageError(Exception):
    """Base exception for storage operations."""
    pass


class StorageObjectNotFoundError(StorageError, FileNotFoundError):
    """Raised when the requested object is not found in storage."""
    pass


def normalize_key(key: str) -> str:
    """A relative object key with no traversal (G-14). Nested keys are kept
    intact (previously S3 reduced every key to its last path segment)."""
    parts = [p for p in key.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise StorageError(f"Invalid storage key: {key!r}")
    return "/".join(parts)


def tenant_resume_key(organization_id: UUID | str, content_sha256: str) -> str:
    """G-14: resumes are stored per organization, so one tenant's object can
    never be shared with, overwritten or deleted by another."""
    return f"org/{organization_id}/resumes/{content_sha256}"


class StorageProvider(ABC):
    """Abstract base class for storage backends."""

    @abstractmethod
    def store(self, key: str, file_bytes: bytes) -> str:
        """Store bytes under key and return storage identifier/key."""
        pass

    @abstractmethod
    def read(self, key: str) -> bytes:
        """Read bytes for given storage identifier/key."""
        pass

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete object with given storage identifier/key."""
        pass

    @abstractmethod
    def list(self, prefix: str) -> list[str]:
        """Every key that starts with `prefix`."""
        pass

    @abstractmethod
    def check_health(self) -> bool:
        """Verify storage backend availability and write permissions."""
        pass


class LocalStorageProvider(StorageProvider):
    """Local filesystem storage provider."""

    def __init__(self, upload_dir: str | Path | None = None) -> None:
        raw_dir = upload_dir or os.environ.get("UPLOAD_DIR", "/tmp/recruiter_ai_uploads")
        self.upload_dir = Path(raw_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def _contained(self, key: str) -> Path:
        path = (self.upload_dir / normalize_key(key)).resolve()
        root = self.upload_dir.resolve()
        if root not in path.parents:
            raise StorageError(f"Storage key escapes the upload directory: {key!r}")
        return path

    def store(self, key: str, file_bytes: bytes) -> str:
        file_path = self._contained(key)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(file_bytes)
        return str(file_path)

    def read(self, key: str) -> bytes:
        # Key might be full path or filename
        p = Path(key)
        if not p.is_absolute():
            p = self.upload_dir / key
        if not p.exists() or not p.is_file():
            raise StorageObjectNotFoundError(f"Local storage object not found: {key}")
        return p.read_bytes()

    def delete(self, key: str) -> None:
        p = Path(key)
        if not p.is_absolute():
            p = self.upload_dir / key
        if p.exists() and p.is_file():
            p.unlink()

    def list(self, prefix: str) -> list[str]:
        keys = (p.relative_to(self.upload_dir).as_posix() for p in self.upload_dir.rglob("*") if p.is_file())
        return [k for k in keys if k.startswith(prefix)]

    def check_health(self) -> bool:
        try:
            if not self.upload_dir.exists():
                self.upload_dir.mkdir(parents=True, exist_ok=True)
            canary = self.upload_dir / ".recruiter_ai_storage_health_canary"
            canary.write_text("ok")
            canary.unlink(missing_ok=True)
            return True
        except Exception as e:
            logger.warning("Local storage health check failed for '%s': %s", self.upload_dir, e)
            return False


class S3StorageProvider(StorageProvider):
    """S3-compatible object storage provider (AWS S3, MinIO, Cloudflare R2)."""

    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None = None,
        region_name: str = "us-east-1",
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
    ) -> None:
        import boto3
        from botocore.config import Config

        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.region_name = region_name

        config = Config(
            signature_version="s3v4",
            connect_timeout=5,
            read_timeout=15,
            retries={"max_attempts": 3, "mode": "standard"},
        )

        client_kwargs: dict[str, Any] = {
            "service_name": "s3",
            "region_name": region_name,
            "config": config,
        }
        if endpoint_url:
            client_kwargs["endpoint_url"] = endpoint_url
        if access_key_id and secret_access_key:
            client_kwargs["aws_access_key_id"] = access_key_id
            client_kwargs["aws_secret_access_key"] = secret_access_key

        self._s3 = boto3.client(**client_kwargs)

    def store(self, key: str, file_bytes: bytes) -> str:
        from botocore.exceptions import ClientError, EndpointConnectionError

        clean_key = normalize_key(key)  # G-14: keep tenant prefixes
        try:
            self._s3.put_object(
                Bucket=self.bucket,
                Key=clean_key,
                Body=file_bytes,
                ContentType="application/octet-stream",
            )
            return clean_key
        except (ClientError, EndpointConnectionError) as e:
            logger.error("Failed to store object in S3 bucket '%s'", self.bucket)
            raise StorageError(f"S3 storage upload failed for key '{clean_key}': {type(e).__name__}") from e

    def read(self, key: str) -> bytes:
        from botocore.exceptions import ClientError, EndpointConnectionError

        # Backward compatibility check: if key is an existing local file on disk, read it directly
        p = Path(key)
        if p.is_absolute() and p.exists() and p.is_file():
            logger.debug("Falling back to local disk for legacy path: %s", key)
            return p.read_bytes()

        clean_key = normalize_key(key)
        try:
            response = self._s3.get_object(Bucket=self.bucket, Key=clean_key)
            return response["Body"].read()
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchKey", "404", "NotFound"):
                raise StorageObjectNotFoundError(
                    f"Object '{clean_key}' not found in S3 bucket '{self.bucket}'"
                ) from e
            logger.error("Failed to read object from S3 bucket '%s'", self.bucket)
            raise StorageError(f"S3 read error for key '{clean_key}': {error_code or type(e).__name__}") from e
        except EndpointConnectionError as e:
            logger.error("Failed to connect to S3 endpoint for bucket '%s'", self.bucket)
            raise StorageError("Cannot connect to configured S3 storage endpoint") from e

    def delete(self, key: str) -> None:
        from botocore.exceptions import ClientError, EndpointConnectionError

        # Legacy absolute local paths were stored by name; other keys are kept whole.
        clean_key = Path(key).name if Path(key).is_absolute() else normalize_key(key)
        try:
            self._s3.delete_object(Bucket=self.bucket, Key=clean_key)
        except (ClientError, EndpointConnectionError) as e:
            logger.error("Failed to delete object from S3 bucket '%s'", self.bucket)
            raise StorageError(f"S3 delete error for key '{clean_key}': {type(e).__name__}") from e

    def list(self, prefix: str) -> list[str]:
        from botocore.exceptions import ClientError, EndpointConnectionError

        try:
            pages = self._s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
            return [o["Key"] for page in pages for o in page.get("Contents", [])]
        except (ClientError, EndpointConnectionError) as e:
            logger.error("Failed to list objects in S3 bucket '%s'", self.bucket)
            raise StorageError(f"S3 list error for '{prefix}': {type(e).__name__}") from e

    def check_health(self) -> bool:
        from botocore.exceptions import ClientError, EndpointConnectionError

        try:
            self._s3.head_bucket(Bucket=self.bucket)
            return True
        except (ClientError, EndpointConnectionError) as e:
            logger.warning("S3 health check failed for bucket '%s': %s", self.bucket, e)
            return False


def get_storage_provider(settings: Settings | None = None) -> StorageProvider:
    """Return the configured storage provider according to application settings."""
    cfg = settings or get_settings()
    backend = cfg.storage_backend.lower()

    if backend == "s3":
        access_key = cfg.storage_s3_access_key_id.get_secret_value() if cfg.storage_s3_access_key_id else None
        secret_key = cfg.storage_s3_secret_access_key.get_secret_value() if cfg.storage_s3_secret_access_key else None
        return S3StorageProvider(
            bucket=cfg.storage_s3_bucket,
            endpoint_url=cfg.storage_s3_endpoint_url,
            region_name=cfg.storage_s3_region,
            access_key_id=access_key,
            secret_access_key=secret_key,
        )
    return LocalStorageProvider(upload_dir=cfg.upload_dir)


def get_upload_dir() -> Path:
    """Legacy helper for backward compatibility."""
    path = Path(os.environ.get("UPLOAD_DIR", "/tmp/recruiter_ai_uploads"))
    path.mkdir(parents=True, exist_ok=True)
    return path


UPLOAD_DIR = get_upload_dir()


async def store_file(content_sha256: str, file_bytes: bytes, *, organization_id: UUID | str | None = None) -> str:
    """Store a file and return its storage key.

    With `organization_id` (all product upload paths) the key is tenant-scoped
    (G-14). Without it, the legacy content-hash key is used.
    """
    provider = get_storage_provider()
    key = tenant_resume_key(organization_id, content_sha256) if organization_id else content_sha256
    return provider.store(key, file_bytes)


def read_file(s3_key: str) -> bytes:
    """Read a stored file by its storage key or legacy path."""
    provider = get_storage_provider()
    return provider.read(s3_key)


async def delete_file(s3_key: str) -> None:
    """Delete a stored file by its storage key."""
    provider = get_storage_provider()
    provider.delete(s3_key)


def check_storage_health(settings: Settings | None = None) -> bool:
    """Verify that the active storage backend is accessible and healthy."""
    try:
        provider = get_storage_provider(settings)
        return provider.check_health()
    except Exception as e:
        logger.warning("Storage provider initialization failed during health check: %s", e)
        return False
