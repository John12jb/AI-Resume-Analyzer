"""
services/storage_service.py - File storage (Azure Blob or local fallback)
Fix: settings loaded lazily — no module-level get_settings() call
"""
import os
import uuid
import structlog

logger = structlog.get_logger()


def upload_file(file_bytes: bytes, filename: str, user_id: str) -> str:
    from app.config import get_settings
    settings = get_settings()
    if settings.azure_storage_connection_string:
        return _upload_to_azure(file_bytes, filename, user_id, settings)
    return _save_local(file_bytes, filename, user_id)


def _upload_to_azure(file_bytes, filename, user_id, settings) -> str:
    try:
        from azure.storage.blob import BlobServiceClient
        blob_name = f"{user_id}/{uuid.uuid4()}_{filename}"
        svc = BlobServiceClient.from_connection_string(settings.azure_storage_connection_string)
        container = svc.get_container_client(settings.azure_storage_container)
        try: container.create_container()
        except Exception: pass
        blob = container.get_blob_client(blob_name)
        blob.upload_blob(file_bytes, overwrite=True)
        logger.info("File uploaded to Azure", url=blob.url)
        return blob.url
    except Exception as e:
        logger.error("Azure upload failed — falling back to local", error=str(e))
        return _save_local(file_bytes, filename, user_id)


def _save_local(file_bytes, filename, user_id) -> str:
    upload_dir = f"uploads/{user_id}"
    os.makedirs(upload_dir, exist_ok=True)
    path = f"{upload_dir}/{uuid.uuid4()}_{filename}"
    with open(path, "wb") as f:
        f.write(file_bytes)
    logger.info("File saved locally", path=path)
    return path
