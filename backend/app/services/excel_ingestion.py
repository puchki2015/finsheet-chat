"""Excel workbook parsing, normalization, chunking, and ingestion orchestration."""

from __future__ import annotations

import io
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.services.observability import instrument_openai_client

logger = logging.getLogger(__name__)

_CURRENCY = re.compile(r"^\s*\(?\s*([$€£¥])?\s*(-?[\d,]+(?:\.\d+)?)\s*\)?\s*([%])?\s*$")
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


@dataclass
class ParsedSheet:
    name: str
    columns: list[str]
    records: list[dict[str, Any]]
    row_numbers: list[int]
    header_rows: list[int]


def _filled_rows(ws: Any) -> list[list[Any]]:
    """Read values and expand merged cells so merged/multi-line headers remain usable."""
    values = [list(row) for row in ws.iter_rows(values_only=True)]
    for merged in ws.merged_cells.ranges:
        min_col, min_row, max_col, max_row = merged.bounds
        value = values[min_row - 1][min_col - 1]
        for row in range(min_row - 1, max_row):
            for col in range(min_col - 1, max_col):
                values[row][col] = value
    return values


def _meaningful(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _header_score(row: list[Any]) -> float:
    cells = [str(v).strip() for v in row if _meaningful(v)]
    if not cells:
        return 0.0
    text_ratio = sum(
        not isinstance(v, (int, float, date, datetime)) for v in row if _meaningful(v)
    ) / len(cells)
    # Merged super-headers are expanded across cells. Count distinct labels so a
    # repeated merged label does not outscore the actual column-name row.
    return len(set(cells)) * (0.7 + 0.3 * text_ratio)


def _headers(rows: list[list[Any]]) -> tuple[list[str], list[int], int]:
    nonempty = [(idx, row) for idx, row in enumerate(rows) if any(_meaningful(v) for v in row)]
    if not nonempty:
        return [], [], 0
    # Select the densest of the first ten non-empty rows; ties favor the earliest.
    candidates = nonempty[:10]
    header_idx, header = max(candidates, key=lambda item: (_header_score(item[1]), -item[0]))
    width = max(
        (i + 1 for row in rows for i, value in enumerate(row) if _meaningful(value)),
        default=len(header),
    )
    # Add the preceding row when it looks like a super-header with merged labels.
    header_rows = [header_idx]
    if header_idx > 0:
        prior_idx = next(
            (
                idx
                for idx in range(header_idx - 1, -1, -1)
                if any(_meaningful(v) for v in rows[idx])
            ),
            None,
        )
        prior = rows[prior_idx] if prior_idx is not None else []
        prior_count = sum(_meaningful(v) for v in prior)
        header_count = sum(_meaningful(v) for v in header)
        merged_superheader = len({str(v).strip() for v in prior if _meaningful(v)}) == 1
        if prior_count and (
            prior_count < max(2, header_count / 2)
            or (merged_superheader and len(set(map(str, header))) > 1)
        ):
            header_rows.insert(0, prior_idx)
    labels: list[str] = []
    for col in range(width):
        parts = []
        for idx in header_rows:
            value = rows[idx][col] if col < len(rows[idx]) else None
            if _meaningful(value) and str(value).strip() not in parts:
                parts.append(str(value).strip())
        label = " / ".join(parts) or f"Column {get_column_letter(col + 1)}"
        labels.append(label)
    seen: dict[str, int] = {}
    for i, label in enumerate(labels):
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            labels[i] = f"{label} ({seen[label]})"
    return labels, [i + 1 for i in header_rows], max(header_rows) + 1


def normalize_value(value: Any, number_format: str = "") -> Any:
    if value is None or isinstance(value, (bool, int, float, date, datetime)):
        return value
    text = str(value).strip()
    match = _CURRENCY.match(text)
    if match and (match.group(1) or match.group(3) or re.search(r"\d", text)):
        symbol, number, percent = match.groups()
        negative = "(" in text and ")" in text
        parsed = float(number.replace(",", ""))
        if negative:
            parsed = -abs(parsed)
        if percent:
            return parsed / 100
        return parsed
    return value


def parse_workbook(content: bytes) -> list[ParsedSheet]:
    """Parse visible, non-empty sheets. Formula cells use cached values when available."""
    formula_wb = load_workbook(io.BytesIO(content), data_only=False, read_only=False)
    value_wb = load_workbook(io.BytesIO(content), data_only=True, read_only=False)
    result: list[ParsedSheet] = []
    try:
        for ws in formula_wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            rows = _filled_rows(ws)
            if not any(_meaningful(value) for row in rows for value in row):
                continue
            columns, header_rows, data_start = _headers(rows)
            if not columns:
                continue
            value_ws = value_wb[ws.title]
            value_rows = _filled_rows(value_ws)
            records, row_numbers = [], []
            for row_idx in range(data_start, len(rows)):
                source = value_rows[row_idx] if row_idx < len(value_rows) else rows[row_idx]
                if not any(_meaningful(v) for v in source):
                    continue
                record = {}
                for col_idx, column in enumerate(columns):
                    cell_value = source[col_idx] if col_idx < len(source) else None
                    fmt = ws.cell(row_idx + 1, col_idx + 1).number_format
                    # Keep formula text when the workbook has no cached result.
                    original = rows[row_idx][col_idx] if col_idx < len(rows[row_idx]) else None
                    record[column] = normalize_value(
                        cell_value if cell_value is not None else original, fmt
                    )
                records.append(record)
                row_numbers.append(row_idx + 1)
            result.append(ParsedSheet(ws.title, columns, records, row_numbers, header_rows))
    finally:
        formula_wb.close()
        value_wb.close()
    return result


def _display(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def make_chunks(sheet: ParsedSheet, group_size: int = 25) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    column_names = ", ".join(sheet.columns)
    summary = f"Sheet {sheet.name} has {len(sheet.records)} data rows and columns: {column_names}."
    chunks.append(
        {
            "chunk_type": "summary",
            "row_start": None,
            "row_end": None,
            "content": summary,
            "metadata": {
                "sheet": sheet.name,
                "columns": sheet.columns,
                "header_rows": sheet.header_rows,
            },
        }
    )
    for start in range(0, len(sheet.records), group_size):
        group = sheet.records[start : start + group_size]
        lines = [" | ".join(sheet.columns)]
        lines.extend(" | ".join(_display(row.get(col)) for col in sheet.columns) for row in group)
        chunks.append(
            {
                "chunk_type": "rows",
                "row_start": sheet.row_numbers[start],
                "row_end": sheet.row_numbers[start + len(group) - 1],
                "content": "\n".join(lines),
                "metadata": {
                    "sheet": sheet.name,
                    "row_numbers": sheet.row_numbers[start : start + len(group)],
                },
            }
        )
    glossary = "\n".join(
        f"{column}: values from the {column} column in {sheet.name}." for column in sheet.columns
    )
    chunks.append(
        {
            "chunk_type": "glossary",
            "row_start": None,
            "row_end": None,
            "content": glossary,
            "metadata": {"sheet": sheet.name, "columns": sheet.columns},
        }
    )
    return chunks


def dataframe_for_parquet(sheet: ParsedSheet) -> Any:
    """Build a Parquet-safe frame, retaining numeric columns as numeric.

    Arrow columns must have a consistent physical type. A worksheet can contain
    integers in a mostly textual column, so normalize only columns that actually
    mix value categories to text before serialization.
    """
    import pandas as pd

    frame = pd.DataFrame(sheet.records, columns=sheet.columns)
    for column in sheet.columns:
        values = [value for value in frame[column].tolist() if not pd.isna(value)]
        categories = set()
        for value in values:
            if isinstance(value, bool):
                categories.add("boolean")
            elif isinstance(value, (int, float)):
                categories.add("number")
            elif isinstance(value, (date, datetime)):
                categories.add("date")
            else:
                categories.add("text")
        if len(categories - {"number"}) > 1 or ("number" in categories and len(categories) > 1):
            frame[column] = frame[column].map(
                lambda value: None if pd.isna(value) else _display(value)
            )
    return frame


def _retry(call: Any, attempts: int = 5) -> Any:
    for attempt in range(attempts):
        try:
            return call()
        except Exception:
            if attempt + 1 == attempts:
                raise
            time.sleep(min(2**attempt, 16))


class ExcelIngestionService:
    """Synchronous pipeline intended to run through FastAPI BackgroundTasks."""

    def __init__(
        self, settings: Any, supabase: Any | None = None, openai_client: Any | None = None
    ):
        self.settings = settings
        if supabase is None:
            from supabase import create_client

            supabase = create_client(settings.supabase_url, settings.supabase_service_role_key)
        if openai_client is None:
            from openai import OpenAI

            openai_client = OpenAI(api_key=settings.openai_api_key)
        openai_client = instrument_openai_client(openai_client, settings)
        self.supabase = supabase
        self.openai = openai_client

    def process(self, file_id: str, user_id: str, storage_path: str, content: bytes) -> None:
        db = self.supabase.table
        try:
            db("files").update({"status": "parsing", "error": None}).eq("id", file_id).eq(
                "user_id", user_id
            ).execute()
            sheets = parse_workbook(content)
            if not sheets:
                raise ValueError("Workbook contains no visible, non-empty sheets")
            chunk_rows = []
            for sheet in sheets:
                parquet = io.BytesIO()
                dataframe_for_parquet(sheet).to_parquet(parquet, index=False)
                parquet_path = (
                    f"{user_id}/{file_id}/{re.sub(r'[^A-Za-z0-9._-]+', '_', sheet.name)}.parquet"
                )
                self.supabase.storage.from_("workbooks").upload(
                    parquet_path,
                    parquet.getvalue(),
                    {"content-type": "application/octet-stream", "upsert": "true"},
                )
                db("sheets").insert(
                    {
                        "file_id": file_id,
                        "user_id": user_id,
                        "name": sheet.name,
                        "columns": sheet.columns,
                        "row_count": len(sheet.records),
                        "parquet_path": parquet_path,
                    }
                ).execute()
                for chunk in make_chunks(sheet):
                    chunk_rows.append(
                        {"file_id": file_id, "user_id": user_id, "sheet_name": sheet.name, **chunk}
                    )
            db("files").update({"status": "embedding", "sheet_count": len(sheets)}).eq(
                "id", file_id
            ).eq("user_id", user_id).execute()
            size = self.settings.embedding_batch_size
            for start in range(0, len(chunk_rows), size):
                batch = chunk_rows[start : start + size]
                response = _retry(
                    lambda batch=batch: self.openai.embeddings.create(
                        model=self.settings.openai_embedding_model,
                        input=[item["content"] for item in batch],
                    )
                )
                for item, vector in zip(batch, response.data, strict=True):
                    item["embedding"] = vector.embedding
                db("chunks").insert(batch).execute()
            db("files").update({"status": "ready", "error": None}).eq("id", file_id).eq(
                "user_id", user_id
            ).execute()
        except Exception as exc:
            logger.exception("Workbook ingestion failed for file %s", file_id)
            message = str(exc)[:1000]
            db("files").update({"status": "failed", "error": message}).eq("id", file_id).eq(
                "user_id", user_id
            ).execute()
