from minio import Minio
from minio.error import S3Error
from ..configs.settings_config import SETTINGS
from hyperlocal_platform.core.enums.environment_enum import EnvironmentEnum
from icecream import ic
import asyncio, io, json, mimetypes, os, time, uuid
from typing import Optional, List, Literal, Tuple
from minio.deleteobjects import DeleteObject
from sqlalchemy import select, delete, text
from infras.primary_db.main import AsyncUtilisLocalSession, ENGINE
from infras.primary_db.models.uploaded_asset import UploadedAsset


_raw_ep = (SETTINGS.MINIO_ENDPOINT or "").strip().rstrip("/")
_minio_secure = SETTINGS.MINIO_SECURE
if _raw_ep.lower().startswith("https://"):
    _raw_ep = _raw_ep[8:].rstrip("/")
    _minio_secure = True
elif _raw_ep.lower().startswith("http://"):
    _raw_ep = _raw_ep[7:].rstrip("/")
    _minio_secure = False

minio_client = None
minio_init_error: Optional[str] = None
_initialized_buckets: set[str] = set()
_minio_unavailable_until: float = 0.0
_asset_table_ensured: bool = False
try:
    minio_client=Minio(
        endpoint=_raw_ep,
        access_key=SETTINGS.MINIO_ACCESS_KEY,
        secret_key=SETTINGS.MINIO_SECRET_KEY,
        secure=_minio_secure
    )
    ic("Minio Initiallized successfully")

except Exception as e:
    minio_init_error = str(e)
    ic("Error initializig the minio client",e)

def create_bucket_with_policy(bucket_name:str,access_type:Literal['Allow','Deny'],actions:List[Literal['delete','write','get']],version:Optional[str]="2012-10-17"):
    if bucket_name in _initialized_buckets:
        return True
    actions_mapper={
        "get":"s3:GetObject",
        "write":"s3:PutObject",
        "delete":"s3:DeleteObject"
    }
    if not minio_client.bucket_exists(bucket_name=bucket_name):
        minio_client.make_bucket(bucket_name)
        ic(f"Created MinIO Bucket: {bucket_name}")
    policy_actions=[]
    for action in actions:
        policy_actions.append(actions_mapper[action])
    
    ic(policy_actions)
            
    policy = {
        "Version": version,
        "Statement": [
            {
                "Sid": "PublicReadPutDelete",
                "Effect": access_type,
                "Principal": "*",
                "Action": policy_actions,
                "Resource": [f"arn:aws:s3:::{bucket_name}/*"],
            }
        ],
    }
    try:
        minio_client.set_bucket_policy(bucket_name, json.dumps(policy))
    except Exception as policy_err:
        ic(f"Warning: could not set bucket policy on {bucket_name}: {policy_err}")
    _initialized_buckets.add(bucket_name)

    return True

    

def _normalize_gateway_base(base_url: Optional[str]) -> Optional[str]:
    if not base_url or not isinstance(base_url, str):
        return None
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        return None
    if not cleaned.endswith("/api"):
        cleaned = f"{cleaned}/api"
    return cleaned


def _is_internal_minio_endpoint(endpoint: str) -> bool:
    host = (endpoint or "").strip().lower().split(":")[0]
    if not host:
        return True
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "minio"):
        return True
    # Docker container DNS names have no dot (e.g. "minio", "hyperlocal-minio")
    if "." not in host:
        return True
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        first, second = int(parts[0]), int(parts[1])
        if first == 10 or first == 127 or (first == 172 and 16 <= second <= 31) or (first == 192 and second == 168):
            return True
        if not SETTINGS.MINIO_SECURE:
            return True
    if not SETTINGS.MINIO_SECURE and ":" in (endpoint or ""):
        return True
    return False


