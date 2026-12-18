"""Secure object storage. Files are encrypted at rest (Fernet / AES-128-CBC + HMAC-SHA256).

`local` stores ciphertext on disk; `s3` stores ciphertext in an S3-compatible bucket (requires boto3
and S3_BUCKET / credentials in the environment). Plaintext never touches persistent storage.
"""
from __future__ import annotations

import base64
import hashlib
import uuid
from pathlib import Path

from cryptography.fernet import Fernet

from .config import get_settings


def _fernet() -> Fernet:
    key = get_settings().file_encryption_key
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    if len(raw) != 32:
        raw = hashlib.sha256(raw).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Storage:
    def put(self, data: bytes, prefix: str, filename: str) -> str:
        raise NotImplementedError

    def get(self, key: str) -> bytes:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError


class LocalEncryptedStorage(Storage):
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("Invalid storage key")
        return p

    def put(self, data: bytes, prefix: str, filename: str) -> str:
        safe = "".join(c for c in filename if c.isalnum() or c in "._-")[-120:] or "file"
        key = f"{prefix}/{uuid.uuid4().hex}_{safe}.enc"
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_fernet().encrypt(data))
        return key

    def get(self, key: str) -> bytes:
        return _fernet().decrypt(self._path(key).read_bytes())

    def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            p.unlink()


class S3EncryptedStorage(Storage):  # pragma: no cover - requires external credentials
    def __init__(self, bucket: str, endpoint_url: str | None):
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise RuntimeError("STORAGE_BACKEND=s3 requires the boto3 package") from exc
        if not bucket:
            raise RuntimeError("STORAGE_BACKEND=s3 requires S3_BUCKET")
        self.bucket = bucket
        self.s3 = boto3.client("s3", endpoint_url=endpoint_url or None)

    def put(self, data: bytes, prefix: str, filename: str) -> str:
        key = f"{prefix}/{uuid.uuid4().hex}_{filename}.enc"
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=_fernet().encrypt(data), ServerSideEncryption="AES256")
        return key

    def get(self, key: str) -> bytes:
        return _fernet().decrypt(self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read())

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3EncryptedStorage(s.s3_bucket, s.s3_endpoint_url) if s.storage_backend == "s3" else LocalEncryptedStorage(s.storage_root)
    return _storage
