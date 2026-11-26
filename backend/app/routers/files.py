"""Workbook upload and lifecycle endpoints."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.config import Settings
from app.deps import AppSettings, CurrentUser
from app.services.excel_ingestion import ExcelIngestionService

router = APIRouter(prefix="/api/files", tags=["files"])
logger = logging.getLogger(__name__)
_MAX_FILENAME = 255


class FileRecord(BaseModel):
    id: str
    filename: str
    size_bytes: int | None = None
    status: str
    error: str | None = None
    sheet_count: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


def _client(settings: Settings) -> Any:
    from supabase import create_client

    if not settings.supabase_service_role_key:
        raise HTTPException(status_code=503, detail="File storage is not configured")
    return create_client(settings.supabase_url, settings.supabase_service_role_key)


def _process(
    settings: Settings, file_id: str, user_id: str, storage_path: str, content: bytes
) -> None:
    try:
        ExcelIngestionService(settings).process(file_id, user_id, storage_path, content)
    except Exception:
        logger.exception("Could not start ingestion for file %s", file_id)
        try:
            db = _client(settings)
            db.table("files").update(
                {"status": "failed", "error": "Ingestion service is not configured"}
            ).eq("id", file_id).eq("user_id", user_id).execute()
        except Exception:
            logger.exception("Could not record ingestion startup failure for file %s", file_id)


@router.post("", response_model=FileRecord, status_code=status.HTTP_202_ACCEPTED)
async def upload_file(
    background_tasks: BackgroundTasks,
    user: CurrentUser,
    settings: AppSettings,
    file: UploadFile = File(...),  # noqa: B008
) -> FileRecord:
    filename = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not filename or len(filename) > _MAX_FILENAME or not filename.lower().endswith(".xlsx"):
        raise HTTPException(
            status_code=400,
            detail="Upload a valid .xlsx workbook with a filename up to 255 characters",
        )
    content = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413, detail=f"Workbook exceeds the {settings.max_upload_mb} MB limit"
        )
    if not content:
        raise HTTPException(status_code=400, detail="Workbook is empty")
    file_id = str(uuid.uuid4())
    storage_path = f"{user.id}/{file_id}/{re.sub(r'[^A-Za-z0-9._-]+', '_', filename)}"

    def persist() -> dict[str, Any]:
        client = _client(settings)
        client.storage.from_("workbooks").upload(
            storage_path,
            content,
            {
                "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "upsert": "false",
            },
        )
        try:
            result = (
                client.table("files")
                .insert(
                    {
                        "id": file_id,
                        "user_id": user.id,
                        "filename": filename,
                        "storage_path": storage_path,
                        "size_bytes": len(content),
                        "status": "uploaded",
                    }
                )
                .execute()
            )
            return result.data[0]
        except Exception:
            client.storage.from_("workbooks").remove([storage_path])
            raise

    try:
        record = await run_in_threadpool(persist)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Workbook upload could not be persisted")
        raise HTTPException(status_code=503, detail="Workbook could not be saved") from exc
    background_tasks.add_task(_process, settings, file_id, user.id, storage_path, content)
    return FileRecord(**record)


@router.get("", response_model=list[FileRecord])
async def list_files(user: CurrentUser, settings: AppSettings) -> list[FileRecord]:
    def query() -> list[dict[str, Any]]:
        return (
            _client(settings)
            .table("files")
            .select("id,filename,size_bytes,status,error,sheet_count,created_at,updated_at")
            .eq("user_id", user.id)
            .order("created_at", desc=True)
            .execute()
            .data
        )

    try:
        return [FileRecord(**row) for row in await run_in_threadpool(query)]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not list workbooks")
        raise HTTPException(status_code=503, detail="Files could not be loaded") from exc


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(file_id: uuid.UUID, user: CurrentUser, settings: AppSettings) -> None:
    def delete() -> None:
        client = _client(settings)
        query = (
            client.table("files")
            .select("id,storage_path")
            .eq("id", str(file_id))
            .eq("user_id", user.id)
            .execute()
        )
        if not query.data:
            raise HTTPException(status_code=404, detail="File not found")
        paths = [query.data[0]["storage_path"]]
        sheets = (
            client.table("sheets")
            .select("parquet_path")
            .eq("file_id", str(file_id))
            .eq("user_id", user.id)
            .execute()
            .data
        )
        paths.extend(row["parquet_path"] for row in sheets if row.get("parquet_path"))
        client.table("files").delete().eq("id", str(file_id)).eq("user_id", user.id).execute()
        client.storage.from_("workbooks").remove(paths)

    try:
        await run_in_threadpool(delete)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not delete workbook")
        raise HTTPException(status_code=503, detail="File could not be deleted") from exc
