from minio import Minio
from minio.error import S3Error
from ..configs.settings_config import SETTINGS
from hyperlocal_platform.core.enums.environment_enum import EnvironmentEnum
from icecream import ic
import os,io,json,mimetypes
from typing import Optional,List,Literal,Tuple
from minio.deleteobjects import DeleteObject


minio_client = None
try:
    minio_client=Minio(
        endpoint=SETTINGS.MINIO_ENDPOINT,
        access_key=SETTINGS.MINIO_ACCESS_KEY,
        secret_key=SETTINGS.MINIO_SECRET_KEY,
        secure=SETTINGS.MINIO_SECURE
    )
    ic("Minio Initiallized successfully")

except Exception as e:
    ic("Error initializig the minio client",e)

def create_bucket_with_policy(bucket_name:str,access_type:Literal['Allow','Deny'],actions:List[Literal['delete','write','get']],version:Optional[str]="2012-10-17"):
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
    ic(json.dumps(policy, indent=2))
    minio_client.set_bucket_policy(bucket_name, json.dumps(policy))
    ic(minio_client.get_bucket_policy(bucket_name=bucket_name))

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
) -> str:
    configured_public = getattr(SETTINGS, "MINIO_PUBLIC_URL", None)
    if configured_public and isinstance(configured_public, str) and configured_public.strip():
        return f"{configured_public.strip().rstrip('/')}/{bucket_name}/{file_name}"

    gateway_base = _normalize_gateway_base(public_base_url)
    if gateway_base:
        return f"{gateway_base}/utilities/upload/assets/{bucket_name}/{file_name}"

    if _is_internal_minio_endpoint(SETTINGS.MINIO_ENDPOINT) or not SETTINGS.MINIO_SECURE:
        if getattr(SETTINGS.ENVIRONMENT, "value", SETTINGS.ENVIRONMENT) == EnvironmentEnum.PRODUCTION.value:
            return f"https://gateway.inventq.in/api/utilities/upload/assets/{bucket_name}/{file_name}"
        return f"/api/utilities/upload/assets/{bucket_name}/{file_name}"

    protocol="https" if SETTINGS.MINIO_SECURE else "http"
    return f"{protocol}://{SETTINGS.MINIO_ENDPOINT}/{bucket_name}/{file_name}"


def upload_assets(file_data,bucket_name: str,file_name:str,content_type:str, public_base_url: Optional[str] = None):
    if minio_client is None:
        ic("MinIO client is not initialized")
        raise RuntimeError("Storage client is not initialized")
    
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