def build_public_asset_url(
    bucket_name: str,
    file_name: str,
    public_base_url: Optional[str] = None,
    force_proxy: bool = False,
) -> str:
    if not force_proxy:
        configured_public = getattr(SETTINGS, "MINIO_PUBLIC_URL", None)
        if configured_public and isinstance(configured_public, str) and configured_public.strip():
            return f"{configured_public.strip().rstrip('/')}/{bucket_name}/{file_name}"

    gateway_base = _normalize_gateway_base(public_base_url)
    if gateway_base:
        return f"{gateway_base}/utilities/upload/assets/{bucket_name}/{file_name}"

    if force_proxy or _is_internal_minio_endpoint(_raw_ep) or not _minio_secure:
        if getattr(SETTINGS.ENVIRONMENT, "value", SETTINGS.ENVIRONMENT) == EnvironmentEnum.PRODUCTION.value:
            return f"https://gateway.inventq.in/api/utilities/upload/assets/{bucket_name}/{file_name}"
        return f"/api/utilities/upload/assets/{bucket_name}/{file_name}"

    protocol="https" if _minio_secure else "http"
    return f"{protocol}://{_raw_ep}/{bucket_name}/{file_name}"


async def _ensure_asset_table() -> None:
    global _asset_table_ensured
    if _asset_table_ensured:
        return
    async with ENGINE.begin() as conn:
        await conn.run_sync(lambda sync_conn: UploadedAsset.__table__.create(sync_conn, checkfirst=True))
    _asset_table_ensured = True


