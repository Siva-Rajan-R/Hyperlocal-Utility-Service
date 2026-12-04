from fastapi import APIRouter, UploadFile, File, HTTPException, Query, Request, Response
from typing import List, Optional, Tuple
from urllib.parse import urlparse, unquote
import mimetypes
from icecream import ic
from integrations.minio_client import upload_file_to_minio
from hyperlocal_platform.core.utils.uuid_generator import generate_uuid
from hyperlocal_platform.core.models.req_res_models import SuccessResponseTypDict, BaseResponseTypDict, ErrorResponseTypDict
from core.services.upload_service import (
    upload_assets,
    delete_assets,
    get_asset,
    upload_assets_async,
    get_asset_async,
    delete_assets_async,
)
from core.constants import MAX_FILE_SIZE,ALLOWED_EXTENSIONS
from core.utils.filename_generator import generate_unq_filename
from pydantic import BaseModel


def _resolve_public_base_url(request: Request) -> Optional[str]:
    explicit = request.headers.get("x-backend-base-url")
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    fwd_host = request.headers.get("x-forwarded-host")
    if fwd_host and fwd_host.strip():
        fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        fwd_prefix = request.headers.get("x-forwarded-prefix") or "/api"
        prefix = "/" + fwd_prefix.strip("/") if fwd_prefix.strip("/") else ""
        return f"{fwd_proto}://{fwd_host.split(',')[0].strip()}{prefix}"
    return None


def _extract_bucket_and_filename(url: str) -> Tuple[str, str]:
    parsed = urlparse(url)
    path = unquote(parsed.path).lstrip("/")
    marker = "upload/assets/"
    if marker in path:
        tail = path.split(marker, 1)[1]
        parts = tail.split("/", 1)
        if len(parts) == 2 and parts[0] and parts[1]:
            return parts[0], parts[1]
    parts = path.split("/", 1)
    if len(parts) == 2 and parts[0] and parts[1]:
        return parts[0], parts[1]
    return "inventoryassets", path.split("/")[-1]


router = APIRouter(
    tags=['Uploads'],
    prefix="/upload"
)

@router.post('/assets')
async def upload_images(request: Request, files: List[UploadFile] = File(...)):
    if len(files) > 4:
        raise HTTPException(
            status_code=400,
            detail=ErrorResponseTypDict(
                msg="Upload Error",
                description="Maximum of 4 images allowed per upload.",
                success=False,
                status_code=400
            )
        )
        
    uploaded_urls = []
    
    for file in files:
        ctype = (file.content_type or "application/octet-stream").lower()
        if ctype not in ALLOWED_EXTENSIONS and not ctype.startswith("image/"):
            raise HTTPException(
                status_code=400,
                detail=ErrorResponseTypDict(
                    msg="Upload Error",
                    description=f"File type {file.content_type} not allowed. Only image, CSV, and Excel files are supported.",
                    success=False,
                    status_code=400
                )
            )
            
        file_bytes = await file.read()
        
        if len(file_bytes) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=400,
                detail=ErrorResponseTypDict(
                    msg="Upload Error",
                    description=f"File {file.filename} exceeds the maximum size of 5MB.",
                    success=False,
                    status_code=400
                )
            )
            
        # Generate a unique filename using UUID and original extension
        ext = file.filename.rsplit('.', 1)[-1] if (file.filename and '.' in file.filename) else ''
        if not ext and file.content_type:
            guessed = mimetypes.guess_extension(file.content_type) or ""
            ext = guessed.lstrip(".")
            if ext == "jpe":
                ext = "jpg"
        unique_filename = generate_unq_filename(extenstion=ext)
        public_base_url = _resolve_public_base_url(request)
        
        try:
            url = await upload_assets_async(
                file_data=file_bytes,
                bucket_name="inventoryassets",
                file_name=unique_filename,
                content_type=file.content_type or "application/octet-stream",
                public_base_url=public_base_url,
            )

            uploaded_urls.append(url)

        except Exception as e:
            ic(f"Error uploading file {file.filename}: {e}")
            raise HTTPException(
                status_code=500,
                detail=ErrorResponseTypDict(
                    msg="Upload Error",
                    description=f"Failed to upload '{file.filename}' to storage: {e}",
                    success=False,
                    status_code=500
                )
            )
            
    return SuccessResponseTypDict(
        detail=BaseResponseTypDict(
            msg="Images uploaded successfully",
            status_code=200,
            success=True
        ),
        data=uploaded_urls
    )


@router.api_route('/assets/{bucket_name}/{file_name:path}', methods=["GET", "HEAD"])
async def serve_asset(bucket_name: str, file_name: str):
    if not bucket_name or not file_name or ".." in bucket_name or ".." in file_name or "/" in bucket_name:
        raise HTTPException(status_code=400, detail="Invalid asset path")
    try:
        data, content_type = await get_asset_async(bucket_name=bucket_name, file_name=file_name)
        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Asset not found")
    except Exception as e:
        ic(f"Error reading asset {bucket_name}/{file_name}: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve asset")


# class DeleteAssetsSchema(BaseModel):
#     urls: List[str]

@router.delete('/assets')
async def delete_image(urls:List[str]=Query(...)):
    # Extract bucket and filename from url cleanly for both direct MinIO and proxy URLs
    try:
        by_bucket: dict[str, list[str]] = {}
        for url in urls:
            b_name, f_name = _extract_bucket_and_filename(url)
            by_bucket.setdefault(b_name, []).append(f_name)
        ic(by_bucket)
        success = True
        for b_name, filenames in by_bucket.items():
            res = await delete_assets_async(file_names=filenames, bucket_name=b_name)
            if res is False:
                success = False
        
        if success:
            return SuccessResponseTypDict(
                detail=BaseResponseTypDict(
                    msg="Image deleted successfully",
                    status_code=200,
                    success=True
                )
            )
        else:
            raise HTTPException(status_code=400, detail="Failed to delete image")
    except Exception as e:
        ic(f"Error deleting image: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete image")
