"""Workbook parsing tests for representative finance spreadsheets."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook

from app.services.excel_ingestion import (
    ParsedSheet,
    dataframe_for_parquet,
    make_chunks,
    normalize_value,
    parse_workbook,
)


def workbook_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Income Statement"
    ws.merge_cells("A1:B1")
    ws["A1"] = "FY 2025"
    ws.append([None, None])
    ws.append(["Revenue", "Amount"])
    ws.append([None, None])
    ws.append(["Product", "$1,250.00"])
    ws.append(["Growth", "12.5%"])
    ws.append(["Total", "=SUM(B5:B6)"])
    formula = wb.create_sheet("Formula cache")
    formula.append(["Metric", "Value"])
    formula.append(["Margin", "=1/4"])
    wb.create_sheet("Blank")
    hidden = wb.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    hidden.append(["not included"])
    dated = wb.create_sheet("Dates")
    dated.append(["When", "Value"])
    dated.append([datetime(2025, 1, 31), 42])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_merged_and_multirow_headers_and_blank_rows():
    sheets = parse_workbook(workbook_bytes())
    income = next(sheet for sheet in sheets if sheet.name == "Income Statement")
    assert income.columns == ["FY 2025 / Revenue", "FY 2025 / Amount"]
    assert income.header_rows == [1, 3]
    assert len(income.records) == 3
    assert income.row_numbers == [5, 6, 7]


def test_skips_hidden_and_empty_sheets_and_preserves_formula_when_uncalculated():
    sheets = parse_workbook(workbook_bytes())
    assert {sheet.name for sheet in sheets} == {"Income Statement", "Formula cache", "Dates"}
    formula = next(sheet for sheet in sheets if sheet.name == "Formula cache")
    assert formula.records[0]["Value"] == "=1/4"


def test_normalizes_currency_and_percentage_strings_and_keeps_date_values():
    assert normalize_value("$1,250.00") == 1250.0
    assert normalize_value("(£2,000)") == -2000.0
    assert normalize_value("12.5%") == 0.125
    date_value = datetime(2025, 1, 31)
    assert normalize_value(date_value) is date_value


def test_chunk_metadata_includes_actual_excel_row_numbers_and_totals():
    income = next(
        sheet for sheet in parse_workbook(workbook_bytes()) if sheet.name == "Income Statement"
    )
    chunks = make_chunks(income, group_size=2)
    assert [chunk["chunk_type"] for chunk in chunks] == ["summary", "rows", "rows", "glossary"]
    assert chunks[1]["row_start"] == 5 and chunks[1]["row_end"] == 6
    assert chunks[2]["row_start"] == 7 and "Total" in chunks[2]["content"]
    assert chunks[2]["metadata"]["row_numbers"] == [7]


def test_numeric_dates_are_loaded_as_dates():
    dates = next(sheet for sheet in parse_workbook(workbook_bytes()) if sheet.name == "Dates")
    assert isinstance(dates.records[0]["When"], datetime)


def test_mixed_text_and_numeric_cells_are_parquet_safe():
    sheet = ParsedSheet(
        name="Mixed values",
        columns=["ICT Work Permit Extension", "Amount"],
        records=[
            {"ICT Work Permit Extension": "Granted", "Amount": 12},
            {"ICT Work Permit Extension": 3, "Amount": 13.5},
        ],
        row_numbers=[2, 3],
        header_rows=[1],
    )
    frame = dataframe_for_parquet(sheet)
    output = BytesIO()
    frame.to_parquet(output, index=False)
    assert frame["ICT Work Permit Extension"].tolist() == ["Granted", "3"]
    assert frame["Amount"].tolist() == [12.0, 13.5]