async def _save_asset_to_db(bucket_name: str, file_name: str, file_data: bytes, content_type: str) -> None:
    await _ensure_asset_table()
    async with AsyncUtilisLocalSession() as session:
        existing = (
            await session.execute(
                select(UploadedAsset).where(
                    UploadedAsset.bucket_name == bucket_name,
                    UploadedAsset.file_name == file_name,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.data = file_data
            existing.content_type = content_type
            existing.size_bytes = len(file_data)
        else:
            session.add(
                UploadedAsset(
                    id=str(uuid.uuid4()),
                    bucket_name=bucket_name,
                    file_name=file_name,
                    content_type=content_type,
                    data=file_data,
                    size_bytes=len(file_data),
                )
            )
        await session.commit()


async def _get_asset_from_db(bucket_name: str, file_name: str) -> Optional[Tuple[bytes, str]]:
    await _ensure_asset_table()
    async with AsyncUtilisLocalSession() as session:
        row = (
            await session.execute(
                select(UploadedAsset.data, UploadedAsset.content_type).where(
                    UploadedAsset.bucket_name == bucket_name,
                    UploadedAsset.file_name == file_name,
                )
            )
        ).first()
        if row:
            ctype = row[1] or mimetypes.guess_type(file_name)[0] or "application/octet-stream"
            return bytes(row[0]), ctype
    return None


async def _delete_assets_from_db(bucket_name: str, file_names: List[str]) -> int:
    if not file_names:
        return 0
    await _ensure_asset_table()
    async with AsyncUtilisLocalSession() as session:
        result = await session.execute(
            delete(UploadedAsset).where(
                UploadedAsset.bucket_name == bucket_name,
                UploadedAsset.file_name.in_(file_names),
            )
        )
        await session.commit()
        return int(result.rowcount or 0)


async def upload_assets_async(
    file_data: bytes,
    bucket_name: str,
    file_name: str,
    content_type: str,
    public_base_url: Optional[str] = None,
) -> str:
    global _minio_unavailable_until
    stored_in_db = False

    if minio_client is not None and time.monotonic() >= _minio_unavailable_until:
        try:
            await asyncio.to_thread(
                upload_assets,
                file_data,
                bucket_name,
                file_name,
                content_type,
                public_base_url,
            )
            return build_public_asset_url(
                bucket_name=bucket_name,
                file_name=file_name,
                public_base_url=public_base_url,
                force_proxy=bool(_normalize_gateway_base(public_base_url)),
            )
        except Exception as minio_err:
            # External/Nginx MinIO returned 404 HTML or unreachable: pause retries briefly and persist in DB
            _minio_unavailable_until = time.monotonic() + 300.0
            ic(f"MinIO upload failed ({minio_err}); falling back to PostgreSQL asset storage.")
            stored_in_db = True
    else:
        stored_in_db = True

    if stored_in_db:
        await _save_asset_to_db(
            bucket_name=bucket_name,
            file_name=file_name,
            file_data=file_data,
            content_type=content_type,
        )

    return build_public_asset_url(
        bucket_name=bucket_name,
        file_name=file_name,
        public_base_url=public_base_url,
        force_proxy=True,
    )


async def get_asset_async(bucket_name: str, file_name: str) -> Tuple[bytes, str]:
    db_hit = await _get_asset_from_db(bucket_name=bucket_name, file_name=file_name)
    if db_hit is not None:
        return db_hit

    if minio_client is None or time.monotonic() < _minio_unavailable_until:
        raise FileNotFoundError(f"Asset not found: {bucket_name}/{file_name}")

    try:
        return await asyncio.to_thread(get_asset, bucket_name, file_name)
    except FileNotFoundError:
        raise
    except Exception as minio_err:
        ic(f"MinIO asset read failed ({bucket_name}/{file_name}): {minio_err}")
        raise FileNotFoundError(f"Asset not found: {bucket_name}/{file_name}") from minio_err


async def delete_assets_async(bucket_name: str, file_names: List[str]) -> bool:
    if not file_names:
        return True
    deleted_db = await _delete_assets_from_db(bucket_name=bucket_name, file_names=file_names)
    if minio_client is not None and time.monotonic() >= _minio_unavailable_until:
        try:
            await asyncio.to_thread(delete_assets, bucket_name, file_names)
        except Exception as e:
            ic(f"MinIO delete ignored (fallback DB deleted={deleted_db}): {e}")
    return True


def upload_assets(file_data,bucket_name: str,file_name:str,content_type:str, public_base_url: Optional[str] = None):
    if minio_client is None:
        ic("MinIO client is not initialized", minio_init_error)
        raise RuntimeError(
            f"Storage client is not initialized (endpoint={SETTINGS.MINIO_ENDPOINT!r}): {minio_init_error or 'unknown error'}"
        )
    
    try:
        res=create_bucket_with_policy(
            bucket_name=bucket_name,
            access_type="Allow",
            actions=["get"]
        )
        ic(res)

        file_len=len(file_data)
        stream=io.BytesIO(file_data)
        minio_client.put_object(
            bucket_name=bucket_name,
            object_name=file_name,
            data=stream,
            length=file_len,
            content_type=content_type
        )

        asset_url=build_public_asset_url(
            bucket_name=bucket_name,
            file_name=file_name,
            public_base_url=public_base_url,
        )
        ic(asset_url)
        return asset_url
    
    except Exception as e:
        ic(f"MinIO unexpected error during upload: {e}")
        raise RuntimeError(f"Storage upload failed: {e}")


def get_asset(bucket_name: str, file_name: str) -> Tuple[bytes, str]:
    if minio_client is None:
        raise RuntimeError("Storage client is not initialized")
    response = None
    try:
        response = minio_client.get_object(bucket_name=bucket_name, object_name=file_name)
        data = response.read()
        content_type = response.headers.get("Content-Type") if response.headers else None
        if not content_type:
            content_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        return data, content_type
    except S3Error as e:
        if getattr(e, "code", "") in ("NoSuchKey", "NoSuchBucket", "ResourceNotFound"):
            raise FileNotFoundError(f"Asset not found: {bucket_name}/{file_name}") from e
        raise RuntimeError(f"Storage read failed: {e}") from e
    finally:
        if response is not None:
            response.close()
            response.release_conn()

  
def delete_assets(bucket_name:str,file_names: List[str]):
    if not file_names:
        return True

    if minio_client is None:
        return False
    
    objects=[DeleteObject(obj) for obj in file_names]

    responses=minio_client.remove_objects(
        bucket_name=bucket_name,
        delete_object_list=objects
    )
    ic(list(responses))
    return responses
