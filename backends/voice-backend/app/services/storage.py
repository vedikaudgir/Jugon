import io
import re
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings
from app.core.errors import StorageError

_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9._/-]+$")


class Storage(ABC):
    @abstractmethod
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    @abstractmethod
    def read(self, key: str) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @staticmethod
    def validate_key(key: str) -> None:
        path = PurePosixPath(key)
        if (
            not key
            or "\\" in key
            or not _KEY_PATTERN.fullmatch(key)
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in path.parts)
        ):
            raise StorageError("Invalid storage key")


class LocalStorage(Storage):
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        self.validate_key(key)
        destination = (self.root / Path(*PurePosixPath(key).parts)).resolve()
        if not destination.is_relative_to(self.root):
            raise StorageError("Invalid storage key")
        return destination

    def put(self, key: str, data: bytes, content_type: str) -> None:
        del content_type
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError as exc:
            raise StorageError("Could not save uploaded audio") from exc

    def read(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise StorageError("Audio object was not found") from exc
        except OSError as exc:
            raise StorageError("Could not read audio object") from exc

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink(missing_ok=True)
            parent = path.parent
            while parent != self.root and parent.is_relative_to(self.root):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        except OSError as exc:
            raise StorageError("Could not delete audio object") from exc


class S3Storage(Storage):
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.s3_bucket:
            raise StorageError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            region_name=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
        )

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.validate_key(key)
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageError("Could not save audio object") from exc

    def read(self, key: str) -> bytes:
        self.validate_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except (BotoCoreError, ClientError) as exc:
            raise StorageError("Could not read audio object") from exc

    def delete(self, key: str) -> None:
        self.validate_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise StorageError("Could not delete audio object") from exc


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        settings = get_settings()
        if settings.storage_backend == "local":
            _storage = LocalStorage(settings.local_storage_root)
        elif settings.storage_backend == "s3":
            _storage = S3Storage()
        else:
            raise StorageError("STORAGE_BACKEND must be either local or s3")
    return _storage
