"""HTTP-level chat flow tests using in-memory Supabase and OpenAI substitutes."""

from __future__ import annotations

import uuid
from io import BytesIO
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from app.config import Settings
from app.services.chat import ChatService

SECRET = "chat-e2e-secret-chat-e2e-secret-12345"
BASE_URL = "https://chat-e2e.supabase.co"
USER_ID = str(uuid.uuid4())
FILE_ID = str(uuid.uuid4())


class Query:
    def __init__(self, db: FakeSupabase, table: str, action: str = "select", payload: Any = None):
        self.db, self.table_name, self.action, self.payload = db, table, action, payload
        self.filters: list[tuple[str, str, Any]] = []
        self.columns = "*"
        self.limit_count: int | None = None

    def select(self, columns: str):
        self.columns = columns
        self.action = "select"
        return self

    def insert(self, payload: Any):
        self.action, self.payload = "insert", payload
        return self

    def update(self, payload: Any):
        self.action, self.payload = "update", payload
        return self

    def delete(self):
        self.action = "delete"
        return self

    def eq(self, key: str, value: Any):
        self.filters.append(("eq", key, value))
        return self

    def in_(self, key: str, values: list[Any]):
        self.filters.append(("in", key, values))
        return self

    def order(self, *_args: Any, **_kwargs: Any):
        return self

    def limit(self, count: int):
        self.limit_count = count
        return self

    def execute(self):
        rows = self.db.tables.setdefault(self.table_name, [])
        if self.action == "insert":
            incoming = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for item in incoming:
                row = dict(item)
                row.setdefault("id", str(uuid.uuid4()))
                row.setdefault("created_at", "2026-01-01T00:00:00Z")
                row.setdefault("updated_at", "2026-01-01T00:00:00Z")
                rows.append(row)
                inserted.append(row)
            return SimpleNamespace(data=inserted)
        matched = [row for row in rows if self._matches(row)]
        if self.action == "update":
            for row in matched:
                row.update(self.payload)
            return SimpleNamespace(data=matched)
        if self.action == "delete":
            self.db.tables[self.table_name] = [row for row in rows if row not in matched]
            return SimpleNamespace(data=matched)
        if self.limit_count is not None:
            matched = matched[: self.limit_count]
        if self.columns != "*":
            keys = [part.strip() for part in self.columns.split(",")]
            matched = [{key: row.get(key) for key in keys} for row in matched]
        return SimpleNamespace(data=matched)

    def _matches(self, row: dict[str, Any]) -> bool:
        for op, key, expected in self.filters:
            if op == "eq" and row.get(key) != expected:
                return False
            if op == "in" and row.get(key) not in expected:
                return False
        return True


class FakeSupabase:
    def __init__(self, parquet: bytes):
        self.tables = {
            "files": [
                {"id": FILE_ID, "user_id": USER_ID, "filename": "sample.xlsx", "status": "ready"}
            ],
            "sheets": [
                {
                    "file_id": FILE_ID,
                    "user_id": USER_ID,
                    "name": "Summary",
                    "columns": ["Department", "Amount"],
                    "parquet_path": f"{USER_ID}/{FILE_ID}/Summary.parquet",
                }
            ],
            "chunks": [],
            "conversations": [],
            "messages": [],
        }
        self.parquet = parquet
        self.rpc_calls: list[dict[str, Any]] = []
        self.storage = self

    def table(self, name: str):
        return Query(self, name)

    def rpc(self, name: str, params: dict[str, Any]):
        self.rpc_calls.append({"name": name, "params": params})
        return SimpleNamespace(
            execute=lambda: SimpleNamespace(
                data=[
                    {
                        "file_id": FILE_ID,
                        "sheet_name": "Summary",
                        "chunk_type": "rows",
                        "row_start": 2,
                        "row_end": 4,
                        "content": "Department | Amount\nSales | 10\nOps | 15",
                    }
                ]
            )
        )

    def from_(self, _bucket: str):
        return self

    def download(self, _path: str):
        return self.parquet


class FakeOpenAI:
    def __init__(self):
        self.completions: list[dict[str, Any]] = []
        self.embeddings = SimpleNamespace(create=self.create_embedding)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create_completion))

    @staticmethod
    def create_embedding(**_kwargs: Any):
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.0] * 1536)])

    def create_completion(self, **kwargs: Any):
        self.completions.append(kwargs)
        if kwargs.get("response_format"):
            content = '{"sql":"SELECT SUM(\\"Amount\\") AS total FROM sheet_0"}'
        else:
            content = "The exact total is 25. [1]"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def parquet_bytes() -> bytes:
    output = BytesIO()
    pd.DataFrame({"Department": ["Sales", "Ops"], "Amount": [10, 15]}).to_parquet(
        output, index=False
    )
    return output.getvalue()


def test_chat_end_to_end_retrieval_numeric_query_and_history():
    fake_db = FakeSupabase(parquet_bytes())
    fake_openai = FakeOpenAI()
    service = ChatService(
        Settings(
            supabase_url=BASE_URL,
            supabase_service_role_key="test-service-key",
            supabase_jwt_secret=SECRET,
            openai_api_key="test-openai-key",
            _env_file=None,
        ),
        supabase=fake_db,
        openai_client=fake_openai,
    )
    result = service.ask(USER_ID, "What is the total amount?", [FILE_ID])
    assert result["answer"] == "The exact total is 25. [1]"
    assert result["citations"][0]["sheet"] == "Summary"
    assert any(citation["chunk_type"] == "calculation" for citation in result["citations"])
    assert fake_db.rpc_calls[0]["params"]["match_user"] == USER_ID
    assert "25" in fake_openai.completions[-1]["messages"][-1]["content"]

    conversation_id = result["conversation_id"]
    second_result = service.ask(
        USER_ID, "Which department had the highest amount?", conversation_id=conversation_id
    )
    assert second_result["conversation_id"] == conversation_id
    conversations = service.list_conversations(USER_ID)
    assert conversations[0]["id"] == conversation_id
    detail = service.get_conversation(USER_ID, conversation_id)
    assert detail is not None
    assert [message["role"] for message in detail["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert service.get_conversation(str(uuid.uuid4()), conversation_id) is None
    assert service.delete_conversation(USER_ID, conversation_id)
    assert service.get_conversation(USER_ID, conversation_id) is None


def test_generated_numeric_query_rejects_non_select_statements():
    assert ChatService._safe_select("SELECT SUM(Amount) FROM sheet_0;") == (
        "SELECT SUM(Amount) FROM sheet_0"
    )
    with pytest.raises(ValueError, match="safe SELECT"):
        ChatService._safe_select("DROP TABLE sheet_0")
