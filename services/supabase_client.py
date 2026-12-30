import uuid
import requests
from supabase import Client, create_client
from config import Config

_client: Client | None = None


def is_placeholder(value: str) -> bool:
    return not value or value.lower().startswith('your-')


def is_valid_uuid(value: str | None) -> bool:
    if not value:
        return False
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def get_supabase() -> Client:
    global _client
    if _client is not None:
        return _client

    if is_placeholder(Config.SUPABASE_URL) or is_placeholder(
        Config.SUPABASE_SERVICE_ROLE_KEY
    ):
        raise RuntimeError(
            'SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diatur di backend/.env.'
        )

    _client = create_client(Config.SUPABASE_URL, Config.SUPABASE_SERVICE_ROLE_KEY)
    return _client


def upload_bytes(
    storage_path: str,
    data: bytes,
    content_type: str = 'image/jpeg',
) -> str:
    client = get_supabase()
    bucket = client.storage.from_(Config.SUPABASE_BUCKET)
    bucket.upload(
        path=storage_path,
        file=data,
        file_options={'content-type': content_type, 'upsert': 'true'},
    )
    return bucket.get_public_url(storage_path).rstrip('?')


def delete_storage_file(storage_path: str | None) -> None:
    if not storage_path:
        return
    try:
        get_supabase().storage.from_(Config.SUPABASE_BUCKET).remove([storage_path])
    except Exception:
        pass


def fetch_bytes_from_url(url: str, timeout: int = 20) -> bytes:
    resp = requests.get(
        url,
        headers={'User-Agent': 'MakeBatik-Backend/1.0'},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.content