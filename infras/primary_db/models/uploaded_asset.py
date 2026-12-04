from sqlalchemy import Column, String, Integer, LargeBinary, TIMESTAMP, UniqueConstraint, func
from ..main import BASE


class UploadedAsset(BASE):
    __tablename__ = "uploaded_assets"
    __table_args__ = (
        UniqueConstraint("bucket_name", "file_name", name="uq_uploaded_assets_bucket_file"),
    )

    id = Column(String, primary_key=True)
    bucket_name = Column(String, nullable=False, index=True)
    file_name = Column(String, nullable=False, index=True)
    content_type = Column(String, nullable=False, default="application/octet-stream")
    data = Column(LargeBinary, nullable=False)
    size_bytes = Column(Integer, nullable=False, default=0)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
