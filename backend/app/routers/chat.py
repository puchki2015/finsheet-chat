"""Authenticated workbook chat and conversation history endpoints."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from app.config import Settings
from app.deps import AppSettings, CurrentUser
from app.services.chat import CHAT_MODELS, ChatService

router = APIRouter(tags=["chat"])
logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    conversation_id: uuid.UUID | None = None
    model_id: str | None = None

    @field_validator("model_id")
    @classmethod
    def model_must_be_supported(cls, value: str | None) -> str | None:
        if value is not None and value not in {model["id"] for model in CHAT_MODELS}:
            raise ValueError("Selected chat model is not supported")
        return value

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be blank")
        return value


def _service(settings: Settings) -> ChatService:
    from supabase import create_client

    if not settings.supabase_service_role_key:
        raise HTTPException(status_code=503, detail="Chat storage is not configured")
    try:
        return ChatService(
            settings,
            supabase=create_client(settings.supabase_url, settings.supabase_service_role_key),
        )
    except Exception as exc:
        logger.exception("Could not initialize chat service")
        raise HTTPException(status_code=503, detail="Chat service is not configured") from exc


@router.post("/api/chat/ask")
async def ask(body: AskRequest, user: CurrentUser, settings: AppSettings) -> dict[str, Any]:
    def run() -> dict[str, Any]:
        service = _service(settings)
        try:
            return service.ask(
                user.id,
                body.question.strip(),
                [str(file_id) for file_id in body.file_ids],
                str(body.conversation_id) if body.conversation_id else None,
                body.model_id,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Question answering failed")
            raise HTTPException(
                status_code=503, detail="The question could not be answered"
            ) from exc

    return await run_in_threadpool(run)


@router.get("/api/chat/models")
async def list_chat_models(_user: CurrentUser) -> dict[str, Any]:
    return {"models": list(CHAT_MODELS)}


@router.get("/api/conversations")
async def list_conversations(user: CurrentUser, settings: AppSettings) -> list[dict[str, Any]]:
    try:
        service = _service(settings)
        return await run_in_threadpool(service.list_conversations, user.id)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not list conversations")
        raise HTTPException(status_code=503, detail="Conversations could not be loaded") from exc


@router.get("/api/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, settings: AppSettings
) -> dict[str, Any]:
    try:
        service = _service(settings)
        result = await run_in_threadpool(service.get_conversation, user.id, str(conversation_id))
        if result is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not load conversation")
        raise HTTPException(status_code=503, detail="Conversation could not be loaded") from exc


@router.delete("/api/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: uuid.UUID, user: CurrentUser, settings: AppSettings
) -> None:
    def delete() -> None:
        deleted = _service(settings).delete_conversation(user.id, str(conversation_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found")

    try:
        await run_in_threadpool(delete)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not delete conversation")
        raise HTTPException(status_code=503, detail="Conversation could not be deleted") from exc
