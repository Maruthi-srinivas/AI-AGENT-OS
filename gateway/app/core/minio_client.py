from io import BytesIO

from minio import Minio

from app.core.config import settings

_client: Minio | None = None


def minio_client() -> Minio:
    global _client
    if _client is None:
        _client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=False,
        )
    return _client


def ensure_bucket() -> None:
    client = minio_client()
    if not client.bucket_exists(settings.minio_bucket):
        client.make_bucket(settings.minio_bucket)


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    ensure_bucket()
    minio_client().put_object(
        settings.minio_bucket,
        key,
        BytesIO(data),
        length=len(data),
        content_type=content_type,
    )


def get_bytes(key: str) -> bytes:
    response = minio_client().get_object(settings.minio_bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()
