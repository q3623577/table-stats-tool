from __future__ import annotations

import csv
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from table_stats_tool.aggregation import AggregationResult


def read_spreadsheet_bytes(filename: str, payload: bytes) -> tuple[list[str], list[dict[str, Any]], str | None]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return _read_csv(payload)
    if suffix in {".xlsx", ".xlsm"}:
        return _read_excel(payload)
    raise ValueError("仅支持 CSV 或 Excel 文件")


def export_result_workbook(result: AggregationResult, export_mode: str = "summary_only") -> bytes:
    workbook = Workbook()
    primary_sheet = workbook.active

    if export_mode == "extract_only":
        primary_sheet.title = "字段提取表"
        _write_sheet(primary_sheet, result.extract_rows)
    else:
        primary_sheet.title = "统计结果"
        _write_sheet(primary_sheet, result.summary_rows)

        validation_sheet = workbook.create_sheet("校验明细")
        _write_sheet(validation_sheet, result.validation_rows)

        if export_mode == "summary_with_extract":
            extract_sheet = workbook.create_sheet("字段提取表")
            _write_sheet(extract_sheet, result.extract_rows)

    explanation_sheet = workbook.create_sheet("规则校验")
    _write_stats_sheet(explanation_sheet, result.stats)
    _append_sheet_rows(explanation_sheet, result.explanation_rows)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _read_csv(payload: bytes) -> tuple[list[str], list[dict[str, Any]], str | None]:
    text = None
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            text = payload.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法识别 CSV 编码")

    reader = csv.DictReader(StringIO(text))
    columns = reader.fieldnames or []
    if not columns:
        raise ValueError("文件缺少表头")

    rows = [_normalize_row(row, columns) for row in reader]
    return columns, rows, None


def _read_excel(payload: bytes) -> tuple[list[str], list[dict[str, Any]], str | None]:
    workbook = load_workbook(BytesIO(payload), data_only=True, read_only=True)
    worksheet = workbook[workbook.sheetnames[0]]
    if hasattr(worksheet, "reset_dimensions"):
        worksheet.reset_dimensions()

    row_iter = worksheet.rows
    header_cells = next(row_iter, None)
    if not header_cells:
        raise ValueError("文件为空")

    header_columns: list[tuple[int, str]] = []
    for cell in header_cells:
        cell_value = cell.value
        if cell_value is None:
            continue
        column_name = str(_normalize_cell(cell_value)).strip()
        if column_name:
            header_columns.append((cell.column, column_name))

    columns = [column_name for _, column_name in header_columns]
    if not columns:
        raise ValueError("文件缺少表头")

    header_by_index = dict(header_columns)
    rows: list[dict[str, Any]] = []
    empty_streak = 0
    for raw_row in row_iter:
        row: dict[str, Any] = {}
        has_data = False

        for cell in raw_row:
            cell_value = cell.value
            if cell_value is None:
                continue
            column_name = header_by_index.get(cell.column)
            if not column_name:
                continue
            row[column_name] = _normalize_cell(cell_value)
            has_data = True

        if not has_data:
            empty_streak += 1
            if empty_streak >= 50:
                break
            continue

        empty_streak = 0
        rows.append({column: row.get(column) for column in columns})

    return columns, rows, worksheet.title


def _write_sheet(sheet, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    headers = list(rows[0].keys())
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(header) for header in headers])


def _write_stats_sheet(sheet, stats: dict[str, Any]) -> None:
    stat_rows = [
        {"指标": "总行数", "值": stats.get("total_rows", 0)},
        {"指标": "命中行数", "值": stats.get("matched_rows", 0)},
        {"指标": "过滤行数", "值": stats.get("filtered_out_rows", 0)},
        {"指标": "分组数量", "值": stats.get("group_count", 0)},
        {"指标": "提取尝试次数", "值": stats.get("extract_number_attempts", 0)},
        {"指标": "提取失败次数", "值": stats.get("extract_number_failures", 0)},
    ]
    _write_sheet(sheet, stat_rows)


def _append_sheet_rows(sheet, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    headers = list(rows[0].keys())
    start_row = sheet.max_row + 2
    for offset, header in enumerate(headers, start=1):
        sheet.cell(row=start_row, column=offset, value=header)
    for row_index, row in enumerate(rows, start=start_row + 1):
        for column_index, header in enumerate(headers, start=1):
            sheet.cell(row=row_index, column=column_index, value=row.get(header))


def _normalize_row(row: dict[str, Any], columns: list[str]) -> dict[str, Any]:
    return {column: _normalize_cell(row.get(column)) for column in columns}


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return ""
        try:
            if "." in stripped:
                return float(stripped)
            return int(stripped)
        except ValueError:
            return stripped
    return value
